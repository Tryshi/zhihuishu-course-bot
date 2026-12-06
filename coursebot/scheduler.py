"""节律闸门：每日配额、活跃时段、单次会话时长、强制空闲。

状态落盘到 data/state.json，重启后继续累计，避免“一天内反复重启刷爆配额”。
"""
from __future__ import annotations

import json
import os
import random
import time
from datetime import date, datetime
from typing import Any, Dict, Optional


class Gate:
    def __init__(self, cfg, telemetry, state_path: str = "data/state.json"):
        self.cfg = cfg
        self.tele = telemetry
        self.state_path = state_path
        os.makedirs(os.path.dirname(state_path) or ".", exist_ok=True)
        self.daily_limit = cfg.geti("schedule.daily_task_limit", 10)
        self.session_max = cfg.getf("schedule.session_max_minutes", 35.0) * 60.0
        self.idle_range = cfg.getrange("schedule.session_idle_minutes", (5, 15))
        self.active_hours = cfg.getrange("schedule.active_hours", (0, 24))
        self.start_jitter = cfg.getrange("schedule.jitter_seconds", (0, 420))
        self.rng = random.Random()
        self.state = self._load()
        self.session_started = time.time()

    # ─────────── 持久状态 ───────────
    def _load(self) -> Dict[str, Any]:
        today = date.today().isoformat()
        fresh = {"date": today, "done": 0, "sessions": 0, "last_task_at": None}
        try:
            with open(self.state_path, "r", encoding="utf-8") as fh:
                st = json.load(fh)
        except Exception:
            return fresh
        if st.get("date") != today:
            self.tele.event("state_rollover", prev=st.get("date"), done=st.get("done"))
            return fresh
        return {**fresh, **st}

    def _save(self) -> None:
        try:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.state, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.state_path)
        except Exception as exc:
            self.tele.event("state_save_failed", detail=str(exc)[:160])

    # ─────────── 判断 ───────────
    def in_active_hours(self, now: Optional[datetime] = None) -> bool:
        now = now or datetime.now()
        lo, hi = self.active_hours
        h = now.hour + now.minute / 60.0
        if hi <= lo:                      # 跨零点，例如 [22, 3]
            return h >= lo or h < hi
        return lo <= h < hi

    def quota_left(self) -> int:
        return max(0, self.daily_limit - int(self.state.get("done", 0)))

    def quota_exhausted(self) -> bool:
        return self.quota_left() <= 0

    def session_expired(self, now: Optional[float] = None) -> bool:
        return ((now or time.time()) - self.session_started) >= self.session_max

    def can_work(self) -> bool:
        return self.in_active_hours() and not self.quota_exhausted() and not self.session_expired()

    # ─────────── 记账 ───────────
    def consume(self, task_id: str = "") -> None:
        self.state["done"] = int(self.state.get("done", 0)) + 1
        self.state["last_task_at"] = datetime.now().isoformat(timespec="seconds")
        self._save()
        self.tele.event("quota", done=self.state["done"], limit=self.daily_limit, task=task_id)

    def new_session(self) -> None:
        self.state["sessions"] = int(self.state.get("sessions", 0)) + 1
        self._save()
        self.session_started = time.time()
        self.tele.event("session_start", n=self.state["sessions"])

    # ─────────── 等待 ───────────
    def idle_seconds(self) -> float:
        lo, hi = self.idle_range
        return self.rng.uniform(lo, hi) * 60.0

    def start_jitter_wait(self, humanizer, page) -> None:
        lo, hi = self.start_jitter
        if hi <= 0:
            return
        wait = self.rng.uniform(lo, hi)
        self.tele.event("start_jitter", seconds=round(wait, 1))
        # 分段等待，期间偶尔做点无效动作
        left = wait
        while left > 0:
            chunk = min(left, self.rng.uniform(20, 90))
            humanizer.sleep(page, chunk)
            left -= chunk
            if self.rng.random() < 0.4:
                humanizer.fidget(page)

    def force_idle(self, humanizer, page) -> None:
        wait = self.idle_seconds()
        self.tele.event("force_idle", minutes=round(wait / 60.0, 1))
        humanizer.sleep(page, wait)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "done_today": self.state.get("done"),
            "limit": self.daily_limit,
            "sessions": self.state.get("sessions"),
            "in_active_hours": self.in_active_hours(),
            "session_elapsed_min": round((time.time() - self.session_started) / 60.0, 1),
        }
