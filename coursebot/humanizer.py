"""拟人化引擎：鼠标轨迹、键盘节奏、阅读停顿、滚动分段、作息节律。

约定：本模块只依赖 page 上的最小接口
    page.mouse.move(x, y) / page.mouse.click(x, y)
    page.keyboard.type(text) / page.keyboard.press(key)
    page.wait_for_timeout(ms)
    page.locator(selector).bounding_box()
    page.evaluate(js, arg)
playwright / patchright 的 Page 全部满足；MockPage 也实现了同一子集。
"""
from __future__ import annotations

import math
import random
import time
from typing import Optional, Tuple

# QWERTY 邻键，用于模拟打错字
_NEIGHBOR = {
    "a": "sqzw", "b": "vgnh", "c": "xvdf", "d": "sfec", "e": "wrd", "f": "dgvr",
    "g": "fhtb", "h": "gjyn", "i": "uok", "j": "hkum", "k": "jlim", "l": "kop",
    "m": "nj", "n": "bmh", "o": "ipl", "p": "ol", "q": "wa", "r": "etf",
    "s": "adwx", "t": "ryg", "u": "yij", "v": "cbf", "w": "qes", "x": "zcs",
    "y": "tuh", "z": "asx",
    "1": "2q", "2": "13w", "3": "24e", "4": "35r", "5": "46t",
    "6": "57y", "7": "68u", "8": "79i", "9": "80o", "0": "9p",
}


