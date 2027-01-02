"""插件配置解析：纯逻辑、与 LangBot 宿主无关。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .protocols import load_protocol_mode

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
class EmotesConfig:
    render_enabled: bool = True
    prompt_hint_enabled: bool = True
    tool_enabled: bool = True
    split_enabled: bool = True
    split_max_chars: int = 90
    split_max_parts: int = 3
    split_interval_s: float = 1.2
    auto_laugh_enabled: bool = True
    auto_laugh_prob: float = 0.28
    emote_dir: str = ""
    max_emotes: int = 120
    protocol: str = "auto"


def load_config(raw) -> EmotesConfig:
    cfg = raw if isinstance(raw, dict) else {}
    return EmotesConfig(
        render_enabled=as_bool(cfg.get("render_enabled"), True),
        prompt_hint_enabled=as_bool(cfg.get("prompt_hint_enabled"), True),
        tool_enabled=as_bool(cfg.get("tool_enabled"), True),
        split_enabled=as_bool(cfg.get("split_enabled"), True),
        split_max_chars=as_int(cfg.get("split_max_chars"), 90, 20, 500),
        split_max_parts=as_int(cfg.get("split_max_parts"), 3, 1, 5),
        split_interval_s=as_float(cfg.get("split_interval_s"), 1.2, 0.0, 10.0),
        auto_laugh_enabled=as_bool(cfg.get("auto_laugh_enabled"), True),
        auto_laugh_prob=as_float(cfg.get("auto_laugh_prob"), 0.28, 0.0, 1.0),
        emote_dir=str(cfg.get("emote_dir") or "").strip(),
        max_emotes=as_int(cfg.get("max_emotes"), 120, 1, 300),
        protocol=load_protocol_mode(cfg.get("protocol"), "auto"),
    )
