#!/usr/bin/env python
"""状态面板：一屏看清「现在在干什么、今天刷了多少、有没有卡住」。

    python tools\\status.py

数据来源：
  data\\state.json                 今日配额
  data\\<账号>\\events.jsonl        最后活动时间（判断是否在跑）
  CDP（可选）                      当前小节、播放进度、目录完成数
"""
from __future__ import annotations

import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

BAR = "═" * 58


def human_age(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f} 秒前"
    if seconds < 3600:
        return f"{seconds/60:.0f} 分钟前"
    return f"{seconds/3600:.1f} 小时前"


def load_state(root: str) -> dict:
    path = os.path.join(root, "data", "state.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def tail_events(root: str, account: str, n: int = 5):
    path = os.path.join(root, "data", account, "events.jsonl")
    if not os.path.exists(path):
        return [], None
    out = []
    try:
        with open(path, "rb") as fh:                      # 从尾部读，避免大文件
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 20000))
            chunk = fh.read().decode("utf-8", "replace")
        for line in chunk.strip().splitlines()[-n:]:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        pass
    return out, (out[-1].get("t") if out else None)


def snapshot_cdp(cdp: str, cfg_path: str):
    try:
        from coursebot.browser import attach
        from coursebot.config import Config
        from coursebot.navigator.web import LIST_ROWS_JS, VIDEO_JS
    except Exception as exc:
        return {"error": f"模块导入失败: {exc}"}

    try:
        sess = attach(cdp)
    except Exception as exc:
        return {"error": f"浏览器未连接: {exc}"}

    try:
        page = sess.page
        info = {"url": page.url or ""}
        try:
            cfg = Config.load(cfg_path)
            row_sel = cfg.get("selectors.task_row") or ".clearfix.video"
            title_sel = cfg.get("selectors.task_title") or None
            done_cls = (cfg.get("selectors.task_done_class") or "").lstrip(".") or None
            rows = page.evaluate(LIST_ROWS_JS, [row_sel, title_sel, done_cls, None]) or []
            info["rows"] = len(rows)
            info["done"] = sum(1 for r in rows if r.get("done"))
            info["pending"] = len(rows) - info["done"]
        except Exception:
            pass
        try:
            v = page.evaluate(VIDEO_JS)
            if v:
                info["video"] = v
        except Exception:
            pass
        return info
    finally:
        try:
            sess.close()
        except Exception:
            pass


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--run-pid", type=int, default=0, help="刷课进程 PID（由 watch.ps1 传入）")
    args = ap.parse_args(argv)

    root = os.path.dirname(_HERE)
    account = "zhihuishu"
    cdp = os.environ.get("CB_CDP", "http://127.0.0.1:9222")
    cfg_path = os.path.join(root, "configs", "zhihuishu.yaml")

    try:
        from coursebot.config import Config as _C
        daily_limit = _C.load(cfg_path).geti("schedule.daily_task_limit", 6)
    except Exception:
        daily_limit = "?"

    st = load_state(root)
    events, last_t = tail_events(root, account)
    age = (time.time() - float(last_t)) if last_t else None

    print(BAR)
    print(f"  coursebot 状态        {time.strftime('%H:%M:%S')}")
    print(BAR)

    # 活动状态：优先信进程，其次看事件新鲜度
    last = human_age(age) if age is not None else "—"
    if args.run_pid > 0:
        print(f"  运行状态    ● 正在运行（刷课 PID {args.run_pid}，最后活动 {last}）")
    elif age is None:
        print("  运行状态    ✗ 没有事件记录（可能从未运行）")
    elif age < 120:
        print(f"  运行状态    ● 正在运行（最后活动 {last}）")
    elif age < 1800:
        print(f"  运行状态    ◐ 进程不在，事件停在 {last}（会话休息中或已退出）")
    else:
        print(f"  运行状态    ✗ 已停止（最后活动 {last}）")

    # 配额
    if st:
        done, limit = st.get("done", 0), st.get("limit") or daily_limit
        print(f"  今日进度    {done} / {limit} 节     会话 {st.get('sessions', '?')} 次"
              f"     (日期 {st.get('date', '?')})")
        if st.get("last_task_at"):
            print(f"  最近完成    {st['last_task_at']}")

    # 页面
    snap = snapshot_cdp(cdp, cfg_path)
    if "error" in snap:
        print(f"  浏览器      ✗ {snap['error']}")
    else:
        print(f"  浏览器      ✓ 已连接")
        if "rows" in snap:
            print(f"  课程目录    {snap['rows']} 节，完成 {snap['done']}，待学 {snap['pending']}")
        v = snap.get("video")
        if v:
            t, d = v.get("t") or 0, v.get("d") or 0
            pct = (t / d * 100) if d else 0
            state = "播放中" if not v.get("paused") else "暂停"
            print(f"  当前小节    {t:6.1f} / {d:.0f} 秒（{pct:.0f}%）  {v.get('rate')}x  {state}")

    # 最近事件
    if events:
        print("  " + "─" * 54)
        print("  最近事件")
        for e in events:
            ts = time.strftime("%H:%M:%S", time.localtime(float(e.get("t", 0))))
            kind = e.get("kind", "?")
            extra = ""
            for k in ("task", "at", "pos", "ok", "reason", "source"):
                if k in e and e[k] is not None:
                    extra += f" {k}={e[k]}"
            print(f"    [{ts}] {kind:<18}{extra}")
    print(BAR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
