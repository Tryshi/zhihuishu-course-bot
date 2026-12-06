#!/usr/bin/env python
"""排查「误判成验证码」：把 suspend_overlay 里每个选择器命中的元素摊开看。

真实案例：智慧树会预加载腾讯/易盾的反自动化 SDK，
DOM 里长期存在 .yidun_popup 之类的节点（display:none / 0x0），
只看「存在」会把正常页面判成被拦截。

    python tools\\overlay_check.py
    python tools\\overlay_check.py --config configs\\zhihuishu.yaml
"""
from __future__ import annotations

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))


JS = """(selectors) => {
  const out = [];
  for (const sel of selectors) {
    let list = [];
    try { list = Array.from(document.querySelectorAll(sel)); } catch (e) { continue; }
    list.slice(0, 6).forEach((el) => {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      let chain = [];
      let n = el;
      for (let i = 0; i < 4 && n && n.nodeType === 1; i++, n = n.parentElement) {
        const s = getComputedStyle(n);
        chain.push(`${n.tagName.toLowerCase()}.${(typeof n.className === 'string' ? n.className.split(' ')[0] : '')}`
          + `[disp=${s.display},vis=${s.visibility},op=${s.opacity}]`);
      }
      out.push({
        sel: sel,
        w: Math.round(r.width),
        h: Math.round(r.height),
        top: Math.round(r.top),
        display: cs.display,
        visibility: cs.visibility,
        opacity: cs.opacity,
        pointer: cs.pointerEvents,
        visibleByBox: r.width > 0 && r.height > 0,
        chain: chain
      });
    });
  }
  return out;
}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--config", default=os.path.join("configs", "zhihuishu.yaml"))
    args = ap.parse_args()

    from coursebot.browser import attach
    from coursebot.config import Config

    cfg = Config.load(args.config)
    raw = str(cfg.get("selectors.suspend_overlay") or "")
    selectors = [s.strip() for s in raw.split(",") if s.strip()]
    print(f"\nsuspend_overlay = {selectors}\n")

    sess = attach(args.cdp)
    try:
        els = sess.page.evaluate(JS, selectors) or []
        if not els:
            print("所有选择器都没有命中任何元素 → 不会误判\n")
            return 0

        real = 0
        for e in els:
            verdict = "真拦截" if (e["visibleByBox"] and e["visibility"] != "hidden"
                                   and float(e["opacity"] or 1) > 0.1) else "隐藏/0尺寸（误报源）"
            if verdict == "真拦截":
                real += 1
            print(f"[{verdict}] {e['sel']}  {e['w']}x{e['h']}  top={e['top']}  "
                  f"display={e['display']} vis={e['visibility']} opacity={e['opacity']}")
            for c in e["chain"]:
                print(f"      ↑ {c}")
            print()

        print(f"命中 {len(els)} 个，其中会被判为「真拦截」的 {real} 个\n")
        print("修复建议：")
        print("  · 如果全是「隐藏/0尺寸」→ is_suspended 必须同时要求可见，不能只看存在")
        print("  · 如果确实有真拦截 → 先人工处理验证码，再跑")
        return 0
    finally:
        sess.close()


if __name__ == "__main__":
    raise SystemExit(main())
