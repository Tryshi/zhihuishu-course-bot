"""风控自检与熔断。

原则：一旦发现平台侧已经识别到你（验证码、进度清零、session 被踢、
webdriver 标记、CDP 泄漏迹象），立刻停机并把该 profile 标污染。
继续硬跑等于主动给对方喂对抗样本。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

FINGERPRINT_JS = """/*CB:FINGERPRINT*/ () => {
  const out = {};
  out.webdriver = navigator.webdriver;
  out.hasFocus = document.hasFocus();
  out.plugins = navigator.plugins ? navigator.plugins.length : -1;
  out.languages = navigator.languages ? navigator.languages.join(',') : '';
  out.ua = navigator.userAgent;
  out.dpr = window.devicePixelRatio || 1;
  out.screen = [screen.width, screen.height];
  out.cores = navigator.hardwareConcurrency || 0;
  out.mem = navigator.deviceMemory || null;
  out.chromeProp = typeof window.chrome;
  out.chromeRuntime = !!(window.chrome && window.chrome.runtime);
  out.outerInner = [window.outerWidth, window.outerHeight, window.innerWidth, window.innerHeight];
  out.tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  out.webgl = (() => {
    try {
      const c = document.createElement('canvas');
      const gl = c.getContext('webgl') || c.getContext('experimental-webgl');
      if (!gl) return null;
      const ext = gl.getExtension('WEBGL_debug_renderer_info');
      return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
    } catch (e) { return null; }
  })();
  out.leaks = Object.keys(window).filter(k => /^__(playwright|puppeteer|selenium|driver)/.test(k));
  return out;
}"""

CDP_LEAK_JS = """/*CB:CDPLEAK*/ () => {
  const res = { stack: '', hits: [] };
  try {
    const e = new Error('probe');
    res.stack = String(e.stack || '');
  } catch (x) {}
  const pats = ['pptr:', 'puppeteer', '__playwright', '__pw_', 'Runtime.evaluate',
                'cdp-probe', 'evaluation_script'];
  for (const p of pats) {
    if (res.stack.indexOf(p) !== -1) res.hits.push('stack:' + p);
  }
  try {
    const src = Function.prototype.toString.call(
      document.hasFocus === undefined ? Object.prototype.toString : Object.prototype.toString);
    if (/native code/.test(src) === false) res.hits.push('fn-tostring');
  } catch (x) {}
  return res;
}"""


@dataclass
class Verdict:
    ok: bool
    reasons: List[str] = field(default_factory=list)
    soft: List[str] = field(default_factory=list)   # 只记录不熔断
    info: Dict[str, Any] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.ok


class Guard:
    def __init__(self, cfg, telemetry, console_patterns: Optional[List[str]] = None):
        self.cfg = cfg
        self.tele = telemetry
        self.max_fail = cfg.geti("guard.max_consecutive_failures", 3)
        self.consecutive_failures = 0
        self.suspended_hits = 0
        pats = console_patterns if console_patterns is not None else cfg.getlist(
            "guard.console_patterns",
            ["risk", "abnormal", "captcha", "verify", "风控", "验证", "code:-1"],
        )
        self.console_re = re.compile("|".join(re.escape(p) for p in pats), re.IGNORECASE)
        self.console_hits: List[str] = []
        self._hooked = False

    # ─────────── 挂钩 ───────────
    def attach(self, page) -> None:
        if self._hooked:
            return
        try:
            page.on("console", self._on_console)
        except Exception:
            pass
        try:
            page.on("pageerror", self._on_pageerror)
        except Exception:
            pass
        self._hooked = True

    def _on_console(self, msg) -> None:
        try:
            text = msg.text if hasattr(msg, "text") else str(msg)
        except Exception:
            return
        if self.console_re.search(text):
            self.console_hits.append(text[:200])
            self.tele.event("console_risk", detail=text[:200])

    def _on_pageerror(self, err) -> None:
        self.tele.event("page_error", detail=str(err)[:300])

    # ─────────── 检查 ───────────
    def check(self, page, adapter: Any = None) -> Verdict:
        reasons: List[str] = []
        soft: List[str] = []
        info: Dict[str, Any] = {}

        # 1) 平台自家遮罩（验证码/下课提示/异常弹窗）
        if adapter is not None:
            try:
                if adapter.is_suspended():
                    self.suspended_hits += 1
                    reasons.append("platform_overlay")
            except Exception as exc:
                soft.append(f"overlay_probe_error:{type(exc).__name__}")
            try:
                state = adapter.progress_state()
                info["progress"] = state
                if state == "reset":
                    reasons.append("progress_reset")
            except Exception:
                pass

        # 2) 控制台风控埋点
        if self.console_hits:
            reasons.append(f"console_risk:{len(self.console_hits)}")

        # 3) 浏览器指纹
        fp: Dict[str, Any] = {}
        if self.cfg.getb("guard.check_webdriver", True):
            try:
                fp = page.evaluate(FINGERPRINT_JS) or {}
                info["fp"] = {k: fp.get(k) for k in ("webdriver", "plugins", "cores", "dpr", "webgl")}
                if fp.get("webdriver") is True:
                    reasons.append("navigator.webdriver=true")
                if fp.get("leaks"):
                    reasons.append("global_leak:" + ",".join(map(str, fp["leaks"])))
                if fp.get("chromeRuntime") is False:
                    soft.append("chrome.runtime_missing")
                if fp.get("plugins") == 0:
                    soft.append("plugins_empty")
            except Exception as exc:
                soft.append(f"fp_error:{type(exc).__name__}")

        # 4) 焦点
        if self.cfg.getb("guard.check_focus", True):
            if fp.get("hasFocus") is False:
                soft.append("page_unfocused")

        # 5) CDP 痕迹
        if self.cfg.getb("guard.check_cdp_leak", True):
            try:
                cdp = page.evaluate(CDP_LEAK_JS) or {}
                if cdp.get("hits"):
                    reasons.append("cdp_leak:" + ",".join(map(str, cdp["hits"])))
            except Exception as exc:
                soft.append(f"cdp_probe_error:{type(exc).__name__}")

        ok = not reasons
        verdict = Verdict(ok=ok, reasons=reasons, soft=soft, info=info)
        if not ok:
            self.tele.event("guard_block", reasons=reasons)
        elif soft:
            self.tele.event("guard_warn", soft=soft)
        return verdict

    # ─────────── 失败计数 ───────────
    def record_result(self, ok: bool, task_id: str = "") -> bool:
        """返回 True 表示应当停机（连续失败超阈值）。"""
        if ok:
            self.consecutive_failures = 0
            return False
        self.consecutive_failures += 1
        self.tele.event(
            "task_failed",
            task=task_id,
            streak=self.consecutive_failures,
            limit=self.max_fail,
        )
        return self.consecutive_failures >= self.max_fail

    def quarantine_reason(self) -> str:
        if self.suspended_hits:
            return f"platform_overlay x{self.suspended_hits}"
        return "unknown"
