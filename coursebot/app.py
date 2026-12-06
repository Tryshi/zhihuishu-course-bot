"""主流程：配置 → 会话 → 闸门 → 任务循环 → 收尾。

一次会话 = 一次真人“打开电脑学一会儿”的行为单元：
  起始抖动 → 预热鼠标 → 逐任务执行（每次心跳过 guard）→ 会话超时强制空闲。
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
from typing import List, Optional

from .config import Config, ConfigError
from .guard import Guard
from .humanizer import Humanizer
from .scheduler import Gate
from .solver.decide import Solver
from .telemetry import Telemetry


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="coursebot",
        description="课程任务自动化流水线（模拟模式零依赖可跑）",
    )
    p.add_argument("--config", default="config.example.yaml", help="配置文件路径")
    p.add_argument("--simulate", action="store_true", help="模拟模式：不启动浏览器")
    p.add_argument("--headed", action="store_true", default=True, help="显示浏览器窗口（默认开）")
    p.add_argument("--headless", action="store_true", help="无头模式（隐蔽性差，仅调试用）")
    p.add_argument("--cdp", default="", help="附着到已开着的 Chrome，例如 http://127.0.0.1:9222")
    p.add_argument("--force", action="store_true", help="忽略时段与每日配额限制（调试用）")
    p.add_argument("--task-index", type=int, default=-1, help="只跑目录里的第 N 节（调试用，从 0 开始）")
    p.add_argument("--speed", type=float, default=None, help="模拟模式时间缩放（0.02 约 50 倍速）")
    p.add_argument("--max-tasks", type=int, default=None, help="本次最多执行多少任务")
    p.add_argument("--once", action="store_true", help="只跑一个任务就退出")
    p.add_argument("--no-jitter", action="store_true", help="跳过起始随机等待（调试用）")
    p.add_argument("--quiet", action="store_true", help="少打印")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        cfg = Config.load(args.config)
    except ConfigError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    account = cfg.get("account_id", "ACCOUNT_ID")
    root = cfg.get("paths.data_root", "data")
    tele = Telemetry(root, str(account), verbose=not args.quiet)
    tele.event(
        "config_loaded",
        path=cfg.path,
        parser=getattr(cfg, "parser_engine", "?"),
        mode="simulate" if args.simulate else "web",
    )

    pending = cfg.pending_placeholders()
    if pending:
        tele.event("placeholders_pending", keys=pending)

    rng = random.Random()
    human = Humanizer(cfg, rng)
    solver = Solver(cfg, tele, rng)
    gate = Gate(cfg, tele, os.path.join(root, "state.json"))
    if getattr(args, "force", False):
        gate.active_hours = (0.0, 24.0)
        gate.daily_limit = 10 ** 6
        gate.session_max = 10 ** 6
        tele.event("gate_forced", detail="忽略时段/配额限制")
    guard = Guard(cfg, tele)

    adapter = _make_adapter(args, cfg, human, solver, tele)
    if adapter is None:
        return 3

    page = getattr(adapter, "page", None)
    session = getattr(adapter, "session", None)

    try:
        if not args.simulate and page is not None:
            from .browser import warmup

            warmup(page, human)
        guard.attach(page) if page is not None else None

        if not adapter.prepare():
            tele.event("prepare_failed")
            return 4

        # 适配器内部长任务（看视频）也要过 guard
        if page is not None:
            adapter.heartbeat = lambda: guard.check(page, adapter).ok

        if not args.no_jitter:
            gate.start_jitter_wait(human, page) if page is not None else None

        gate.new_session()
        code = _run_loop(args, cfg, gate, guard, adapter, page, human, tele, solver)
        return code
    finally:
        _teardown(adapter, session, tele, solver, gate)


# ────────────────────────── 主循环 ──────────────────────────

def _run_loop(args, cfg, gate, guard, adapter, page, human, tele, solver) -> int:
    tasks = adapter.list_tasks()
    if not tasks:
        tele.event("no_pending_tasks")
        return 0

    limit = args.max_tasks if args.max_tasks is not None else len(tasks)
    if args.once:
        limit = 1
    if getattr(args, "task_index", -1) >= 0:
        if args.task_index >= len(tasks):
            tele.event("task_index_out_of_range", idx=args.task_index, total=len(tasks))
            return 7
        tasks = [tasks[args.task_index]]
        limit = 1
        tele.event("task_index_filter", idx=args.task_index, title=tasks[0].title)
    done = 0

    for task in tasks[:limit]:
        if not gate.can_work():
            tele.event("gate_stop", **gate.snapshot())
            break

        if page is not None:
            verdict = guard.check(page, adapter)
            if not verdict.ok:
                _quarantine(tele, guard, adapter)
                return 5

        ok = False
        try:
            ok = adapter.run_task(task)
        except Exception as exc:
            tele.error("task_exception", exc, task=task.tid)

        if ok:
            done += 1
            gate.consume(task.tid)
            if page is not None:
                human.pause(page, 1.5, 6.0)     # 任务间自然间隔
        else:
            if guard.record_result(False, task.tid):
                tele.event("streak_stop", streak=guard.consecutive_failures)
                _quarantine(tele, guard, adapter)
                return 6
            if page is not None:
                human.pause(page, 3.0, 9.0)
                tele.shot(page, f"fail_{task.tid}")
                tele.snapshot(page, f"fail_{task.tid}")

        if gate.session_expired():
            tele.event("session_timeout", **gate.snapshot())
            if page is not None:
                gate.force_idle(human, page)
                gate.new_session()
            break

    tele.event("run_summary", done=done, **gate.snapshot(), **solver.stats())
    return 0


def _quarantine(tele, guard, adapter) -> None:
    tele.event(
        "quarantine",
        reason=guard.quarantine_reason(),
        console_hits=len(guard.console_hits),
    )
    tele.event("quarantine_advice", detail="该 profile 已污染，停止使用；不要复用同一 user_data_dir")
    try:
        adapter.teardown()
    except Exception:
        pass


# ────────────────────────── 组装 / 收尾 ──────────────────────────

def _make_adapter(args, cfg, human, solver, tele):
    if args.simulate:
        from .navigator.mock import MockAdapter

        speed = args.speed if args.speed is not None else cfg.getf("simulate.speed", 0.02)
        return MockAdapter(cfg, human, solver, tele, speed=speed, seed=cfg.geti("simulate.seed", 7))

    try:
        from .browser import BrowserDepsMissing, attach, launch
        from .navigator.web import WebAdapter
    except ImportError as exc:
        print(f"模块导入失败: {exc}", file=sys.stderr)
        return None

    headed = not args.headless
    try:
        if getattr(args, "cdp", ""):
            sess = attach(args.cdp)
        else:
            sess = launch(cfg, str(cfg.get("account_id", "default")), headed=headed,
                          root=cfg.get("paths.profile_root", "profiles"))
    except BrowserDepsMissing as exc:
        print(f"\n{exc}\n", file=sys.stderr)
        return None
    except Exception as exc:
        print(f"浏览器启动失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return None
    tele.event("browser_ready", engine=sess.engine, profile=sess.profile_dir)
    adapter = WebAdapter(sess.page, cfg, human, solver, tele)
    adapter.session = sess  # type: ignore[attr-defined]
    return adapter


def _teardown(adapter, session, tele, solver, gate) -> None:
    try:
        if adapter is not None:
            adapter.teardown()
    except Exception as exc:
        tele.error("adapter_teardown_failed", exc)
    try:
        if session is not None:
            session.close()
    except Exception:
        pass
    try:
        tele.event("stats", **solver.stats(), **gate.snapshot())
    except Exception:
        pass


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
