"""插件配置解析：纯逻辑、与 LangBot 宿主无关。"""
from __future__ import annotations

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


@dataclass(frozen=True)
class ActionsConfig:
    tool_enabled: bool = True
    approval_ttl_s: int = 300
    max_audit_entries: int = 2000
    auto_sync_group_card: bool = True
    group_card_name: str = "BigRobot"
    protocol: str = "auto"


def load_config(raw) -> ActionsConfig:
    cfg = raw if isinstance(raw, dict) else {}
    return ActionsConfig(
        tool_enabled=as_bool(cfg.get("tool_enabled"), True),
        approval_ttl_s=as_int(cfg.get("approval_ttl_s"), 300, 15),
        max_audit_entries=as_int(cfg.get("max_audit_entries"), 2000, 10),
        auto_sync_group_card=as_bool(cfg.get("auto_sync_group_card"), True),
        group_card_name=str(cfg.get("group_card_name") or "BigRobot").strip() or "BigRobot",
        protocol=load_protocol_mode(cfg.get("protocol"), "auto"),
    )
