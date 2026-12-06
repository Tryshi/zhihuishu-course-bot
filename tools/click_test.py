#!/usr/bin/env python
"""点击目标实验：确定智慧树目录行里哪个元素能真正切换视频。

按顺序尝试若干候选选择器，每点一次就对比播放器的 duration/src 有没有变化。
只做点击和读数，不播放。

    python tools\\click_test.py --index 1        # 测第 2 行（1.2 石油文化的内涵）
    python tools\\click_test.py --index 1 --dry  # 只列候选，不点
"""
from __future__ import annotations

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

VSTATE_JS = """() => {
  const v = document.querySelector('video');
  if (!v) return null;
  return {
    t: Math.round((v.currentTime || 0) * 10) / 10,
    d: isFinite(v.duration) ? Math.round(v.duration * 10) / 10 : null,
    src: (v.currentSrc || v.src || '').slice(-80),
    paused: !!v.paused
  };
}"""

ROW_JS = """(i) => {
  const rows = document.querySelectorAll('.clearfix.video');
  const r = rows[i];
  if (!r) return null;
  const kids = [...r.querySelectorAll('*')].slice(0, 14).map((e) => ({
    tag: e.tagName.toLowerCase(),
    cls: (typeof e.className === 'string' ? e.className : ''),
    txt: (e.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 30)
  }));
  return {outer: (r.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 60), kids: kids};
}"""

CANDIDATES = [
    ("行本身 .clearfix.video", None),
    ("序号 .cataloguediv-l", ".cataloguediv-l"),
    ("标题 .cataloguediv-c", ".cataloguediv-c"),
    ("编号 .pl5", ".pl5"),
    ("内层 .video", ".video"),
    ("时长 .time", ".time"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--index", type=int, default=1)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--dismiss", action="store_true", help="先关掉挡住页面的模态框再测")
    args = ap.parse_args()

    from coursebot.browser import attach

    sess = attach(args.cdp)
    try:
        page = sess.page
        if args.dismiss:
            # 1) ESC（Element UI 默认 close-on-press-escape）
            try:
                page.keyboard.press("Escape")
                page.wait_for_timeout(800)
                print("[dismiss] 按了 ESC")
            except Exception as exc:
                print(f"[dismiss] ESC 失败 {exc}")
            # 2) 点遮罩左上角空白
            for sel in (".el-dialog__headerbtn", ".el-dialog__wrapper .el-button--primary",
                        ".el-dialog__footer .el-button"):
                try:
                    loc = page.locator(sel).first
                    if loc.count() > 0 and loc.is_visible(timeout=800):
                        loc.click(timeout=2000, force=True)
                        print(f"[dismiss] 点了 {sel}")
                        page.wait_for_timeout(1200)
                        break
                except Exception:
                    pass
            hidden = page.evaluate(
                "() => document.body.className.indexOf('el-popup-parent--hidden') >= 0")
            wrappers = page.evaluate(
                "() => [...document.querySelectorAll('.el-dialog__wrapper')]"
                ".filter((w) => w.offsetWidth || w.offsetHeight).length")
            print(f"[dismiss] body 仍被锁 = {hidden}   可见 wrapper = {wrappers}")
        info = page.evaluate(ROW_JS, args.index)
        if not info:
            print(f"第 {args.index} 行不存在")
            return 2
        print(f"\n第 {args.index} 行: {info['outer']}")
        print("子元素:")
        for k in info["kids"]:
            print(f"   {k['tag']:<8} .{k['cls']:<28} 「{k['txt']}」")

        base = page.evaluate(VSTATE_JS)
        print(f"\n点击前播放器: t={base['t']} d={base['d']} src=…{base['src']}")
        if args.dry:
            print("\n[dry] 不执行点击")
            return 0

        rows = page.locator(".clearfix.video")
        for label, sel in CANDIDATES:
            row = rows.nth(args.index)
            target = row.locator(sel) if sel else row
            try:
                if target.count() == 0:
                    print(f"  跳过 {label}（元素不存在）")
                    continue
                target.click(timeout=3000, force=True)
            except Exception as exc:
                print(f"  跳过 {label}（{type(exc).__name__}）")
                continue
            page.wait_for_timeout(2500)
            st = page.evaluate(VSTATE_JS)
            changed = (st["d"] != base["d"]) or (st["src"] != base["src"])
            flag = "★ 切到了" if changed else "  没变化"
            print(f"  {flag}  {label:<22} → t={st['t']} d={st['d']} src=…{st['src']}")
            if changed:
                print(f"\n结论：用 {label} 可以切换视频（{sel or '行本身'}）")
                return 0
        print("\n结论：所有候选都没切动，可能需要点击行内的其他节点，或页面需要先滚动到该行。")
        return 3
    finally:
        sess.close()


if __name__ == "__main__":
    raise SystemExit(main())
