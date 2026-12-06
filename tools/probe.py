#!/usr/bin/env python
"""智慧树（或任意平台）选择器探测工具。

它做三件事：
  1. 打开浏览器让你手动登录、手动进到课程学习页；
  2. 读当前页面 DOM，统计高频 class、找出 video、列出浮层；
  3. 打印当前 URL（含 courseId）+ 一份可直接粘进 config 的 selectors 片段。

用法：
    python tools\\probe.py                          # 默认 profile=zhihuishu
    python tools\\probe.py --profile myacc --url https://xxx
    python tools\\probe.py --json out.json --watch  # 每 5 秒重扫一次

analyze() 是纯函数，不依赖浏览器，selftest 会单独测它。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ────────────────────────── 页面侧脚本 ──────────────────────────

ANALYZE_JS = r"""/*CB:PROBE*/ () => {
  const selOf = (el) => {
    if (!el || !el.tagName) return null;
    const cls = (typeof el.className === 'string')
      ? el.className.trim().split(/\s+/).filter(Boolean) : [];
    if (cls.length) return el.tagName.toLowerCase() + '.' + cls.join('.');
    return el.tagName.toLowerCase();
  };
  const clsOf = (el) => (typeof el.className === 'string')
    ? el.className.trim().split(/\s+/).filter(Boolean) : [];

  const text = (el) => ((el && el.innerText) || '').replace(/\s+/g, ' ').trim().slice(0, 80);

  // 1) 视频元素
  const videos = [...document.querySelectorAll('video')].map((v) => {
    const r = v.getBoundingClientRect();
    return {
      tag: 'video',
      parent: selOf(v.parentElement),
      duration: isFinite(v.duration) ? Math.round(v.duration) : null,
      paused: !!v.paused,
      muted: !!v.muted,
      w: Math.round(r.width),
      h: Math.round(r.height),
      src: (v.currentSrc || v.src || '').slice(0, 120)
    };
  });

  // 2) 高频 class（目录行、按钮、选项都在这里）
  const freq = new Map();
  [...document.querySelectorAll('[class]')].forEach((el) => {
    if (typeof el.className !== 'string') return;
    clsOf(el).forEach((c) => {
      const rec = freq.get(c) || { cls: c, count: 0, sample: '', tag: el.tagName.toLowerCase() };
      rec.count += 1;
      if (!rec.sample) rec.sample = text(el);
      freq.set(c, rec);
    });
  });
  const classFreq = [...freq.values()]
    .filter((r) => r.count >= 2 && r.count <= 400)
    .sort((a, b) => b.count - a.count)
    .slice(0, 60);

  // 3) 浮层（验证码 / 弹题 / 确认框）
  const overlays = [...document.querySelectorAll('div, section')].filter((d) => {
    const s = getComputedStyle(d);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    const fixedish = s.position === 'fixed' || s.position === 'absolute';
    return fixedish && d.offsetWidth > 180 && d.offsetHeight > 100;
  }).slice(0, 15).map((d) => ({
    selector: selOf(d),
    text: text(d),
    hasVideo: !!d.querySelector('video'),
    hasRadio: !!d.querySelector('input[type=radio], .radio, [class*=option], [class*=node]')
  }));

  // 4) 目录行采样：找“同类兄弟节点很多”的容器
  const rowGroups = [];
  [...document.querySelectorAll('[class]')].forEach((el) => {
    if (typeof el.className !== 'string') return;
    const kids = el.children ? el.children.length : 0;
    if (kids < 2 || kids > 300) return;
    const first = el.children[0];
    if (!first) return;
    const sig = selOf(first);
    if (!sig) return;
    rowGroups.push({ parent: selOf(el), child: sig, n: kids, sample: text(first) });
  });
  rowGroups.sort((a, b) => b.n - a.n);

  // 5) 已完成标记候选
  const doneHints = classFreq
    .filter((r) => /(finish|finish|done|complete|ok|right|pass|icon)/i.test(r.cls))
    .slice(0, 10);

  return {
    url: location.href,
    title: document.title,
    ready: document.readyState,
    videos: videos,
    classFreq: classFreq,
    overlays: overlays,
    rowGroups: rowGroups.slice(0, 12),
    doneHints: doneHints
  };
}"""

# ────────────────────────── 纯函数：分析 ──────────────────────────

_NOISE = {
    "clearfix", "fl", "fr", "hide", "hidden", "active", "on", "off", "show",
    "cursor", "pointer", "ellipsis", "text", "left", "right", "center",
    "container", "wrapper", "row", "col", "flex", "box", "item", "content",
}

_ROW_HINT = ("video", "chapter", "catalog", "lesson", "section", "node", "list", "cours")
_TITLE_HINT = ("title", "name", "text")
_PLAY_HINT = ("play", "start", "btn")
_Q_HINT = ("question", "describe", "stem", "title", "topic_text", "ask")
_OPT_HINT = ("option", "node", "radio", "choice", "answer", "item")
_SUSPEND_HINT = ("yidun", "captcha", "verify", "face", "risk", "abnormal", "vcode")

_TAG_PREFIX = ("div.", "span.", "a.", "li.", "ul.", "p.", "section.", "button.", "input.")


def _to_css(sel: Optional[str]) -> Optional[str]:
    """'div.clearfix.video' → '.clearfix.video'，只保留 class 部分。"""
    if not sel:
        return None
    s = sel.strip()
    for p in _TAG_PREFIX:
        if s.startswith(p):
            return "." + s[len(p):]
    if s.startswith("#") or s.startswith("."):
        return s
    return s if "." in s else s


def _score(cls: str, hints, count: int) -> int:
    low = cls.lower()
    s = 0
    if any(h in low for h in hints):
        s += 10
    if low in _NOISE:
        s -= 8
    if 3 <= count <= 60:
        s += 4
    elif count > 120:
        s -= 4
    return s


def analyze(payload: Dict[str, Any]) -> Dict[str, Any]:
    """把页面采样结果压成一份 selectors 建议 + 可读报告。纯函数，可单测。"""
    payload = payload or {}
    class_freq: List[Dict[str, Any]] = payload.get("classFreq") or []
    overlays: List[Dict[str, Any]] = payload.get("overlays") or []
    row_groups: List[Dict[str, Any]] = payload.get("rowGroups") or []
    videos: List[Dict[str, Any]] = payload.get("videos") or []

    row_child_cls = {_to_css(g.get("child")) for g in row_groups if g.get("child")}

    def ranked(hints, extra: Optional[List[Dict[str, Any]]] = None,
               prefer_high_count: bool = False) -> List[Dict[str, Any]]:
        pool = list(class_freq) + list(extra or [])
        scored = []
        for r in pool:
            cls = r.get("cls") or _to_css(r.get("child")) or ""
            cls = cls.lstrip(".")
            count = int(r.get("count") or r.get("n") or 0)
            s = _score(cls, hints, count)
            if "." + cls in row_child_cls:
                s += 6                      # 目录行候选加权
            if s <= 0:
                continue
            scored.append((s, count, cls))
        scored.sort(key=lambda x: (x[0], x[1] if prefer_high_count else -x[1]), reverse=True)
        return [{"cls": c, "count": n} for _, n, c in scored]

    def best(hints, extra=None, prefer_high_count: bool = False) -> Optional[str]:
        res = ranked(hints, extra, prefer_high_count)
        return "." + res[0]["cls"] if res else None

    row_cls = best(_ROW_HINT, extra=row_groups)
    title_cls = best(_TITLE_HINT) or row_cls
    play_cls = best(_PLAY_HINT)
    done_cls = None
    for r in payload.get("doneHints") or []:
        if (r.get("cls") or "").lower() not in _NOISE:
            done_cls = "." + r["cls"]
            break

    # 题干通常只出现一次，选项出现多次 —— 用出现次数区分
    popup_q = best(_Q_HINT)
    popup_opt = best(_OPT_HINT, prefer_high_count=True) or popup_q

    suspend = sorted(
        {_to_css(o.get("selector")) for o in overlays
         if any(h in ((o.get("selector") or "") + " " + (o.get("text") or "")).lower()
                for h in _SUSPEND_HINT)}
    )

    suggested = {
        "task_row": row_cls or "",
        "task_title": title_cls or "",
        "play_btn": play_cls or "",
        "video_el": "video",
        "task_done_class": (done_cls or "").lstrip("."),
        "popup_question": popup_q or "",
        "popup_option": popup_opt or "",
        "suspend_overlay": ", ".join(s for s in suspend if s),
    }

    return {
        "url": payload.get("url") or "",
        "title": payload.get("title") or "",
        "videos": videos,
        "suggested": {k: v for k, v in suggested.items() if v},
        "top_classes": [
            {"cls": r.get("cls"), "count": r.get("count"), "sample": (r.get("sample") or "")[:40]}
            for r in class_freq[:15]
        ],
        "row_groups": row_groups[:6],
        "overlays": overlays[:6],
        "warnings": _warnings(payload, videos, class_freq),
    }


def _warnings(payload, videos, class_freq) -> List[str]:
    out: List[str] = []
    if not videos:
        out.append("页面上没有 <video>：可能还没进到播放页，或者视频在 iframe 里（probe 看不到跨域 iframe 内部）。")
    if not class_freq:
        out.append("没扫到任何 class：页面可能还没加载完，等几秒再扫。")
    url = (payload.get("url") or "").lower()
    if "iframe" in url:
        out.append("当前 URL 就是 iframe 地址，请在主窗口里也跑一次。")
    return out


# ────────────────────────── 报告输出 ──────────────────────────

def _print_report(rep: Dict[str, Any]) -> None:
    line = "─" * 66
    print(f"\n{line}\n  URL   {rep['url']}\n  TITLE {rep['title']}\n{line}")

    vids = rep["videos"]
    print(f"\n[视频] 找到 {len(vids)} 个 <video>")
    for v in vids[:5]:
        print(f"   parent={v.get('parent')}  duration={v.get('duration')}s  "
              f"{v.get('w')}x{v.get('h')}  muted={v.get('muted')}")

    print("\n[建议 selectors]（粘进 config.yaml，不认识的留空）")
    for k, v in rep["suggested"].items():
        print(f"   {k}: \"{v}\"")

    print("\n[高频 class 前 15]（上面建议不对时，从这里人工挑）")
    for r in rep["top_classes"]:
        print(f"   {str(r['count']).rjust(4)}  .{r['cls']:<28} {r['sample']}")

    if rep["row_groups"]:
        print("\n[疑似目录容器]")
        for g in rep["row_groups"]:
            print(f"   parent={g.get('parent'):<30} child={g.get('child')}  n={g.get('n')}  {str(g.get('sample'))[:30]}")

    if rep["overlays"]:
        print("\n[浮层]（验证码 / 弹题 / 确认框）")
        for o in rep["overlays"]:
            print(f"   {o.get('selector')}  radioish={o.get('hasRadio')}  「{str(o.get('text'))[:40]}」")

    if rep["warnings"]:
        print("\n[提醒]")
        for w in rep["warnings"]:
            print(f"   ! {w}")
    print()


def _yaml_snippet(rep: Dict[str, Any]) -> str:
    lines = ["selectors:"]
    for k, v in rep["suggested"].items():
        lines.append(f'  {k}: "{v}"')
    return "\n".join(lines)


# ────────────────────────── 浏览器侧 ──────────────────────────

def _dump(cfg, args, payload: Dict[str, Any]) -> Dict[str, Any]:
    rep = analyze(payload)
    _print_report(rep)

    profile = getattr(args, "profile", None) or "probe"
    out_dir = os.path.join(cfg.get("paths.data_root", "data"), profile)
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "probe.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    snippet_path = os.path.join(out_dir, "selectors.yaml")
    with open(snippet_path, "w", encoding="utf-8") as fh:
        fh.write(_yaml_snippet(rep) + "\n")
    print(f"[probe] 原始数据 → {json_path}")
    print(f"[probe] 选择器片段 → {snippet_path}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=2)
        print(f"[probe] 报告 → {args.json}")
    return rep


_STUDY_URL_HINTS = ("stustudy", "studyvideo", "courseid=", "/learn", "/study", "onlinestuh5")


def gather(page) -> Dict[str, Any]:
    """在主文档 + 所有 iframe 里各扫一遍再合并。

    智慧树这类平台常把播放器放进 iframe，只扫顶层文档会得到 video=0。
    """
    frames = []
    try:
        frames = list(page.frames)
    except Exception:
        try:
            frames = [page.main_frame]
        except Exception:
            frames = [page]

    merged: Dict[str, Any] = {
        "url": "", "title": "", "videos": [],
        "classFreq": [], "overlays": [], "rowGroups": [], "doneHints": [],
        "frames": len(frames),
    }
    best = -1
    for fr in frames:
        try:
            payload = fr.evaluate(ANALYZE_JS) or {}
        except Exception:
            continue
        if not payload:
            continue
        if payload.get("videos"):
            merged["videos"].extend(payload["videos"])
        count = len(payload.get("classFreq") or [])
        if count > best:
            best = count
            merged["classFreq"] = payload.get("classFreq") or []
            merged["rowGroups"] = payload.get("rowGroups") or []
            merged["doneHints"] = payload.get("doneHints") or []
            merged["overlays"] = payload.get("overlays") or []
            if payload.get("url"):
                merged["url"] = payload["url"]
            if payload.get("title"):
                merged["title"] = payload["title"]

    if not merged["url"]:
        try:
            merged["url"] = page.url
        except Exception:
            pass
    return merged


def is_player_page(payload: Dict[str, Any]) -> bool:
    """判断当前是不是「真正的课程播放页」。

    登录页/课程落地页都可能：
      * 带一个 10 秒宣传视频；
      * URL 里出现 stustudy 字样但实际渲染的是「我的学堂」列表。
    所以必须真的有 <video>，再看 URL 特征或视频尺寸/时长。
    """
    vids = payload.get("videos") or []
    if not vids:
        return False
    url = (payload.get("url") or "").lower()
    if any(k in url for k in _STUDY_URL_HINTS):
        return True
    for v in vids:
        duration = v.get("duration") or 0
        w = v.get("w") or 0
        h = v.get("h") or 0
        if duration >= 120 and w >= 300 and h >= 160:
            return True
    return False


def run(args) -> int:
    from coursebot.browser import BrowserDepsMissing, attach, launch
    from coursebot.config import Config

    cfg = Config.load(args.config)
    cfg.raw["account_id"] = args.profile

    # ── 打开/附着浏览器 ──────────────────────────────────────────
    if args.cdp:
        print(f"[probe] 附着到 {args.cdp}")
        try:
            sess = attach(args.cdp)
        except Exception as exc:
            print(f"附着失败: {exc}", file=sys.stderr)
            return 2
    else:
        print(f"[probe] profile = {args.profile}")
        try:
            sess = launch(cfg, args.profile, headed=True, root=cfg.get("paths.profile_root", "profiles"))
        except BrowserDepsMissing as exc:
            print(f"\n{exc}\n", file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"浏览器启动失败: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2

    try:
        page = sess.page
        if not args.cdp:
            page.goto(args.url, wait_until="domcontentloaded")

        # ── 模式 A：人工按回车 ──────────────────────────────────
        if not args.auto:
            print("\n" + "=" * 66)
            print("  浏览器已打开。请在里面完成：")
            print("    1. 登录（扫码 / 账号密码都行）")
            print("    2. 点进你要刷的那门课，进到能看到视频和左侧目录的页面")
            print("  完成后回到这里按回车开始扫描。")
            print("=" * 66 + "\n")
            try:
                input(">>> 按回车扫描…")
            except EOFError:
                pass
            _dump(cfg, args, page.evaluate(ANALYZE_JS) or {})
            return 0

        # ── 模式 B：自动等待，检测到播放页就抓 ──────────────────
        print(f"\n[auto] 等你登录并进入课程播放页，最多等 {args.timeout}s（每 {args.interval}s 看一眼）\n")
        deadline = time.time() + args.timeout
        last_url = ""
        while time.time() < deadline:
            try:
                payload = page.evaluate(ANALYZE_JS) or {}
            except Exception as exc:
                print(f"[auto] 页面读取失败（可能正在跳转）: {type(exc).__name__}")
                time.sleep(args.interval)
                continue

            url = payload.get("url") or ""
            vids = payload.get("videos") or []
            if url != last_url:
                last_url = url
                print(f"[auto] 当前页 {url[:100]}")
            durs = [v.get("duration") or 0 for v in vids]
            print(f"[auto] video={len(vids)} 最长={max(durs) if durs else 0}s  "
                  f"class数={len(payload.get('classFreq') or [])}")

            if is_player_page(payload):
                print("\n[auto] 检测到课程播放页，开始抓取 ——\n")
                rep = _dump(cfg, args, payload)
                if args.watch:
                    time.sleep(args.interval)
                    continue
                return 0
            time.sleep(args.interval)

        print(f"[auto] 超时：{args.timeout}s 内没检测到 <video>。", file=sys.stderr)
        print("       确认已经点到视频播放页、视频真的开始播了，再重跑一次。", file=sys.stderr)
        return 4
    finally:
        try:
            sess.close()          # attach 模式下只断开，浏览器不关
        except Exception:
            pass


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="选择器探测：登录后扫页面，输出 selectors 建议")
    p.add_argument("--profile", default="zhihuishu", help="账号/profile 名，决定用哪个浏览器数据目录")
    p.add_argument("--url", default="https://passport.zhihuishu.com/login", help="打开哪个页面（非 --cdp 模式）")
    p.add_argument("--config", default="config.example.yaml", help="读取 proxy / paths 用")
    p.add_argument("--cdp", default="", help="附着到已开着的 Chrome，例如 http://127.0.0.1:9222")
    p.add_argument("--auto", action="store_true", help="不等回车，自动轮询直到发现 <video>")
    p.add_argument("--timeout", type=int, default=600, help="auto 模式最长等待秒数")
    p.add_argument("--json", default="", help="另存一份报告 JSON")
    p.add_argument("--watch", action="store_true", help="循环扫描")
    p.add_argument("--interval", type=int, default=5, help="轮询间隔秒数")
    args = p.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
