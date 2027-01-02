"""插件配置解析：纯逻辑、与 LangBot 宿主无关。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .history import HISTORY_LIMIT_MAX
from .protocols import load_protocol_mode
from .store import MAX_INJECT_CHARS, MAX_NOTES, MAX_RECENT_MESSAGES

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off", "")
_DEFAULT_BOT_ID = "1000001"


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


def parse_ids(raw) -> frozenset[str]:
    """逗号 / 空格 / 分号（含中文标点）分隔的 ID 集合。"""
    if not raw:
        return frozenset()
    return frozenset(x.strip() for x in re.split(r"[\s,;，；]+", str(raw)) if x.strip())


@dataclass(frozen=True)
class RelationsConfig:
    inject_enabled: bool = True
    auto_learn_names: bool = True
    max_other_peers: int = 6
    max_inject_chars: int = MAX_INJECT_CHARS
    max_notes: int = MAX_NOTES
    recent_context_enabled: bool = True
    recent_context_max_messages: int = MAX_RECENT_MESSAGES
    history_fetch_enabled: bool = True
    history_fetch_max_messages: int = HISTORY_LIMIT_MAX
    onebot_config_dir: str = ""
    protocol: str = "auto"
    bot_ids: frozenset[str] = field(default_factory=lambda: frozenset({_DEFAULT_BOT_ID}))


def load_config(raw, env_onebot_dir: str = "") -> RelationsConfig:
    cfg = raw if isinstance(raw, dict) else {}
    bots = set(parse_ids(cfg.get("bot_qq_ids") or _DEFAULT_BOT_ID))
    bots.add(_DEFAULT_BOT_ID)
    onebot_dir = str(cfg.get("onebot_config_dir") or env_onebot_dir or "").strip()
    return RelationsConfig(
        inject_enabled=as_bool(cfg.get("inject_enabled"), True),
        auto_learn_names=as_bool(cfg.get("auto_learn_names"), True),
        max_other_peers=as_int(cfg.get("max_other_peers"), 6, 0, 12),
        max_inject_chars=as_int(cfg.get("max_inject_chars"), MAX_INJECT_CHARS, 300, 1800),
        max_notes=as_int(cfg.get("max_notes"), MAX_NOTES, 3, MAX_NOTES),
        recent_context_enabled=as_bool(cfg.get("recent_context_enabled"), True),
        recent_context_max_messages=as_int(
            cfg.get("recent_context_max_messages"), MAX_RECENT_MESSAGES, 0, MAX_RECENT_MESSAGES
        ),
        history_fetch_enabled=as_bool(cfg.get("history_fetch_enabled"), True),
        history_fetch_max_messages=as_int(
            cfg.get("history_fetch_max_messages"), HISTORY_LIMIT_MAX, 1, HISTORY_LIMIT_MAX
        ),
        onebot_config_dir=onebot_dir,
        protocol=load_protocol_mode(cfg.get("protocol"), "auto"),
        bot_ids=frozenset(bots),
    )
