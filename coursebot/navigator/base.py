"""平台适配器抽象层。

平台改版时只动 navigator/web.py 里的选择器与流程，其余模块不受影响。
"""
from __future__ import annotations

import abc
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

KIND_VIDEO = "video"
KIND_QUIZ = "quiz"
KIND_DOC = "doc"
KIND_DISCUSSION = "discussion"


@dataclass
class Task:
    tid: str
    kind: str
    title: str
    done: bool = False
    meta: Dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.kind}:{self.title}"


class Adapter(abc.ABC):
    """所有适配器必须实现的最小契约。"""

    kind = "base"

    def __init__(self, cfg, humanizer, solver, telemetry):
        self.cfg = cfg
        self.human = humanizer
        self.solver = solver
        self.tele = telemetry
        self.heartbeat: Optional[Callable[[], bool]] = None
        self._rng_obj = random.Random()

    def _rng(self) -> random.Random:
        return self._rng_obj

    def _beat(self) -> bool:
        """长任务中途的健康检查回调；未接则恒为 True。"""
        if self.heartbeat is None:
            return True
        try:
            return bool(self.heartbeat())
        except Exception:
            return True

    # ---------- 生命周期 ----------
    @abc.abstractmethod
    def prepare(self) -> bool:
        """登录 / 打开课程页。返回 False 表示需要人工介入。"""

    @abc.abstractmethod
    def list_tasks(self) -> List[Task]:
        """列出待做任务（已完成的不返回）。"""

    @abc.abstractmethod
    def run_task(self, task: Task) -> bool:
        """执行单个任务，返回是否成功。"""

    # ---------- 风控探针 ----------
    def is_suspended(self) -> bool:
        """页面是否被验证码/异常遮罩拦截。"""
        return False

    def progress_state(self) -> str:
        """'ok' | 'reset'（进度被清零）。"""
        return "ok"

    # ---------- 收尾 ----------
    def teardown(self) -> None:
        return None
