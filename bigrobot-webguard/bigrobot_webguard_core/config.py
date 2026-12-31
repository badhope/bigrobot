"""插件配置解析：纯逻辑、与 LangBot 宿主无关。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .fetcher import MAX_CHARS, MIN_CHARS
from .url_guard import MAX_BYTES, MAX_REDIRECTS

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off", "")


def as_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        s = value.strip().lower()
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
    return default


def as_int(value, default: int, lo: int | None = None, hi: int | None = None) -> int:
    if isinstance(value, bool):
        return default
    try:
        n = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


def as_float(value, default: float, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(value, bool):
        return default
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(n):
        return default
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


@dataclass(frozen=True)
class WebguardConfig:
    tool_enabled: bool = True
    search_enabled: bool = True
    search_results: int = 5
    max_chars: int = 2000
    max_bytes: int = MAX_BYTES
    max_redirects: int = MAX_REDIRECTS
    timeout_s: float = 15.0
    markdown_output: bool = True


def load_config(raw) -> WebguardConfig:
    cfg = raw if isinstance(raw, dict) else {}
    return WebguardConfig(
        tool_enabled=as_bool(cfg.get("tool_enabled"), True),
        search_enabled=as_bool(cfg.get("search_enabled"), True),
        search_results=as_int(cfg.get("search_results"), 5, 3, 8),
        max_chars=as_int(cfg.get("max_chars"), 2000, MIN_CHARS, MAX_CHARS),
        max_bytes=as_int(cfg.get("max_bytes"), MAX_BYTES, 10_000, 5_000_000),
        max_redirects=as_int(cfg.get("max_redirects"), MAX_REDIRECTS, 0, 5),
        timeout_s=as_float(cfg.get("timeout_s"), 15.0, 3.0, 30.0),
        markdown_output=as_bool(cfg.get("markdown_output"), True),
    )
