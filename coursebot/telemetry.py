"""可观测层：所有动作、判定、异常都落 JSONL，必要时截屏 + 存 DOM 快照。

出事之后没有 trace 就跑不了对抗，这一层不是可选项。
"""
from __future__ import annotations

import json
import os
import time
import traceback
from typing import Any, Optional


class Telemetry:
    def __init__(self, root: str, account_id: str, verbose: bool = True):
        self.root = os.path.join(root, account_id or "default")
        self.shot_dir = os.path.join(self.root, "shots")
        self.snap_dir = os.path.join(self.root, "snapshots")
        for d in (self.root, self.shot_dir, self.snap_dir):
            os.makedirs(d, exist_ok=True)
        self.events_path = os.path.join(self.root, "events.jsonl")
        self.verbose = verbose
        self._seq = 0
        self.event("boot", account=account_id, pid=os.getpid())

    # ---------- 记录 ----------
    RESERVED = ("t", "seq", "kind")

    def event(self, kind: str, **fields: Any) -> None:
        self._seq += 1
        rec: dict = {"t": round(time.time(), 3), "seq": self._seq, "kind": kind}
        for k, v in fields.items():
            if v is None:
                continue
            # 保留字段不能被业务字段覆盖（否则时间戳会被播放位置顶掉）
            rec["f_" + k if k in self.RESERVED else k] = v
        line = json.dumps(rec, ensure_ascii=False)
        with open(self.events_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        if self.verbose:
            brief = {k: v for k, v in fields.items() if k in ("task", "kind2", "ok", "reason", "detail", "source")}
            suffix = " ".join(f"{k}={v}" for k, v in brief.items())
            print(f"[{kind}] {suffix}".rstrip(), flush=True)

    def error(self, kind: str, exc: BaseException, **fields: Any) -> None:
        self.event(
            kind,
            error=type(exc).__name__,
            detail=str(exc)[:400],
            trace=traceback.format_exc()[-1500:],
            **fields,
        )

    # ---------- 证据 ----------
    def shot(self, page, name: str) -> Optional[str]:
        self._seq += 1
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)[:60]
        path = os.path.join(self.shot_dir, f"{self._seq:04d}_{safe}.png")
        try:
            page.screenshot(path=path, full_page=False, timeout=8000)
            return path
        except Exception as exc:  # 截屏失败不影响主流程
            self.event("shot_failed", reason=str(exc)[:200], name=name)
            return None

    def snapshot(self, page, name: str, limit: int = 400_000) -> Optional[str]:
        self._seq += 1
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)[:60]
        path = os.path.join(self.snap_dir, f"{self._seq:04d}_{safe}.html")
        try:
            html = page.evaluate("() => document.documentElement.outerHTML")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(str(html)[:limit])
            return path
        except Exception as exc:
            self.event("snapshot_failed", reason=str(exc)[:200], name=name)
            return None

    def dir(self) -> str:
        return self.root
