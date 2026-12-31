"""插件配置解析：纯逻辑、与 LangBot 宿主无关，便于单测与复用。"""
from __future__ import annotations

import math
from dataclasses import dataclass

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
class ToolsConfig:
    weather_enabled: bool = True
    default_timezone: str = "Asia/Shanghai"
    timeout_s: float = 12.0


def load_config(raw) -> ToolsConfig:
    cfg = raw if isinstance(raw, dict) else {}
    tz = str(cfg.get("default_timezone") or "Asia/Shanghai").strip() or "Asia/Shanghai"
    return ToolsConfig(
        weather_enabled=as_bool(cfg.get("weather_enabled"), True),
        default_timezone=tz,
        timeout_s=as_float(cfg.get("timeout_s"), 12.0, 3.0, 30.0),
    )
