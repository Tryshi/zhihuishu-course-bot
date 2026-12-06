"""配置加载器。

优先使用 PyYAML；环境里没有 PyYAML 时回落到内置迷你解析器
（只覆盖本工程 config.example.yaml 用到的 YAML 子集：缩进 map、`- ` 列表、
内联列表 [a, b]、引号串、bool/int/float）。这样模拟模式零依赖可跑。
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple


class ConfigError(RuntimeError):
    pass


# ────────────────────────── 迷你 YAML ──────────────────────────

def _strip_comment(line: str) -> str:
    out: List[str] = []
    quote: Optional[str] = None
    for ch in line:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            out.append(ch)
            continue
        if ch == "#":
            break
        out.append(ch)
    return "".join(out).rstrip()


def _coerce(text: str) -> Any:
    t = text.strip()
    if t == "":
        return None
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        return t[1:-1]
    low = t.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~"):
        return None
    if t.startswith("[") and t.endswith("]"):
        inner = t[1:-1].strip()
        if not inner:
            return []
        return [_coerce(p) for p in inner.split(",")]
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        return t


def mini_yaml(text: str) -> Dict[str, Any]:
    root: Dict[str, Any] = {}
    # frame = {"indent", "node", "origin": (parent_node, key) | None}
    stack: List[Dict[str, Any]] = [{"indent": -1, "node": root, "origin": None}]

    for raw in text.splitlines():
        if not raw.strip():
            continue
        line = _strip_comment(raw.replace("\t", "    "))
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()

        while len(stack) > 1 and indent <= stack[-1]["indent"]:
            stack.pop()
        frame = stack[-1]

        if body.startswith("- ") or body == "-":
            node = frame["node"]
            if isinstance(node, dict):
                origin = frame.get("origin")
                if origin is not None and not node:
                    parent, key = origin
                    node = []
                    parent[key] = node
                    frame["node"] = node
                else:
                    continue
            if isinstance(node, list):
                node.append(_coerce(body[1:]) if body != "-" else None)
            continue

        if ":" not in body:
            continue
        key, _, value = body.partition(":")
        key = key.strip()
        value = value.strip()
        node = frame["node"]
        if not isinstance(node, dict):
            continue
        if value == "":
            child: Dict[str, Any] = {}
            node[key] = child
            stack.append({"indent": indent, "node": child, "origin": (node, key)})
        else:
            node[key] = _coerce(value)
    return root


# ────────────────────────── Config ──────────────────────────

def _dig(raw: Any, keys: List[str]) -> Any:
    cur = raw
    for k in keys:
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        elif isinstance(cur, list) and k.isdigit() and int(k) < len(cur):
            cur = cur[int(k)]
        else:
            return None
    return cur


def _deep_merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v
    return dst


class Config:
    """点路径读取：cfg.get("human.error_rate", 0.05)。"""

    PLACEHOLDER_KEYS = ("target_url", "account_id", "course_id")
    LOCAL_OVERLAY = "config.local.yaml"

    def __init__(self, raw: Dict[str, Any], path: str = "<inline>"):
        self.raw = raw or {}
        self.path = path
        self.overlays: List[str] = []

    # ---------- 构造 ----------
    @classmethod
    def _parse_file(cls, path: str) -> Tuple[Dict[str, Any], str]:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        stripped = text.lstrip()
        if path.lower().endswith(".json") or stripped.startswith("{"):
            import json

            return json.loads(text), "json"
        try:
            import yaml  # type: ignore

            return (yaml.safe_load(text) or {}), "pyyaml"
        except ImportError:
            return mini_yaml(text), "builtin"

    @classmethod
    def load(cls, path: str) -> "Config":
        if not os.path.exists(path):
            raise ConfigError(f"配置文件不存在: {path}")
        raw, engine = cls._parse_file(path)
        if not isinstance(raw, dict):
            raise ConfigError(f"配置顶层必须是 map: {path}")

        cfg = cls(raw, path)
        cfg.parser_engine = engine

        # 本地覆盖：config.local.yaml（已 gitignore），用来放个人的 course_url 等
        overlay = os.path.join(os.getcwd(), cls.LOCAL_OVERLAY)
        if os.path.exists(overlay):
            try:
                o_raw, _ = cls._parse_file(overlay)
                if isinstance(o_raw, dict):
                    _deep_merge(cfg.raw, o_raw)
                    cfg.overlays.append(overlay)
            except Exception as exc:
                print(f"[config] 忽略本地覆盖 {overlay}: {exc}")

        # 环境变量覆盖三个占位
        for env_key, key in (
            ("CB_TARGET_URL", "target_url"),
            ("CB_ACCOUNT_ID", "account_id"),
            ("CB_COURSE_ID", "course_id"),
        ):
            if os.environ.get(env_key):
                cfg.raw[key] = os.environ[env_key]
        return cfg

    # ---------- 读取 ----------
    def get(self, path: str, default: Any = None) -> Any:
        val = _dig(self.raw, path.split("."))
        return default if val is None else val

    def geti(self, path: str, default: int = 0) -> int:
        try:
            return int(self.get(path, default))
        except (TypeError, ValueError):
            return default

    def getf(self, path: str, default: float = 0.0) -> float:
        try:
            return float(self.get(path, default))
        except (TypeError, ValueError):
            return default

    def getb(self, path: str, default: bool = False) -> bool:
        val = self.get(path, default)
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in ("1", "true", "yes", "on")
        return bool(val)

    def getlist(self, path: str, default: Optional[List[Any]] = None) -> List[Any]:
        val = self.get(path, default if default is not None else [])
        if isinstance(val, list):
            return val
        if isinstance(val, str):
            return [p.strip() for p in val.split(",") if p.strip()]
        return list(default or [])

    def getrange(self, path: str, default: Optional[Tuple[float, float]] = None) -> Tuple[float, float]:
        fallback = default if default is not None else (0.0, 1.0)
        lst = self.getlist(path, list(fallback))
        try:
            lo, hi = float(lst[0]), float(lst[1])
        except (IndexError, TypeError, ValueError):
            lo, hi = fallback
        if hi < lo:
            lo, hi = hi, lo
        return lo, hi

    # ---------- 校验 ----------
    def pending_placeholders(self) -> List[str]:
        """返回仍是大写占位符的必填项。"""
        bad = []
        for key in self.PLACEHOLDER_KEYS:
            val = self.get(key, "")
            if not isinstance(val, str):
                continue
            core = val.replace("https://", "").replace("http://", "").strip("/")
            if not core:
                bad.append(key)
            elif core.upper() == core and any(c.isalpha() for c in core):
                bad.append(key)
        return bad

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Config {self.path} engine={getattr(self, 'parser_engine', '?')}>"
