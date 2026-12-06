"""模拟适配器：不需要浏览器、不需要账号，就能把整条流水线跑通。

用途：
  1. 验证 humanizer / guard / solver / scheduler 的接线；
  2. 观察拟人参数是否合理（动作间隔、题型耗时、错题率）；
  3. 给平台适配器开发当“对照实验”，改选择器前先确认逻辑没坏。
"""
from __future__ import annotations

import random
import time
from typing import Any, Dict, List, Optional

from .base import KIND_DISCUSSION, KIND_DOC, KIND_QUIZ, KIND_VIDEO, Adapter, Task

_DEMO_QUESTIONS = [
    ("下列哪一项最符合渗透测试中的最小影响原则？",
     ["优先使用只读探测手段验证漏洞", "直接执行破坏性验证以确认危害",
      "对生产库做全量脱敏导出", "先横向移动到域控再回溯"]),
    ("HTTP 状态码 403 通常表示什么？",
     ["服务器拒绝执行该请求", "请求资源不存在", "服务器内部错误", "资源已永久移动"]),
    ("关于 TCP 三次握手，正确的是？",
     ["SYN → SYN/ACK → ACK", "SYN → ACK → SYN/ACK", "ACK → SYN → SYN/ACK", "SYN → FIN → ACK"]),
    ("下列哪种做法最不利于保持会话可信度？",
     ["同一账号固定出口 IP", "多账号共用一份浏览器 profile",
      "保持与真人相近的操作节奏", "控制每日任务总量"]),
]


class MockMouse:
    def __init__(self, page: "MockPage"):
        self.page = page
        self.moves = 0

    def move(self, x: float, y: float, **kw) -> None:
        self.moves += 1
        self.page.pos = (x, y)
        self.page._micro()

    def click(self, x: float, y: float, **kw) -> None:
        self.page.clicks += 1
        self.page._micro()

    def wheel(self, dx: float, dy: float) -> None:
        self.page.scrolls += 1
        self.page._micro()


class MockKeyboard:
    def __init__(self, page: "MockPage"):
        self.page = page

    def type(self, text: str, **kw) -> None:
        self.page.typed += text
        self.page._micro()

    def press(self, key: str) -> None:
        self.page.keys.append(key)
        self.page._micro()


class MockLocator:
    def __init__(self, page: "MockPage", selector: str):
        self.page = page
        self.selector = selector

    def bounding_box(self) -> Dict[str, float]:
        rng = self.page.rng
        return {
            "x": rng.uniform(80, 900),
            "y": rng.uniform(120, 700),
            "width": rng.uniform(80, 320),
            "height": rng.uniform(18, 46),
        }

    def click(self) -> None:
        self.page.mouse.click(0, 0)


class MockPage:
    """实现 playwright Page 的最小子集，时间按 speed 缩放。"""

    def __init__(self, speed: float = 0.02, seed: Optional[int] = None):
        self.speed = max(0.001, speed)
        self.rng = random.Random(seed)
        self.mouse = MockMouse(self)
        self.keyboard = MockKeyboard(self)
        self.pos = (0.0, 0.0)
        self.moves = self.clicks = self.scrolls = 0
        self.keys: List[str] = []
        self.typed = ""
        self.sim_time = 0.0
        self._listeners: Dict[str, list] = {}
        self.url = "about:blank"

    def _micro(self) -> None:
        self.sim_time += 0.002

    def wait_for_timeout(self, ms: int) -> None:
        self.sim_time += ms / 1000.0 * self.speed
        time.sleep(min(ms / 1000.0 * self.speed, 0.05))

    def goto(self, url: str, **kw) -> None:
        self.url = url

    def locator(self, selector: str) -> MockLocator:
        return MockLocator(self, selector)

    def query_selector_all(self, selector: str) -> list:
        return []

    def on(self, event: str, handler) -> None:
        self._listeners.setdefault(event, []).append(handler)

    def screenshot(self, path: Optional[str] = None, **kw) -> bytes:
        if path:
            try:
                with open(path, "wb") as fh:
                    fh.write(b"MOCKPNG")
            except OSError:
                pass
        return b"MOCKPNG"

    def evaluate(self, js: str, arg: Any = None) -> Any:
        if "/*CB:FINGERPRINT*/" in js:
            return {
                "webdriver": False,
                "hasFocus": True,
                "plugins": 5,
                "languages": "zh-CN,zh,en",
                "ua": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
                "dpr": 1.25,
                "screen": [1920, 1080],
                "cores": 12,
                "mem": 8,
                "chromeProp": "object",
                "chromeRuntime": True,
                "outerInner": [1920, 1040, 1880, 950],
                "tz": "Asia/Shanghai",
                "webgl": "ANGLE (NVIDIA, NVIDIA GeForce RTX 3050 Direct3D11 vs_5_0 ps_5_0, D3D11)",
                "leaks": [],
            }
        if "/*CB:CDPLEAK*/" in js:
            return {"stack": "", "hits": []}
        if "innerWidth" in js:
            return [1880, 950]
        return None


