"""真实平台适配器（选择器驱动）。

全部平台差异集中在 config.selectors 里，改版时只动这里。
流程按“课程目录 → 逐节点执行 → 回目录确认状态”组织，尽量贴近真人学习路径。
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

from .base import KIND_DISCUSSION, KIND_DOC, KIND_QUIZ, KIND_VIDEO, Adapter, Task

LIST_ROWS_JS = """/*CB:ROWS*/ (args) => {
  const [rowSel, titleSel, doneCls, typeAttr] = args;
  const out = [];
  let rows = [];
  try { rows = Array.from(document.querySelectorAll(rowSel)); } catch (e) { return out; }
  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
  rows.forEach((r, i) => {
    let title = '';
    try {
      const t = titleSel ? r.querySelector(titleSel) : null;
      title = norm(t ? t.innerText : r.innerText);
    } catch (e) { title = norm(r.innerText); }
    let done = false;
    if (doneCls) {
      try { done = r.classList.contains(doneCls) || !!r.querySelector('.' + doneCls); } catch (e) {}
    }
    if (!done) {
      const txt = norm(r.innerText);
      if (/已完成|已学完|已看完/.test(txt)) done = true;
    }
    out.push({
      i: i,
      title: title.slice(0, 100),
      done: done,
      type: typeAttr ? (r.getAttribute(typeAttr) || '') : '',
      hasTime: !!r.querySelector('.time')
    });
  });
  return out;
}"""

VIDEO_JS = """() => {
  const v = document.querySelector('video');
  if (!v) return null;
  return {
    t: v.currentTime || 0,
    d: isFinite(v.duration) ? v.duration : 0,
    paused: !!v.paused,
    ended: !!v.ended,
    muted: !!v.muted,
    rate: v.playbackRate || 1,
    src: (v.currentSrc || v.src || '').slice(-80)
  };
}"""

# 切节后播放头常常停在 duration（没回到 0），必须拉回 0 才能真播
PLAYHEAD_JS = """/*CB:PLAYHEAD*/ () => {
  const v = document.querySelector('video');
  if (!v || !isFinite(v.duration) || v.duration <= 0) return null;
  if (v.currentTime >= v.duration - 2) {
    try { v.currentTime = 0; } catch (e) {}
  }
  return {t: v.currentTime, d: v.duration, paused: !!v.paused};
}"""

# video.js 的控制条可能被隐藏，直接调 play() 最稳；失败再退回点击
PLAY_JS = """/*CB:PLAY*/ () => {
  const v = document.querySelector('video');
  if (!v) return {ok: false, paused: null};
  try {
    const p = v.play();
    if (p && typeof p.catch === 'function') p.catch(() => {});
  } catch (e) {}
  return {ok: !v.paused, paused: !!v.paused, t: v.currentTime};
}"""

# 课中弹题（.dialog-test）一次性把状态捞全：题干 / 选项 / 是否已显示答案 / 按钮
QUIZ_JS = """/*CB:QUIZ*/ () => {
  const w = [...document.querySelectorAll('.el-dialog__wrapper.dialog-test')]
    .find((x) => x.offsetWidth || x.offsetHeight);
  if (!w) return null;
  const q = (sel) => { const e = w.querySelector(sel); return e ? (e.innerText || '').trim() : ''; };
  const items = [...w.querySelectorAll('.topic-item')].map((li) => {
    const t = li.querySelector('.item-topic');
    return {
      text: (t ? (t.innerText || '') : (li.innerText || '')).replace(/\\s+/g, ' ').trim(),
      cls: (typeof li.className === 'string') ? li.className : ''
    };
  });
  const body = ((w.querySelector('.el-dialog__body') || w).innerText || '')
      .replace(/\\s+/g, ' ').trim();
  const btns = [...w.querySelectorAll('button')].map((b) => ({
    cls: (typeof b.className === 'string') ? b.className : '',
    txt: (b.innerText || '').trim().slice(0, 10),
    disabled: !!b.disabled
  }));
  return {
    title: q('.topic-title').slice(0, 200),
    body: body.slice(0, 400),
    items: items,
    answered: /正确答案|回答正确|回答错误|答案[：:]/.test(body),
    btns: btns
  };
}"""

# 倍速控件不写死 class：video.js 各版本、各家皮肤名称都不一样。
# 智慧树的实现是 .speedTab（文本 "X 1.5"），鼠标不动时会隐藏，
# 所以调用前必须先悬停播放器把控制条唤出来。
SPEED_BTN_JS = """/*CB:SPEEDBTN*/ () => {
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 8 && r.height > 8 && cs.display !== 'none'
        && cs.visibility !== 'hidden' && parseFloat(cs.opacity || '1') > 0.1;
  };
  const out = [];
  document.querySelectorAll('button, .vjs-button, [class*=rate], [class*=speed]').forEach((el) => {
    if (!shown(el)) return;
    const txt = (el.innerText || '').replace(/\\s+/g, '');
    if (!/^x?\\d(\\.\\d+)?x?$/i.test(txt)) return;
    const r = el.getBoundingClientRect();
    out.push({x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2),
              txt: txt.toLowerCase()});
  });
  return out;
}"""

# 在可见元素里找「数值等于 target 的倍速项」，文本或 class 里的数字都认
SPEED_MENU_JS = """/*CB:SPEEDMENU*/ (target) => {
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width >= 8 && r.height >= 8 && cs.display !== 'none'
        && cs.visibility !== 'hidden' && parseFloat(cs.opacity || '1') > 0.1;
  };
  const rateOf = (el) => {
    const t = (el.innerText || '').replace(/\\s+/g, '');
    if (t.length > 10) return null;                 // 排除整个容器
    const m = t.match(/(\\d+(?:\\.\\d+)?)/);
    return m ? parseFloat(m[1]) : null;
  };
  const cands = [...document.querySelectorAll(
      '.speedTab, [class*=speedTab], .vjs-playback-rate .vjs-menu-item, li, [class*=rate]')];
  for (const el of cands) {
    if (!shown(el)) continue;
    const v = rateOf(el);
    if (v !== null && Math.abs(v - target) < 0.01) {
      const r = el.getBoundingClientRect();
      return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2),
              txt: (el.innerText || '').trim().slice(0, 10)};
    }
  }
  return null;
}"""

# 验证码/人脸遮罩的判定：不能只看「元素存在」。
# 平台会预加载腾讯/易盾 SDK，DOM 里长期躺着 .yidun_popup 之类的空壳，
# 切节瞬间还会短暂渲染一下 —— 只看存在就会把正常页面判成被拦截。
SUSPEND_JS = """/*CB:SUSPEND*/ (selectors) => {
  for (const sel of selectors) {
    let list = [];
    try { list = Array.from(document.querySelectorAll(sel)); } catch (e) { continue; }
    for (const el of list.slice(0, 6)) {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') continue;
      if (parseFloat(cs.opacity || '1') <= 0.1) continue;
      if (r.width < 180 || r.height < 120) continue;          // 空壳/小角标
      if (r.bottom < 0 || r.top > (window.innerHeight + 50)) continue;  // 视口外
      const t = (el.innerText || '').replace(/\\s+/g, '');
      const hasMedia = !!(el.querySelector('iframe, canvas, img'));
      if (/验证|滑块|拖动|拼图|人脸|核验|captcha|verify|robot/i.test(t) || hasMedia) {
        return {sel: sel, w: Math.round(r.width), h: Math.round(r.height),
                text: t.slice(0, 40)};
      }
    }
  }
  return null;
}"""

# Element UI 的弹窗 wrapper 铺满全屏且没有关闭按钮（智慧树的“课程提醒”就是），
# 它会吞掉所有点击 —— 这就是“点目录没反应”的真正原因。
OVERLAY_JS = """/*CB:OVERLAY*/ () => ({
  open: [...document.querySelectorAll('.el-dialog__wrapper')]
        .filter((w) => w.offsetWidth || w.offsetHeight).length,
  locked: (document.body.className || '').indexOf('el-popup-parent--hidden') >= 0
})"""


class WebAdapter(Adapter):
    kind = "web"

    def __init__(self, page, cfg, humanizer, solver, telemetry):
        super().__init__(cfg, humanizer, solver, telemetry)
        self.page = page
        self.sel = {
            "course_list": cfg.get("selectors.course_list", ".course-item"),
            "task_row": cfg.get("selectors.task_row", ".chapter-item"),
            "task_title": cfg.get("selectors.task_title", ".chapter-title"),
            "task_type_attr": cfg.get("selectors.task_type_attr", "data-type"),
            "task_done_class": cfg.get("selectors.task_done_class", "is-done"),
            "play_btn": cfg.get("selectors.play_btn", ".vjs-big-play-btn"),
            "video_el": cfg.get("selectors.video_el", "video"),
            "quiz_entry": cfg.get("selectors.quiz_entry", ".quiz-btn"),
            "question_text": cfg.get("selectors.question_text", ".question-title"),
            "option": cfg.get("selectors.option", ".option-item"),
            "submit": cfg.get("selectors.submit", ".submit-btn"),
            "next": cfg.get("selectors.next", ".next-btn"),
            "discussion_box": cfg.get("selectors.discussion_box", "textarea"),
            "discussion_submit": cfg.get("selectors.discussion_submit", "button.post"),
            "suspend_overlay": cfg.get("selectors.suspend_overlay", ".captcha-modal"),
            "progress_text": cfg.get("selectors.progress_text", ".progress-value"),
            # 课中弹层（智慧树这类平台会在视频中途弹题/弹确认框）
            "popup_question": cfg.get("selectors.popup_question", ".popup-question"),
            "popup_option": cfg.get("selectors.popup_option", ".popup-option"),
            "popup_option_text": cfg.get("selectors.popup_option_text", ""),
            "popup_submit": cfg.get("selectors.popup_submit", ".popup-submit"),
            "popup_close": cfg.get("selectors.popup_close", ""),
            "popup_continue": cfg.get("selectors.popup_continue", ".popup-continue"),
        }

    # ─────────── 生命周期 ───────────
    def prepare(self) -> bool:
        url = self.cfg.get("target_url", "")
        mode = self.cfg.get("login.mode", "manual")

        # 已经是登录态（例如用 open_chrome.ps1 手动登录过）→ 跳过登录流程
        if mode == "none":
            print("[prepare] login.mode=none，跳过登录", flush=True)
        elif mode == "manual":
            self.page.goto(url, wait_until="domcontentloaded")
            self.human.read_pause(self.page, weight=1.0)
            print("\n>>> 请在浏览器窗口里完成登录（含扫码/短信），登录后回到这里按回车继续...", flush=True)
            try:
                input()
            except EOFError:
                pass
        else:
            self.page.goto(url, wait_until="domcontentloaded")
            self.human.read_pause(self.page, weight=1.0)
            if not self._form_login():
                return False

        # 当前页已经是课程目录 → 不要跳走，智慧树 SPA 直接 goto 常会掉回列表页
        if self._present(self.sel["task_row"]):
            self.tele.event("prepare_reuse_page", url=self.page.url[:120])
            return True

        course_url = self.cfg.get("course_url", url)
        self.page.goto(course_url, wait_until="domcontentloaded")
        self.human.read_pause(self.page, weight=1.2)

        if self._present(self.sel["task_row"]):
            return True

        # 落到课程列表页：给一次人工点进去的机会
        if mode == "manual":
            print("\n>>> 没在当前页找到课程目录。请在浏览器里点开课程、展开章节，然后回到这里按回车...", flush=True)
            try:
                input()
            except EOFError:
                pass
            return self._present(self.sel["task_row"])

        return self._present(self.sel["course_list"]) or self._present(self.sel["task_row"])

    def _form_login(self) -> bool:
        user = self.cfg.get("login.username", "")
        pwd = self.cfg.get("login.password", "")
        try:
            self.human.click(self.page, self.page.locator(self.cfg.get("login.username_sel", "#username")))
            self.human.type_text(self.page, user, allow_typo=False)
            self.human.pause(self.page, 0.3, 1.1)
            self.human.click(self.page, self.page.locator(self.cfg.get("login.password_sel", "#password")))
            self.human.type_text(self.page, pwd, allow_typo=False)
            self.human.pause(self.page, 0.4, 1.4)
            self.human.click(self.page, self.page.locator(self.cfg.get("login.submit_sel", "#login-btn")))
            self.human.pause(self.page, 2.0, 4.0)
            return True
        except Exception as exc:
            self.tele.error("login_failed", exc)
            return False

    # ─────────── 任务枚举 ───────────
    def list_tasks(self) -> List[Task]:
        """一次 evaluate 取回全部目录行。

        逐行 locator 查 58 行要 4 分钟（每行多次 CDP 往返），单次 JS 只要几十毫秒。
        """
        args = [
            self.sel["task_row"],
            self.sel["task_title"],
            (str(self.sel["task_done_class"] or "").lstrip(".") or None),
            (self.sel["task_type_attr"] or None),
        ]
        try:
            raw = self.page.evaluate(LIST_ROWS_JS, args) or []
        except Exception as exc:
            self.tele.error("list_rows_failed", exc)
            return []

        tasks: List[Task] = []
        for r in raw:
            title = (r.get("title") or "").strip() or f"节点{int(r.get('i', 0)) + 1}"
            kind = self._kind_of_meta(r, title)
            tasks.append(
                Task(
                    tid=f"r{int(r.get('i', 0)):03d}",
                    kind=kind,
                    title=title,
                    done=bool(r.get("done")),
                )
            )
        self.tele.event("tasks_listed", total=len(tasks), pending=sum(1 for t in tasks if not t.done))
        return [t for t in tasks if not t.done]

    def _kind_of_meta(self, r: Dict[str, Any], title: str) -> str:
        blob = f"{r.get('type') or ''} {title}".lower()
        if any(k in blob for k in ("video", "视频", "音频", "audio")):
            return KIND_VIDEO
        if any(k in blob for k in ("quiz", "测验", "作业", "test", "exam", "题")):
            return KIND_QUIZ
        if any(k in blob for k in ("discuss", "讨论", "问答", "话题")):
            return KIND_DISCUSSION
        if r.get("hasTime"):
            return KIND_VIDEO
        return self.cfg.get("selectors.task_type_default", KIND_DOC)

    def _kind_of(self, row, title: str) -> str:
        raw = ""
        try:
            raw = (row.get_attribute(self.sel["task_type_attr"]) or "").lower()
        except Exception:
            pass
        blob = f"{raw} {title}".lower()
        if any(k in blob for k in ("video", "视频", "音频", "audio")):
            return KIND_VIDEO
        if any(k in blob for k in ("quiz", "测验", "作业", "test", "exam", "题")):
            return KIND_QUIZ
        if any(k in blob for k in ("discuss", "讨论", "问答", "话题")):
            return KIND_DISCUSSION
        # 标题里没线索时按配置的默认类型（智慧树目录全是视频节点）
        try:
            if row.locator(".time").count() > 0:
                return KIND_VIDEO
        except Exception:
            pass
        return self.cfg.get("selectors.task_type_default", KIND_DOC)

    def _is_done(self, row) -> bool:
        # 1) 行内出现“已完成”标记（智慧树的 .time_icofinish 在子节点上）
        done_cls = str(self.sel["task_done_class"] or "").lstrip(".")
        if done_cls:
            for sel in (f".{done_cls}", f"[class*='{done_cls}']"):
                try:
                    if row.locator(sel).count() > 0:
                        return True
                except Exception:
                    pass
        # 2) 行自身带 done class
        try:
            cls = row.get_attribute("class") or ""
            if done_cls and done_cls in cls:
                return True
        except Exception:
            pass
        # 3) 文本里有明确完成字样（100% 不算：智慧树的 73% 是部分完成）
        try:
            txt = row.inner_text(timeout=self.T_SHORT) or ""
            if re.search(r"(已完成|已学完|已看完|\bdone\b)", txt):
                return True
        except Exception:
            pass
        return False

    # ─────────── 目录切换 ───────────
    def _vkey(self, state: Optional[Dict[str, Any]]) -> tuple:
        if not state:
            return (0.0, "")
        return (round(state.get("d") or 0, 1), state.get("src") or "")

    def dismiss_overlays(self, tries: int = 3) -> bool:
        """关掉 Element UI 弹窗（智慧树的“课程提醒”没有关闭按钮，只能 ESC）。"""
        for _ in range(tries):
            try:
                st = self.page.evaluate(OVERLAY_JS) or {}
            except Exception:
                return True
            if not st.get("open") and not st.get("locked"):
                return True
            try:
                self.page.keyboard.press("Escape")
            except Exception:
                pass
            self.human.pause(self.page, 0.4, 0.9)
        try:
            st = self.page.evaluate(OVERLAY_JS) or {}
        except Exception:
            return True
        ok = not st.get("open") and not st.get("locked")
        self.tele.event("dismiss_overlays", ok=ok, **st)
        return ok

    def _open_section(self, task: Task, idx: int) -> Optional[Dict[str, Any]]:
        """点开目录第 idx 节。

        判定标准不只看 src 变化 —— 播放器可能已经停在这一节上（src 不变），
        所以同时接受三种信号：换源 / 播放头回 0 / 时间在前进。
        """
        self.dismiss_overlays()
        before = self._video_state() or {}
        before_key = self._vkey(before)

        row = self.page.locator(self.sel["task_row"]).nth(idx)
        attempts = [
            ("row", row),
            ("title", row.locator(self.sel["task_title"])),
            ("native", row),
        ]

        for how, target in attempts:
            try:
                if target.count() == 0:
                    continue
            except Exception:
                continue
            if how == "native":
                try:
                    target.click(timeout=5000)
                except Exception as exc:
                    self.tele.event("native_click_failed", task=task.tid, detail=str(exc)[:120])
                    continue
            elif not self.human.click(self.page, target):
                continue

            st = self._await_section(task, how, before_key, timeout=14)
            if st:
                return st
            self.dismiss_overlays()

        self.tele.event(
            "section_switch_failed", task=task.tid,
            duration=round(before.get("d") or 0, 1),
            pos=round(before.get("t") or 0, 1),
        )
        return None

    def _expected_duration(self, title: str) -> Optional[float]:
        """目录标题里带时长（如 '石油之诗 1% 00:09:51'），用它校验播放器身份。"""
        m = re.search(r"(\d{1,2}):(\d{2}):(\d{2})", title or "")
        if not m:
            return None
        h, mi, s = (int(x) for x in m.groups())
        return float(h * 3600 + mi * 60 + s)

    def _ensure_playing(self) -> bool:
        """三级兜底启动播放：JS play() → 点画面中心 → 点控制条。"""
        for attempt in range(3):
            if attempt == 0:
                try:
                    self.page.evaluate(PLAY_JS)
                except Exception:
                    pass
                self.human.pause(self.page, 0.45, 0.9)
            elif attempt == 1:
                try:
                    box = self.page.locator("video").first.bounding_box(timeout=2000)
                except Exception:
                    box = None
                if box:
                    self.human.click_at(
                        self.page,
                        box["x"] + box["width"] / 2,
                        box["y"] + box["height"] / 2,
                    )
                self.human.pause(self.page, 0.8, 1.4)
            else:
                try:
                    self.page.locator(self.sel["play_btn"]).first.click(timeout=2500, force=True)
                except Exception:
                    pass
                self.human.pause(self.page, 0.8, 1.4)

            st = self._video_state() or {}
            if st and not st.get("paused"):
                self.tele.event("play_started", how=("js", "video-click", "control")[attempt])
                return True
        return False

    def _await_section(self, task: Task, how: str, before_key: tuple,
                       timeout: float = 14.0) -> Optional[Dict[str, Any]]:
        import time as _t

        expected = self._expected_duration(task.title)
        start = _t.time()
        last_t = None
        reset_done = False
        pressed = False

        while _t.time() - start < timeout:
            st = self._video_state()
            if not st:
                self.human.pause(self.page, 0.5, 1.0)
                continue
            t = st.get("t") or 0.0
            d = st.get("d") or 0.0
            if d <= 1:
                self.human.pause(self.page, 0.5, 1.0)
                continue

            switched = self._vkey(st) != before_key
            advancing = last_t is not None and t > last_t + 0.3
            at_end = t >= d - 2
            paused = bool(st.get("paused"))
            # 身份校验：播放器时长与目录标题里的时长对得上
            same_section = expected is not None and abs(d - expected) <= 3
            is_target = switched or same_section

            if is_target and not at_end and (advancing or not paused):
                self.tele.event(
                    "section_opened", task=task.tid, how=how,
                    duration=round(d, 1), pos=round(t, 1), match=bool(same_section),
                )
                return st

            # 目标节已加载但暂停 —— 三级兜底启动播放
            if is_target and paused and not at_end and not pressed:
                pressed = True
                resumed = self._ensure_playing()
                self.tele.event(
                    "section_paused", task=task.tid,
                    duration=round(d, 1), pos=round(t, 1), resumed=resumed,
                )
                if resumed:
                    st2 = self._video_state() or {}
                    if st2 and (st2.get("d") or 0) > 1:
                        self.tele.event(
                            "section_opened", task=task.tid, how="resume",
                            duration=round(st2.get("d") or 0, 1),
                            pos=round(st2.get("t") or 0, 1), match=True,
                        )
                        return st2
                continue

            if switched and at_end and not reset_done:
                reset_done = True
                try:
                    fixed = self.page.evaluate(PLAYHEAD_JS) or {}
                except Exception:
                    fixed = {}
                if (fixed.get("t") or 0) < (fixed.get("d") or 1) - 2:
                    self.tele.event(
                        "playhead_reset", task=task.tid,
                        pos=round(fixed.get("t") or 0, 1),
                        dur=round(fixed.get("d") or 0, 1),
                    )
                    self.human.click(self.page, self.page.locator(self.sel["play_btn"]))
                    self.human.pause(self.page, 1.0, 2.0)
                    st2 = self._video_state() or {}
                    if st2 and (st2.get("d") or 0) > 1 and not st2.get("paused"):
                        self.tele.event(
                            "section_opened", task=task.tid, how="playhead",
                            duration=round(st2.get("d") or 0, 1),
                            pos=round(st2.get("t") or 0, 1),
                        )
                        return st2

            last_t = t
            self.human.pause(self.page, 0.45, 0.9)
        return None

    # ─────────── 执行 ───────────
    def run_task(self, task: Task) -> bool:
        self.tele.event("task_begin", task=task.tid, kind2=task.kind, title=task.title)
        self.tele.shot(self.page, f"begin_{task.tid}")

        idx = int(task.tid[1:]) if task.tid[1:].isdigit() else -1
        try:
            total = self.page.locator(self.sel["task_row"]).count()
        except Exception:
            total = 0
        if not (0 <= idx < total):
            self.tele.event("task_missing", task=task.tid, idx=idx, total=total)
            return False

        opened = self._open_section(task, idx)
        if opened is None:
            return False

        ok = False
        if task.kind == KIND_VIDEO:
            ok = self._play_video(task, opened)
        elif task.kind == KIND_QUIZ:
            ok = self._do_quiz(task)
        elif task.kind == KIND_DISCUSSION:
            ok = self._post_discussion(task)
        else:
            ok = self._read_doc(task)

        if ok:
            task.done = True
        self.tele.event("task_end", task=task.tid, ok=ok)
        return ok

    # ---------- 视频 ----------
    def _play_video(self, task: Task, initial: Optional[Dict[str, Any]] = None) -> bool:
        human = self.human
        state = initial or self._video_state()
        if not state or not state.get("d"):
            self.dismiss_overlays()
            human.click(self.page, self.page.locator(self.sel["play_btn"]))
            human.pause(self.page, 1.0, 2.5)
            state = self._video_state()
        if not state or not state.get("d"):
            self.tele.event("video_not_found", task=task.tid)
            return False

        # 换源后 playbackRate 会被重置，每次进小节都要重新设一遍
        self._apply_speed()

        last_t = 0.0
        stall = 0
        end_wait = 0
        start_t = None
        t = d = 0.0
        ended = False
        while True:
            if not self._beat():
                return False
            if not self._handle_popup(task):
                return False
            state = self._video_state()
            if not state:
                return False
            t, d, paused, ended = state["t"], state["d"], state["paused"], state["ended"]
            if start_t is None:
                start_t = t

            # 真正结束
            if ended:
                break

            # 到末尾但播放器没发 ended（video.js 常见）：
            # 不能立刻退出，否则平台的“本节完成”回调不会被触发，进度不认。
            if d and t >= d - 1.5:
                end_wait += 1
                if end_wait >= 5:
                    self.tele.event(
                        "video_end_soft", task=task.tid,
                        pos=round(t, 1), dur=round(d, 1),
                    )
                    break
                if paused:
                    human.click(self.page, self.page.locator(self.sel["play_btn"]))
                human.pause(self.page, 2.0, 3.5)
                continue

            if paused:
                stall += 1
                if stall >= 2:
                    self.tele.event("video_resume", task=task.tid, at=round(t))
                    self._resume_playback()
                    stall = 0
                human.pause(self.page, 0.8, 2.0)
                continue
            if abs(t - last_t) < 0.2:
                stall += 1
                if stall >= 6:
                    self.tele.event("video_stalled", task=task.tid, at=round(t))
                    return False
            else:
                stall = 0
            last_t = t
            human.pause(self.page, 2.0, 6.0)
            if self._rng().random() < 0.35:
                human.fidget(self.page)

        self.tele.event(
            "video_end", task=task.tid,
            start=round(start_t or 0, 1), end=round(t, 1),
            duration=round(d or 0, 1), natural=bool(ended),
        )
        human.pause(self.page, 1.5, 4.0)
        return True

    # ---------- 课中弹题 ----------
    def _quiz_state(self) -> Optional[Dict[str, Any]]:
        try:
            return self.page.evaluate(QUIZ_JS) or None
        except Exception:
            return None

    def _quiz_click_option(self, idx: int) -> bool:
        try:
            locs = self.page.locator(self.sel["popup_option"])
            if not (0 <= idx < locs.count()):
                return False
            return self.human.click(self.page, locs.nth(idx))
        except Exception:
            return False

    @staticmethod
    def _correct_indices_from_body(body: str, items: List[Dict[str, Any]]) -> List[int]:
        """从「正确答案：B」或「正确答案：洛克菲勒」里解析出下标（支持多选，如 ABC）。"""
        idxs: List[int] = []
        if not body:
            return idxs
        m = re.search(r"正确答案[：:\s]*([A-H][A-H、,，\s]*)", body)
        if m:
            for ch in m.group(1):
                if "A" <= ch <= "H":
                    i = ord(ch) - 65
                    if 0 <= i < len(items) and i not in idxs:
                        idxs.append(i)
        if idxs:
            return idxs
        m = re.search(r"正确答案[：:\s]*(.+)", body)
        if m:
            tail = m.group(1)
            for i, it in enumerate(items):
                t = (it.get("text") or "").strip()
                if t and t in tail and i not in idxs:
                    idxs.append(i)
        return idxs

    @staticmethod
    def _correct_index_from_body(body: str, items: List[Dict[str, Any]]) -> Optional[int]:
        idxs = WebAdapter._correct_indices_from_body(body, items)
        return idxs[0] if idxs else None

    def _quiz_close(self) -> bool:
        """关掉弹题，并确认真的关掉了（不关掉后面所有点击都会被吃）。"""
        try:
            self.page.keyboard.press("Escape")
        except Exception:
            pass
        self.human.pause(self.page, 0.4, 0.9)
        if self._quiz_state() is None:
            return True

        if self.sel.get("popup_close"):
            loc = self._visible_locator(self.sel["popup_close"])
            if loc and self.human.click(self.page, loc):
                self.human.pause(self.page, 0.5, 1.0)
                if self._quiz_state() is None:
                    self.tele.event("quiz_closed", how="x-button")
                    return True

        for sel in (".dialog-test .el-dialog__footer .el-button",
                    ".dialog-test .el-button--primary",
                    ".dialog-test .el-button"):
            loc = self._visible_locator(sel)
            if loc and self.human.click(self.page, loc):
                self.human.pause(self.page, 0.5, 1.0)
                if self._quiz_state() is None:
                    self.tele.event("quiz_closed", how=sel)
                    return True

        # 最后兜底：直接收起 wrapper 并解锁 body（遮挡层不产生业务数据）
        try:
            self.page.evaluate("""() => {
              document.querySelectorAll('.el-dialog__wrapper.dialog-test').forEach((w) => {
                w.style.display = 'none';
              });
              document.body.classList.remove('el-popup-parent--hidden');
            }""")
            self.human.pause(self.page, 0.45, 0.9)
        except Exception:
            pass
        ok = self._quiz_state() is None
        self.tele.event("quiz_closed", how="dom-hide", ok=ok)
        return ok

    def _resume_playback(self) -> bool:
        """把视频重新播起来。卡住时轻微拖动播放头再 play，比重试点击有效。"""
        for _ in range(3):
            if self._ensure_playing():
                st = self._video_state() or {}
                if st and not st.get("paused"):
                    return True
            try:
                self.page.evaluate("""() => {
                  const v = document.querySelector('video');
                  if (!v) return;
                  try { v.currentTime = Math.max(0, v.currentTime + 0.3); } catch (e) {}
                  const p = v.play(); if (p && p.catch) p.catch(() => {});
                }""")
            except Exception:
                pass
            self.human.pause(self.page, 1.0, 1.8)
        st = self._video_state() or {}
        return bool(st) and not st.get("paused")

    def _handle_quiz(self, task: Task) -> None:
        """答题 → 答错按正确答案重选 → 关闭弹窗 → 恢复播放。"""
        self.tele.event("quiz_seen", task=task.tid)
        for _round in range(3):
            st = self._quiz_state()
            if not st:
                break
            items = st.get("items") or []
            if not items:
                self.tele.event("quiz_no_options", task=task.tid)
                self._quiz_close()
                break

            # 已经显示答案：按正确答案重选（多选逐个点），然后关窗
            if st.get("answered"):
                idxs = self._correct_indices_from_body(st.get("body") or "", items)
                if idxs:
                    self.tele.event("quiz_corrective", task=task.tid, indexes=idxs)
                    for i in idxs:
                        self._quiz_click_option(i)
                        self.human.pause(self.page, 0.35, 0.8)
                    self.human.pause(self.page, 0.5, 1.0)
                if self._quiz_close():
                    break
                continue

            question = st.get("title") or ""
            options = [(it.get("text") or "").strip() for it in items]
            is_multi = ("多选" in question) or any(
                "checkbox" in (it.get("cls") or "") for it in items)
            # 弹题挡着播放，看题+思考要短：总计 ~3-7 秒
            self.human.pause(self.page, 0.6, 1.5)
            self.human.quiz_pause(self.page)
            decision = self.solver.decide(question, options)
            self.tele.event(
                "popup_quiz", task=task.tid, source=decision.source,
                index=decision.index, mistaken=decision.mistaken,
                multi=is_multi, question=question[:60],
            )
            self._quiz_click_option(decision.index)
            self.human.pause(self.page, 0.45, 0.9)
            if is_multi:
                # 多选题：再补选一个“像正确答案”的（弹题不计成绩，目的是让弹窗能关）
                extra = [i for i in range(len(options)) if i != decision.index]
                if extra:
                    pick = extra[self._rng().randrange(len(extra))]
                    self.tele.event("quiz_multi_extra", task=task.tid, index=pick)
                    self._quiz_click_option(pick)
                self.human.pause(self.page, 0.5, 1.0)

            st2 = self._quiz_state()
            if st2 and st2.get("answered"):
                idxs = self._correct_indices_from_body(
                    st2.get("body") or "", st2.get("items") or items)
                if idxs:
                    self.tele.event("quiz_corrective", task=task.tid, indexes=idxs)
                    for i in idxs:
                        self._quiz_click_option(i)
                        self.human.pause(self.page, 0.35, 0.8)
                    self.human.pause(self.page, 0.5, 1.0)
            elif st2:
                loc = self._visible_locator(self.sel["popup_submit"]) if self.sel.get("popup_submit") else None
                if loc is not None:
                    try:
                        if not loc.is_disabled():
                            self.human.click(self.page, loc)
                            self.human.pause(self.page, 1.0, 2.0)
                    except Exception:
                        pass
                    st3 = self._quiz_state()
                    if st3 and st3.get("answered"):
                        idx = self._correct_index_from_body(
                            st3.get("body") or "", st3.get("items") or items)
                        if idx is not None:
                            self._quiz_click_option(idx)
                            self.human.pause(self.page, 1.0, 2.0)

            if self._quiz_close():
                break

        self.tele.event("popup_quiz_done", task=task.tid, closed=self._quiz_state() is None)
        playing = self._resume_playback()
        self.tele.event("quiz_resumed", task=task.tid, playing=playing,
                        pos=round((self._video_state() or {}).get("t") or 0, 1))

    # ---------- 课中弹层 ----------
    def _handle_popup(self, task: Task) -> bool:
        """视频播放中出现的弹题 / 继续学习确认 / 验证遮罩。

        返回 False 表示应当终止当前任务（被风控拦下）。
        """
        # 1) 危险遮罩优先
        if self.is_suspended():
            self.tele.event("popup_suspend", task=task.tid)
            return False

        # 2) 课中弹题：答完必须关窗，否则视频起不来
        if self._quiz_state():
            self._handle_quiz(task)
            return True

        # 3) “继续学习 / 还在看吗”确认框
        if self._present(self.sel["popup_continue"]):
            self.tele.event("popup_continue", task=task.tid)
            self.human.click(self.page, self.page.locator(self.sel["popup_continue"]).first)
            self.human.pause(self.page, 0.6, 1.8)
            return True

        # 4) 任何铺满全屏的 Element UI 弹窗（课程提醒之类）——不关掉后面全点不动
        try:
            st = self.page.evaluate(OVERLAY_JS) or {}
            if st.get("open") or st.get("locked"):
                self.tele.event("overlay_seen", task=task.tid, **st)
                self.dismiss_overlays()
        except Exception:
            pass

        return True

    def _video_state(self) -> Optional[Dict[str, Any]]:
        try:
            return self.page.evaluate(VIDEO_JS)
        except Exception:
            return None

    # ---------- 测验 ----------
    def _do_quiz(self, task: Task) -> bool:
        human = self.human
        human.read_pause(self.page, weight=1.3)

        for q_i in range(self.cfg.geti("selectors.max_questions", 40)):
            if not self._beat():
                return False
            if not self._present(self.sel["question_text"]):
                self.tele.event("quiz_no_more_questions", task=task.tid, answered=q_i)
                break

            q_text = self._text_of(self.page.locator(self.sel["question_text"]).first) or ""
            opt_locs = self.page.locator(self.sel["option"]).all()
            options = [self._text_of(o) for o in opt_locs]
            if not options:
                self.tele.event("quiz_no_options", task=task.tid, q=q_i)
                break

            human.read_pause(self.page, weight=len(q_text) / 24.0)
            human.think_pause(self.page, len(q_text))

            decision = self.solver.decide(q_text, options)
            self.tele.event(
                "answer",
                task=task.tid,
                q=q_i,
                source=decision.source,
                index=decision.index,
                mistaken=decision.mistaken,
                confidence=round(decision.confidence, 2),
                question=q_text[:60],
            )
            if not self.human.click(self.page, opt_locs[decision.index]):
                self.tele.event("option_click_failed", task=task.tid, q=q_i, index=decision.index)
                break
            human.pause(self.page, 0.6, 2.4)

            if self._present(self.sel["submit"]):
                self.human.click(self.page, self.page.locator(self.sel["submit"]).first)
                human.pause(self.page, 1.2, 3.6)

            if self._present(self.sel["next"]):
                self.human.click(self.page, self.page.locator(self.sel["next"]).first)
                human.pause(self.page, 1.0, 3.0)
            else:
                break
        return True

    # ---------- 文档 ----------
    def _read_doc(self, task: Task) -> bool:
        human = self.human
        human.read_pause(self.page, weight=2.2)
        for _ in range(self._rng().randint(2, 5)):
            if not self._beat():
                return False
            human.scroll_page(self.page, total=self._rng().uniform(400, 1100))
        human.pause(self.page, 2.0, 7.0)
        return True

    # ---------- 讨论 ----------
    def _post_discussion(self, task: Task) -> bool:
        human = self.human
        human.read_pause(self.page, weight=1.0)
        draft = self.cfg.get("content.discussion_text", "")
        if not self._present(self.sel["discussion_box"]):
            self.tele.event("discussion_box_missing", task=task.tid)
            return True
        self.human.click(self.page, self.page.locator(self.sel["discussion_box"]).first)
        human.pause(self.page, 0.4, 1.2)
        human.type_text(self.page, draft)
        human.pause(self.page, 1.5, 4.0)
        if self._present(self.sel["discussion_submit"]):
            self.human.click(self.page, self.page.locator(self.sel["discussion_submit"]).first)
            human.pause(self.page, 1.0, 3.0)
        return True

    # ─────────── 探针 ───────────
    def is_suspended(self) -> bool:
        """返回 True 表示真的被验证码/人脸核验挡住了（不是空壳节点）。"""
        raw = str(self.sel.get("suspend_overlay") or "")
        selectors = [s.strip() for s in raw.split(",") if s.strip()]
        if not selectors:
            return False
        try:
            hit = self.page.evaluate(SUSPEND_JS, selectors)
        except Exception:
            return False
        if not hit:
            return False
        self.tele.event(
            "suspend_detected",
            sel=hit.get("sel"),
            size=f"{hit.get('w')}x{hit.get('h')}",
            text=hit.get("text"),
        )
        return True

    def progress_state(self) -> str:
        try:
            txt = self._text_of(self.page.locator(self.sel["progress_text"]).first) or ""
        except Exception:
            return "ok"
        if re.search(r"(^0(\.0+)?%?$|已重置|未开始)", txt.strip()):
            return "reset"
        return "ok"

    # ─────────── 工具 ───────────
    T_SHORT = 600      # 探测用：元素不存在要立刻返回，不能等默认 30s
    T_MID = 3000
    T_NAV = 30000

    def _present(self, selector: str) -> bool:
        """页面里可能存在多个同名节点（旧的隐藏 wrapper），要找真正可见的那个。"""
        return self._visible_locator(selector) is not None

    def _visible_locator(self, selector: str):
        if not selector:
            return None
        try:
            loc = self.page.locator(selector)
            total = min(loc.count(), 8)
        except Exception:
            return None
        for i in range(total):
            el = loc.nth(i)
            try:
                if el.is_visible(timeout=self.T_SHORT):
                    return el
            except Exception:
                continue
        return None

    def _text_of(self, loc) -> str:
        try:
            return (loc.inner_text(timeout=self.T_SHORT) or "").strip()
        except Exception:
            pass
        try:
            return (loc.text_content(timeout=self.T_SHORT) or "").strip()
        except Exception:
            return ""


    # ─────────── 倍速 ───────────
    def _apply_speed(self) -> Optional[float]:
        """优先用播放器自带的倍速控件，点不到才退回改 playbackRate。

        为什么优先用控件：进度按平台自己累计的有效时长算，
        用它自己的倍速入口，折算规则由平台负责，不会被当成异常。
        """
        try:
            target = float(self.human.video_speed())
        except Exception:
            target = 1.0
        if abs(target - 1.0) < 0.01:
            return 1.0


        # 1) 已经是目标倍速？（换到同清晰度的小节时播放器会保留上一节的倍速）
        cur = (self._video_state() or {}).get("rate")
        if cur and abs(float(cur) - target) < 0.01:
            self.tele.event("speed_set", via="already", target=target, actual=cur)
            return cur

        # 2) 悬停播放器把控制条唤出来（智慧树的倍速项平时是隐藏的）
        try:
            box = self.page.locator("video").first.bounding_box(timeout=2000)
            if box:
                self.human.move_to(
                    self.page,
                    box["x"] + box["width"] / 2,
                    box["y"] + box["height"] / 2,
                )
                self.human.pause(self.page, 0.5, 1.0)
        except Exception:
            pass

        # 3) 找倍速按钮，**悬停**它让列表展开（智慧树是 hover 展开，点击反而会收起）
        try:
            btns = self.page.evaluate(SPEED_BTN_JS) or []
        except Exception:
            btns = []
        if btns:
            b = btns[0]
            self.human.move_to(self.page, b["x"], b["y"])
            self.human.pause(self.page, 0.6, 1.1)

        try:
            item = self.page.evaluate(SPEED_MENU_JS, target)
        except Exception:
            item = None

        # 3b) 有些皮肤是点击展开，再试一次
        if item is None and btns:
            self.human.click_at(self.page, btns[0]["x"], btns[0]["y"])
            self.human.pause(self.page, 0.5, 1.0)
            try:
                item = self.page.evaluate(SPEED_MENU_JS, target)
            except Exception:
                item = None

        if item:
            self.human.click_at(self.page, item["x"], item["y"])
            self.human.pause(self.page, 0.4, 0.9)
            actual = (self._video_state() or {}).get("rate")
            if actual and abs(float(actual) - target) < 0.01:
                self.tele.event("speed_set", via="ui", target=target,
                                actual=actual, text=item.get("txt"))
                return actual
            self.tele.event("speed_ui_miss", target=target, actual=actual,
                            text=item.get("txt"))

        # 4) 兜底：直接改 playbackRate
        try:
            self.page.evaluate(
                "(r) => { const v = document.querySelector('video'); if (v) v.playbackRate = r; }",
                target,
            )
            self.human.pause(self.page, 0.3, 0.7)
        except Exception:
            pass
        actual = (self._video_state() or {}).get("rate")
        self.tele.event("speed_set", via="js", target=target, actual=actual)
        return actual

    def _beat(self) -> bool:
        return super()._beat()