class Humanizer:
    def __init__(self, cfg, rng: Optional[random.Random] = None):
        self.cfg = cfg
        self.rng = rng or random.Random()
        self.mouse_pts = cfg.getrange("human.mouse_points", (18, 40))
        self.click_off = cfg.getrange("human.click_offset_px", (3, 8))
        self.type_mean = cfg.getf("human.typing_mean_ms", 120.0)
        self.type_sigma = cfg.getf("human.typing_sigma", 0.35)
        self.read_range = cfg.getrange("human.read_pause_s", (1.5, 12.0))
        self.error_rate = cfg.getf("human.error_rate", 0.05)
        self.speed = cfg.getrange("human.video_speed", (1.0, 1.3))
        # 弹题作答的“思考”时长：弹题会打断播放，不能像章节测验那样慢
        self.quiz_think = cfg.getrange("human.quiz_think_s", (2.0, 4.5))
        self._last: Tuple[float, float] = (200.0, 300.0)

    # ─────────── 基础 ───────────
    def _u(self, a: float, b: float) -> float:
        return self.rng.uniform(a, b)

    def sleep(self, page, seconds: float) -> None:
        if seconds <= 0:
            return
        ms = int(seconds * 1000)
        if hasattr(page, "wait_for_timeout"):
            page.wait_for_timeout(ms)
        else:
            time.sleep(seconds)

    def pause(self, page, lo: float, hi: Optional[float] = None) -> None:
        self.sleep(page, self._u(lo, hi if hi is not None else lo))

    def read_pause(self, page, weight: float = 1.0) -> None:
        """进题目/看内容时的“人类阅读时间”。weight 按文本长度放大。"""
        lo, hi = self.read_range
        self.sleep(page, self._u(lo, hi) * max(0.4, weight))

    def think_pause(self, page, chars: int) -> None:
        """答题思考时长：8s + 字数*0.35s + 高斯噪声，禁止所有题同一耗时。"""
        base = 8.0 + chars * 0.35 + self.rng.gauss(0, 4.0)
        self.sleep(page, min(max(base, 2.5), 90.0))

    def quiz_pause(self, page) -> None:
        """课中弹题的思考停顿 —— 弹题挡着播放，必须短。"""
        lo, hi = self.quiz_think
        self.sleep(page, self._u(lo, hi))

    # ─────────── 鼠标 ───────────
    @staticmethod
    def _bezier(p0, p1, p2, t: float) -> Tuple[float, float]:
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
        return x, y

    def move_to(self, page, x: float, y: float, start: Optional[Tuple[float, float]] = None) -> None:
        x0, y0 = start or self._last
        ctrl = (
            (x0 + x) / 2 + self.rng.uniform(-70, 70),
            (y0 + y) / 2 + self.rng.uniform(-50, 50),
        )
        steps = int(self._u(*self.mouse_pts))
        # 分段变速：起步慢、中段快、落点前减速
        for i in range(1, steps + 1):
            t = i / steps
            eased = t * t * (3 - 2 * t)
            px, py = self._bezier((x0, y0), ctrl, (x, y), eased)
            px += self.rng.gauss(0, 1.1)
            py += self.rng.gauss(0, 1.1)
            page.mouse.move(px, py)
            seg = 0.008 + 0.022 * (1 - eased) ** 0.6
            if self.rng.random() < 0.06:                # 偶发微停顿
                seg += self._u(0.03, 0.11)
            self.sleep(page, seg)
        self._last = (x, y)
        self.pause(page, 0.05, 0.22)                    # 落点后确认

    def click_at(self, page, x: float, y: float) -> None:
        self.move_to(page, x, y)
        page.mouse.click(x, y)
        self.pause(page, 0.12, 0.45)

    def click(self, page, locator) -> bool:
        """按元素包围盒点击，坐标偏离中心 3–8px。返回是否点成功。

        目录很长时目标可能滚出可视区，先 scroll_into_view，
        否则 bounding_box 给出的是视口外的坐标，鼠标会点到空处。
        """
        try:
            locator.scroll_into_view_if_needed(timeout=2500)
        except Exception:
            pass
        try:
            box = locator.bounding_box(timeout=3000)
        except Exception:
            box = None
        if not box or box.get("width", 0) <= 0:
            return False
        cx = box["x"] + box["width"] / 2
        cy = box["y"] + box["height"] / 2
        cx += self.rng.uniform(-1, 1) * min(self.click_off[0], box["width"] / 3)
        cy += self.rng.uniform(-1, 1) * min(self.click_off[1], box["height"] / 3)
        self.click_at(page, cx, cy)
        return True

    def hover(self, page, locator) -> None:
        box = locator.bounding_box()
        if box:
            self.move_to(
                page,
                box["x"] + box["width"] / 2 + self.rng.uniform(-5, 5),
                box["y"] + box["height"] / 2 + self.rng.uniform(-5, 5),
            )

    # ─────────── 键盘 ───────────
    def _char_delay(self) -> float:
        """对数正态：均值 ~120ms，长尾到 400ms。"""
        val = self.rng.lognormvariate(math.log(self.type_mean / 1000.0), self.type_sigma)
        return min(max(val, 0.035), 0.45)

    def _typo(self, ch: str) -> Optional[str]:
        pool = _NEIGHBOR.get(ch.lower())
        if not pool:
            return None
        wrong = self.rng.choice(pool)
        return wrong.upper() if ch.isupper() else wrong

    def type_text(self, page, text: str, allow_typo: bool = True) -> None:
        """逐字符 keydown/keypress/input/keyup 级输入；ASCII 走键盘，CJK 走 IME 组合事件。"""
        for ch in text:
            if ch in ("\n", "\r"):
                page.keyboard.press("Enter")
                self.pause(page, 0.15, 0.5)
                continue
            if ord(ch) > 0x2E7F:                       # CJK / 全角：真实用户走输入法
                self._ime_type(page, ch)
            else:
                if allow_typo and ch.isalpha() and self.rng.random() < self.error_rate:
                    wrong = self._typo(ch)
                    if wrong:
                        page.keyboard.type(wrong)
                        self.pause(page, 0.12, 0.38)
                        page.keyboard.press("Backspace")
                        self.pause(page, 0.09, 0.28)
                page.keyboard.type(ch)
            self.sleep(page, self._char_delay())

    _IME_JS = """
    (txt) => {
      const el = document.activeElement;
      if (!el) return false;
      const fire = (type, data) => el.dispatchEvent(
        new CompositionEvent(type, {bubbles: true, cancelable: true, data: data || ''}));
      try {
        fire('compositionstart', '');
        fire('compositionupdate', txt);
        const proto = Object.getPrototypeOf(el);
        const desc = Object.getOwnPropertyDescriptor(proto, 'value');
        if (desc && desc.set) { desc.set.call(el, (el.value || '') + txt); }
        else { el.value = (el.value || '') + txt; }
        el.dispatchEvent(new InputEvent('input', {
          bubbles: true, cancelable: true, data: txt, inputType: 'insertCompositionText'}));
        fire('compositionend', txt);
        el.dispatchEvent(new Event('change', {bubbles: true}));
      } catch (e) { return false; }
      return true;
    }
    """

    def _ime_type(self, page, text: str) -> None:
        try:
            page.evaluate(self._IME_JS, text)
        except Exception:
            pass

    # ─────────── 滚动 ───────────
    def scroll_page(self, page, total: float = 600.0, segments: Optional[int] = None) -> None:
        segs = segments or self.rng.randint(3, 7)
        done = 0.0
        for i in range(segs):
            step = total / segs * self.rng.uniform(0.7, 1.3)
            page.mouse.wheel(0, step)
            done += step
            self.pause(page, 0.35, 1.9)
            if self.rng.random() < 0.22:               # 回滚一下
                page.mouse.wheel(0, -step * self.rng.uniform(0.15, 0.45))
                self.pause(page, 0.2, 0.8)

    # ─────────── 节律 ───────────
    def video_speed(self) -> float:
        return round(self._u(*self.speed), 2)

    def fidget(self, page) -> None:
        """空闲时的小动作，避免长时间零事件。"""
        try:
            self.move_to(
                page,
                self._last[0] + self.rng.uniform(-120, 120),
                self._last[1] + self.rng.uniform(-70, 70),
            )
        except Exception:
            pass
