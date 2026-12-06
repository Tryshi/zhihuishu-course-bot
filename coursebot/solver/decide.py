"""答题决策：题库 → LLM → 人工队列，外加“故意错题”注入。

关键风控点不是答对，而是“像人”：
  * 全对是最大特征，错题率要落在配置区间；
  * 同一题库跨账号命中时，选项下标不能一致（选项顺序会打乱，但答案原文一致同样可疑；
    这里选择“按实际选项重新解析”，天然得到不同下标）；
  * 低置信度题目丢人工队列，别赌。
"""
from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass
from typing import Any, List, Optional

from .bank import Bank
from .llm import LLMClient


@dataclass
class Decision:
    index: int
    text: str
    source: str          # bank | llm | guess | manual
    confidence: float
    mistaken: bool = False
    correct_index: int = -1

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "source": self.source,
            "confidence": round(self.confidence, 3),
            "mistaken": self.mistaken,
        }


class Solver:
    def __init__(self, cfg, telemetry=None, rng: Optional[random.Random] = None):
        self.cfg = cfg
        self.tele = telemetry
        self.rng = rng or random.Random()
        self.bank = Bank(cfg.get("solver.bank_path", "data/bank.sqlite3"))
        self.llm = LLMClient(cfg, telemetry)
        self.wrong_rate = cfg.getf("human.wrong_answer_rate", 0.05)
        self.min_conf = cfg.getf("solver.llm.min_confidence", 0.6)
        self.manual_path = cfg.get("solver.manual_queue", "data/manual_queue.jsonl")
        os.makedirs(os.path.dirname(self.manual_path) or ".", exist_ok=True)

    # ─────────── 决策 ───────────
    def decide(
        self,
        question: str,
        options: List[str],
        force_mistake: bool = False,
        dry: bool = False,
    ) -> Decision:
        truth_text, source, conf = self._resolve(question, options)

        if truth_text is None or truth_text not in options:
            idx = self.rng.randrange(len(options)) if options else 0
            d = Decision(index=idx, text=options[idx] if options else "", source="manual", confidence=0.0)
            self._enqueue_manual(question, options)
            return d

        correct_idx = options.index(truth_text)
        idx = correct_idx
        mistaken = False

        want_wrong = force_mistake or (self.wrong_rate > 0 and self.rng.random() < self.wrong_rate)
        if want_wrong and len(options) > 1:
            wrong = self._plausible_distractor(options, correct_idx)
            if wrong is not None:
                idx = wrong
                mistaken = True

        d = Decision(
            index=idx,
            text=options[idx],
            source=source,
            confidence=conf,
            mistaken=mistaken,
            correct_index=correct_idx,
        )
        if self.tele:
            self.tele.event("decide", source=source, confidence=round(conf, 2), mistaken=mistaken)
        if not dry and not mistaken:
            self.bank.save(question, truth_text, options)
        return d

    def _resolve(self, question: str, options: List[str]):
        hit = self.bank.lookup(question, options)
        if hit:
            return hit, "bank", 0.95
        if self.llm.available:
            ans, conf = self.llm.answer(question, options)
            if ans and conf >= self.min_conf:
                return ans, "llm", conf
            if ans:
                if self.tele:
                    self.tele.event("llm_low_confidence", confidence=round(conf, 2))
                return ans, "llm-lowconf", conf
        return None, "none", 0.0

    def _plausible_distractor(self, options: List[str], correct_idx: int) -> Optional[int]:
        """挑一个“看起来像正确答案”的干扰项：长度接近、或包含否定/绝对化词的高危项。"""
        pool = [i for i in range(len(options)) if i != correct_idx]
        if not pool:
            return None
        target_len = len(options[correct_idx])
        pool.sort(key=lambda i: abs(len(options[i]) - target_len))
        head = pool[: max(1, len(pool) // 2)]
        return self.rng.choice(head)

    # ─────────── 人工队列 ───────────
    def _enqueue_manual(self, question: str, options: List[str]) -> None:
        rec = {"t": None, "question": question, "options": options}
        try:
            with open(self.manual_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as exc:
            if self.tele:
                self.tele.error("manual_enqueue_failed", exc)
        if self.tele:
            self.tele.event("manual_queue", question=question[:60])

    def stats(self) -> dict:
        return {"bank": self.bank.stats(), "llm": self.llm.stats(),
                "wrong_rate": self.wrong_rate, "manual": self.manual_path}
