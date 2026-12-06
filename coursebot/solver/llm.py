"""LLM 作答通道（OpenAI 兼容 /v1/chat/completions）。无 key 时静默降级为不可用。"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

_PROMPT = """你是答题引擎。只输出 JSON，不要解释、不要 Markdown。

题目：{question}
选项：
{options}

要求：
1. answer 必须是下面某个选项的完整原文，逐字一致。
2. confidence 是 0~1 的浮点数，表示你确信该选项正确的程度。
3. 若确实无法判断，answer 给空字符串，confidence 给 0。

输出格式：{{"answer": "...", "confidence": 0.0}}"""


class LLMClient:
    def __init__(self, cfg, telemetry=None):
        self.tele = telemetry
        self.enabled = cfg.getb("solver.llm.enabled", False)
        self.base_url = cfg.get("solver.llm.base_url", "")
        self.model = cfg.get("solver.llm.model", "")
        self.key_env = cfg.get("solver.llm.api_key_env", "LLM_API_KEY")
        self.timeout = cfg.getf("solver.llm.timeout_s", 45.0)
        self.min_conf = cfg.getf("solver.llm.min_confidence", 0.6)
        self.api_key = os.environ.get(self.key_env, "")
        self.calls = 0
        self.failures = 0

    @property
    def available(self) -> bool:
        return bool(self.enabled and self.api_key and self.base_url)

    # ─────────── 主入口 ───────────
    def answer(self, question: str, options: List[str]) -> Tuple[Optional[str], float]:
        if not self.available:
            return None, 0.0
        opts_txt = "\n".join(f"{chr(65 + i)}. {o}" for i, o in enumerate(options))
        prompt = _PROMPT.format(question=question, options=opts_txt)
        self.calls += 1
        try:
            raw = self._post(prompt)
        except Exception as exc:
            self.failures += 1
            if self.tele:
                self.tele.error("llm_failed", exc, call=self.calls)
            return None, 0.0
        return self._parse(raw, options)

    # ─────────── HTTP ───────────
    def _post(self, prompt: str) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": 200,
        }
        req = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
        return body["choices"][0]["message"]["content"]

    # ─────────── 解析 ───────────
    def _parse(self, raw: str, options: List[str]) -> Tuple[Optional[str], float]:
        text = (raw or "").strip()
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                obj = json.loads(m.group(0))
                ans = str(obj.get("answer", "")).strip()
                conf = float(obj.get("confidence", 0.0))
                if ans:
                    hit = self._match(ans, options)
                    if hit is not None:
                        return options[hit], max(0.0, min(1.0, conf))
                return None, max(0.0, min(1.0, conf))
            except (ValueError, TypeError):
                pass
        # 兜底：直接找选项原文
        hit = self._match(text, options)
        if hit is not None:
            return options[hit], 0.4
        return None, 0.0

    @staticmethod
    def _match(text: str, options: List[str]) -> Optional[int]:
        t = text.strip()
        for i, opt in enumerate(options):
            if t == opt.strip():
                return i
        for i, opt in enumerate(options):
            if opt.strip() and opt.strip() in t:
                return i
        # "A" / "A." 形式
        m = re.match(r"^([A-H])(?:[.、．)）:：]|\b)", t)
        if m:
            idx = ord(m.group(1)) - 65
            if 0 <= idx < len(options):
                return idx
        return None

    def stats(self) -> Dict[str, Any]:
        return {"calls": self.calls, "failures": self.failures, "available": self.available}