class MockAdapter(Adapter):
    kind = "mock"

    SUSPEND_PROB = 0.04

    def __init__(self, cfg, humanizer, solver, telemetry, speed: float = 0.02, seed: int = 7):
        super().__init__(cfg, humanizer, solver, telemetry)
        self.page = MockPage(speed=speed, seed=seed)
        self.rng = random.Random(seed)
        self._tasks: List[Task] = []
        self._suspended = False
        self._progress = "ok"

    # ---------- 生命周期 ----------
    def prepare(self) -> bool:
        self.tele.event("mock_prepare", url=self.cfg.get("target_url"))
        self.page.goto(self.cfg.get("target_url", "about:blank"))
        n = self.cfg.geti("simulate.tasks", 6)
        kinds = [KIND_VIDEO, KIND_QUIZ, KIND_VIDEO, KIND_DOC, KIND_QUIZ, KIND_DISCUSSION]
        self._tasks = [
            Task(tid=f"t{i:02d}", kind=kinds[i % len(kinds)], title=f"第{i + 1}节 示例章节")
            for i in range(n)
        ]
        if self.cfg.getb("simulate.seed_bank", True):
            seeded = 0
            for q, opts in _DEMO_QUESTIONS:
                if self.solver.bank.lookup(q, opts) is None:
                    self.solver.bank.save(q, opts[0], opts)
                    seeded += 1
            self.tele.event("mock_bank_seeded", count=seeded, total=self.solver.bank.size())
        self.tele.event("mock_tasks", count=len(self._tasks))
        return True

    def list_tasks(self) -> List[Task]:
        return [t for t in self._tasks if not t.done]

    # ---------- 执行 ----------
    def run_task(self, task: Task) -> bool:
        self.tele.event("task_begin", task=task.tid, kind2=task.kind, title=task.title)
        self._suspended = self.rng.random() < self.SUSPEND_PROB

        if task.kind == KIND_VIDEO:
            ok = self._play_video(task)
        elif task.kind == KIND_QUIZ:
            ok = self._do_quiz(task)
        elif task.kind == KIND_DOC:
            ok = self._read_doc(task)
        else:
            ok = self._post_discussion(task)

        if ok:
            task.done = True
        self.tele.event("task_end", task=task.tid, ok=ok)
        return ok

    # ---------- 各类任务 ----------
    def _play_video(self, task: Task) -> bool:
        human = self.human
        human.click(self.page, self.page.locator(self.cfg.get("selectors.play_btn", "button.play")))
        duration = self.rng.uniform(180, 600)
        speed = human.video_speed()
        elapsed = 0.0
        tick = 0
        self.tele.event("video_start", task=task.tid, duration=round(duration), speed=speed)
        while elapsed < duration:
            step = self.rng.uniform(18, 42)
            human.sleep(self.page, step * self.cfg.getf("simulate.time_scale", 1.0) * 0.02)
            elapsed += step * speed
            tick += 1
            if tick % 4 == 0:
                human.fidget(self.page)
            if self._suspended:
                self.tele.event("video_suspended", task=task.tid, at=round(elapsed))
                return False
        return True

    def _do_quiz(self, task: Task) -> bool:
        human = self.human
        human.read_pause(self.page, weight=1.4)
        human.scroll_page(self.page, total=self.rng.uniform(200, 500))

        q_text, options = self.rng.choice(_DEMO_QUESTIONS)
        human.read_pause(self.page, weight=len(q_text) / 20.0)
        human.think_pause(self.page, len(q_text))

        decision = self.solver.decide(q_text, options)
        self.tele.event(
            "answer",
            task=task.tid,
            source=decision.source,
            index=decision.index,
            mistaken=decision.mistaken,
            confidence=round(decision.confidence, 2),
        )
        human.click(self.page, self.page.locator(f"{self.cfg.get('selectors.option', '.opt')}:nth-child({decision.index + 1})"))
        human.pause(self.page, 0.8, 3.2)
        human.click(self.page, self.page.locator(self.cfg.get("selectors.submit", "button.submit")))
        human.pause(self.page, 1.0, 4.0)
        return not self._suspended

    def _read_doc(self, task: Task) -> bool:
        human = self.human
        human.read_pause(self.page, weight=2.0)
        human.scroll_page(self.page, total=self.rng.uniform(800, 2200))
        human.pause(self.page, 1.5, 6.0)
        return not self._suspended

    def _post_discussion(self, task: Task) -> bool:
        human = self.human
        human.read_pause(self.page, weight=1.0)
        human.click(self.page, self.page.locator(self.cfg.get("selectors.discussion_box", "textarea")))
        draft = "按课程要求完成本节学习，重点整理了对该知识点的理解与疑问，后续继续跟进。"
        human.type_text(self.page, draft)
        human.pause(self.page, 1.2, 4.5)
        human.click(self.page, self.page.locator(self.cfg.get("selectors.discussion_submit", "button.post")))
        human.pause(self.page, 1.0, 3.0)
        return not self._suspended

    # ---------- 探针 ----------
    def is_suspended(self) -> bool:
        return self._suspended

    def progress_state(self) -> str:
        if self._suspended and self.rng.random() < 0.3:
            self._progress = "reset"
        return self._progress

    def stats(self) -> dict:
        return {
            "mouse_moves": self.page.moves,
            "clicks": self.page.clicks,
            "scrolls": self.page.scrolls,
            "keys": len(self.page.keys),
            "typed_chars": len(self.page.typed),
        }
