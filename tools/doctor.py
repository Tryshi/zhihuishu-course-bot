#!/usr/bin/env python
"""体检：只读检查「现在这个页面能不能正常刷」。

回答四个问题：
  1. 浏览器连得上吗（CDP 9222）
  2. 登录了吗（是不是停在登录页）
  3. 目录认到了吗（多少小节、几节已完成）
  4. 播放器认到了吗（duration、是否暂停）

全绿就说明可以直接跑；有红叉按提示修。

    python tools\\doctor.py
    python tools\\doctor.py --cdp http://127.0.0.1:9222 --rows 8
"""
from __future__ import annotations

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

LOGIN_HINT = ("login", "passport", "cas.")


def main() -> int:
    ap = argparse.ArgumentParser(description="只读体检")
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--config", default=os.path.join("configs", "zhihuishu.yaml"))
    ap.add_argument("--rows", type=int, default=5)
    args = ap.parse_args()

    from coursebot.config import Config
    from coursebot.navigator.web import LIST_ROWS_JS, VIDEO_JS

    try:
        from coursebot.browser import attach
    except Exception as exc:
        print(f"[✗] 依赖缺失：{exc}")
        return 2

    failures = []

    def ok(msg: str) -> None:
        print(f"  [✓] {msg}")

    def bad(msg: str, hint: str = "") -> None:
        print(f"  [✗] {msg}")
        if hint:
            print(f"      → {hint}")
        failures.append(msg)

    print("\n══ coursebot 体检 ══\n")

    # 1) 浏览器
    try:
        sess = attach(args.cdp)
        ok(f"浏览器连接正常（{args.cdp}）")
    except Exception as exc:
        bad(f"连不上浏览器：{exc}", r"先运行 .\tools\open_chrome.ps1")
        print(f"\n结果：{len(failures)} 项不通过\n")
        return 4

    try:
        page = sess.page
        cfg = Config.load(args.config) if os.path.exists(args.config) else None

        # 2) 登录态
        url = page.url or ""
        if any(h in url.lower() for h in LOGIN_HINT):
            bad(f"停在登录页：{url[:70]}", r"在浏览器里扫码登录后再体检")
        else:
            ok(f"已登录（{url[:70]}）")

        # 3) 目录
        row_sel = (cfg.get("selectors.task_row") if cfg else None) or ".clearfix.video"
        title_sel = (cfg.get("selectors.task_title") if cfg else None) or ""
        done_cls = ((cfg.get("selectors.task_done_class") if cfg else None) or "").lstrip(".") or None
        rows = []
        try:
            rows = page.evaluate(LIST_ROWS_JS, [row_sel, title_sel or None, done_cls, None]) or []
        except Exception as exc:
            bad(f"读取目录失败：{type(exc).__name__}")

        if rows:
            done = sum(1 for r in rows if r.get("done"))
            ok(f"目录 {len(rows)} 节，已完成 {done} 节，待学 {len(rows) - done} 节")
            print(f"      选择器 task_row = {row_sel}")
            for r in rows[: max(1, args.rows)]:
                mark = "✅" if r.get("done") else "  "
                print(f"      {mark} {str(r.get('title') or '')[:46]}")
        else:
            bad(f"没找到目录行（选择器 {row_sel}）",
                r"用 tools\probe.py 重新校准，或确认已点进课程")

        # 4) 播放器
        vid = None
        try:
            vid = page.evaluate(VIDEO_JS)
        except Exception:
            pass
        if vid and vid.get("d"):
            state = "暂停中" if vid.get("paused") else "播放中"
            ok(f"播放器就绪：{vid['d']:.1f}s，当前 {vid['t']:.1f}s，{state}")
        else:
            bad("没找到 <video> 播放器", "点开任意一节视频，让它加载出来再体检")

        # 5) 风控浮层
        try:
            st = page.evaluate("""() => ({
              yidun: document.querySelectorAll('.yidun_popup, .yidun_modal, .face-verify').length,
              dialogs: [...document.querySelectorAll('.el-dialog__wrapper')]
                        .filter((w) => w.offsetWidth || w.offsetHeight).length
            })""") or {}
            if st.get("yidun"):
                bad(f"检测到验证码/人脸浮层 {st['yidun']} 个", "先人工处理验证码，不要硬跑")
            else:
                note = f"（另有 {st['dialogs']} 个普通弹窗，会被自动关闭）" if st.get("dialogs") else ""
                ok(f"无验证码浮层{note}")
        except Exception:
            pass

    finally:
        try:
            sess.close()
        except Exception:
            pass

    if failures:
        print(f"\n结果：{len(failures)} 项不通过 —— 按上面 → 的提示处理\n")
        return 4
    print("\n结果：全部通过，可以开始刷课\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
