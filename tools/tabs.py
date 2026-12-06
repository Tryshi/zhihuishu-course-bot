#!/usr/bin/env python
"""列出当前 Chrome 的所有标签页，并标出脚本当前附着的那个。

    python tools\\tabs.py
    python tools\\tabs.py --switch 1     # 让脚本改用第 1 个标签（从 0 开始）
"""
from __future__ import annotations

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    args = ap.parse_args()

    from coursebot.browser import attach

    sess = attach(args.cdp)
    try:
        pages = []
        for ctx in sess.browser.contexts:
            pages.extend(ctx.pages)
        print(f"\n共 {len(pages)} 个标签页：\n")
        for i, p in enumerate(pages):
            try:
                url = p.url
                title = p.title()
            except Exception:
                url, title = "<读取失败>", ""
            mark = " ★当前" if p is sess.page else ""
            print(f"  [{i}] {url[:95]}")
            print(f"       {title}{mark}")
        return 0
    finally:
        sess.close()


if __name__ == "__main__":
    raise SystemExit(main())
