"""题库：sqlite 本地缓存，命中即零成本。键只取题干，值存答案原文（选项顺序会变）。"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

_PUNCT = re.compile(r"[\s\u3000，。、；：？！“”‘’（）【】《》,.;:?!\"'()\[\]<>~`|\\/·—\-_+=*&^%$#@]+")


def normalize(text: str) -> str:
    t = (text or "").strip().lower()
    t = _PUNCT.sub("", t)
    return t


def qkey(question: str, options: Optional[List[str]] = None) -> str:
    """题干为主键；无题干时才退化为选项拼串。"""
    base = normalize(question)
    if not base and options:
        base = normalize("|".join(options))
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


class Bank:
    def __init__(self, path: str = "data/bank.sqlite3"):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS qa (
                   qkey   TEXT PRIMARY KEY,
                   qtext  TEXT NOT NULL,
                   answer TEXT NOT NULL,
                   hits   INTEGER NOT NULL DEFAULT 0,
                   ctime  REAL NOT NULL,
                   mtime  REAL NOT NULL
               )"""
        )
        self.conn.commit()
        self._stat: Dict[str, int] = {"hit": 0, "miss": 0, "write": 0}

    # ─────────── 读 ───────────
    def lookup(self, question: str, options: Optional[List[str]] = None) -> Optional[str]:
        k = qkey(question, options)
        row = self.conn.execute("SELECT answer FROM qa WHERE qkey = ?", (k,)).fetchone()
        if row:
            self._stat["hit"] += 1
            self.conn.execute("UPDATE qa SET hits = hits + 1, mtime = ? WHERE qkey = ?", (time.time(), k))
            self.conn.commit()
            return row[0]
        self._stat["miss"] += 1
        return None

    def resolve_index(self, answer: str, options: List[str]) -> Optional[int]:
        """把答案原文对回选项下标；支持原文匹配与包含匹配。"""
        norm_answer = normalize(answer)
        if not norm_answer:
            return None
        for i, opt in enumerate(options):
            if normalize(opt) == norm_answer:
                return i
        for i, opt in enumerate(options):
            n = normalize(opt)
            if n and (n in norm_answer or norm_answer in n):
                return i
        return None

    # ─────────── 写 ───────────
    def save(self, question: str, answer: str, options: Optional[List[str]] = None) -> None:
        k = qkey(question, options)
        if not k or not answer:
            return
        now = time.time()
        self.conn.execute(
            """INSERT INTO qa (qkey, qtext, answer, hits, ctime, mtime)
               VALUES (?, ?, ?, 0, ?, ?)
               ON CONFLICT(qkey) DO UPDATE SET answer = excluded.answer, mtime = excluded.mtime""",
            (k, (question or "")[:2000], answer, now, now),
        )
        self.conn.commit()
        self._stat["write"] += 1

    # ─────────── 维护 ───────────
    def delete(self, question: str) -> bool:
        cur = self.conn.execute("DELETE FROM qa WHERE qkey = ?", (qkey(question),))
        self.conn.commit()
        return cur.rowcount > 0

    def size(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM qa").fetchone()[0])

    def stats(self) -> Dict[str, Any]:
        return {"size": self.size(), **self._stat}

    def export(self, path: str) -> int:
        rows = self.conn.execute("SELECT qtext, answer FROM qa ORDER BY mtime DESC").fetchall()
        with open(path, "w", encoding="utf-8") as fh:
            for q, a in rows:
                fh.write(f"{q}\t{a}\n")
        return len(rows)
