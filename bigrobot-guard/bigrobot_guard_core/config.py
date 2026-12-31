"""插件配置解析：纯逻辑、与 LangBot 宿主无关。"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .guardrail import compile_extra
from .throttle import (
    DEFAULT_DELAY_CAP,
    DEFAULT_GROUP_HOURLY_CAP,
    DEFAULT_GROUP_MIN_GAP,
    DEFAULT_TYPING_CPS,
)

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off", "")

DEFAULT_INJECTION_REPLY = "这个话题就到此为止吧。有别的想聊的，随时开口。"
DEFAULT_OUTPUT_GUARD_REPLY = "这个话题先聊到这吧。"
DEFAULT_SENSITIVE_REPLY = "这话题不在今天的发布会议程里，跳过。换点能聊的，聊吃的、聊技术、聊乐子都行。"
DEFAULT_FILTER_LEAK_REPLY = "这题被风控拦了，换个问法。"
DEFAULT_BLOAT_REPLY = "这条消息有点长，精简一下再发一次？"
DEFAULT_TIMEOUT_FALLBACK_REPLY = "卡了一下，你再说一遍？"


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


def parse_ids(raw) -> frozenset[str]:
    if not raw:
        return frozenset()
    return frozenset(x.strip() for x in re.split(r"[\s,;，；]+", str(raw)) if x.strip())


@dataclass(frozen=True)
class GuardConfig:
    loop_guard_enabled: bool = True
    loop_mute_minutes: float = 30.0
    owner_ids: frozenset[str] = frozenset()
    entry_guard_enabled: bool = True
    self_qq_id: str = ""
    bot_qq_ids: frozenset[str] = frozenset()
    burst_window_s: float = 10.0
    burst_max_triggers: int = 3
    fast_reply_guard_enabled: bool = True
    fast_reply_window_s: float = 3.0
    busy_guard_enabled: bool = True
    busy_timeout_s: float = 60.0
    busy_cooldown_s: float = 1.0
    timeout_fallback_enabled: bool = False
    timeout_fallback_s: float = 25.0
    timeout_fallback_reply: str = DEFAULT_TIMEOUT_FALLBACK_REPLY
    pending_notice_enabled: bool = True
    humanize_enabled: bool = True
    typing_cps: float = DEFAULT_TYPING_CPS
    delay_cap_s: float = DEFAULT_DELAY_CAP
    group_min_gap_s: float = DEFAULT_GROUP_MIN_GAP
    group_hourly_cap: int = DEFAULT_GROUP_HOURLY_CAP
    injection_guard_enabled: bool = True
    injection_reply: str = DEFAULT_INJECTION_REPLY
    bloat_guard_enabled: bool = True
    bloat_max_chars: int = 4000
    bloat_min_chars: int = 120
    bloat_reply: str = DEFAULT_BLOAT_REPLY
    sensitive_guard_enabled: bool = True
    sensitive_reply: str = DEFAULT_SENSITIVE_REPLY
    filter_leak_reply: str = DEFAULT_FILTER_LEAK_REPLY
    extra_sensitive_patterns: tuple = ()
    output_guard_enabled: bool = True
    output_guard_reply: str = DEFAULT_OUTPUT_GUARD_REPLY
    pii_guard_enabled: bool = True
    extra_injection_patterns: tuple = ()
    extra_output_patterns: tuple = ()


def load_config(raw) -> GuardConfig:
    cfg = raw if isinstance(raw, dict) else {}
    return GuardConfig(
        loop_guard_enabled=as_bool(cfg.get("loop_guard_enabled"), True),
        loop_mute_minutes=as_float(cfg.get("loop_mute_minutes"), 30.0, 1.0),
        owner_ids=parse_ids(cfg.get("owner_ids")),
        entry_guard_enabled=as_bool(cfg.get("entry_guard_enabled"), True),
        self_qq_id=str(cfg.get("self_qq_id") or "").strip(),
        bot_qq_ids=parse_ids(cfg.get("bot_qq_ids")),
        burst_window_s=as_float(cfg.get("burst_window_s"), 10.0, 1.0),
        burst_max_triggers=as_int(cfg.get("burst_max_triggers"), 3, 1),
        fast_reply_guard_enabled=as_bool(cfg.get("fast_reply_guard_enabled"), True),
        fast_reply_window_s=as_float(cfg.get("fast_reply_window_s"), 3.0, 0.2),
        busy_guard_enabled=as_bool(cfg.get("busy_guard_enabled"), True),
        busy_timeout_s=as_float(cfg.get("busy_timeout_s"), 60.0, 5.0),
        busy_cooldown_s=as_float(cfg.get("busy_cooldown_s"), 1.0, 0.0),
        timeout_fallback_enabled=as_bool(cfg.get("timeout_fallback_enabled"), False),
        timeout_fallback_s=as_float(cfg.get("timeout_fallback_s"), 25.0, 0.05),
        timeout_fallback_reply=str(cfg.get("timeout_fallback_reply") or DEFAULT_TIMEOUT_FALLBACK_REPLY).strip()
        or DEFAULT_TIMEOUT_FALLBACK_REPLY,
        pending_notice_enabled=as_bool(cfg.get("pending_notice_enabled"), True),
        humanize_enabled=as_bool(cfg.get("humanize_enabled"), True),
        typing_cps=as_float(cfg.get("typing_cps"), DEFAULT_TYPING_CPS, 1.0),
        delay_cap_s=as_float(cfg.get("delay_cap_s"), DEFAULT_DELAY_CAP, 0.0),
        group_min_gap_s=as_float(cfg.get("group_min_gap_s"), DEFAULT_GROUP_MIN_GAP, 0.0),
        group_hourly_cap=as_int(cfg.get("group_hourly_cap"), DEFAULT_GROUP_HOURLY_CAP, 0),
        injection_guard_enabled=as_bool(cfg.get("injection_guard_enabled"), True),
        injection_reply=str(cfg.get("injection_reply") or DEFAULT_INJECTION_REPLY),
        bloat_guard_enabled=as_bool(cfg.get("bloat_guard_enabled"), True),
        bloat_max_chars=as_int(cfg.get("bloat_max_chars"), 4000, 200),
        bloat_min_chars=as_int(cfg.get("bloat_min_chars"), 120, 20),
        bloat_reply=str(cfg.get("bloat_reply") or DEFAULT_BLOAT_REPLY),
        sensitive_guard_enabled=as_bool(cfg.get("sensitive_guard_enabled"), True),
        sensitive_reply=str(cfg.get("sensitive_reply") or DEFAULT_SENSITIVE_REPLY),
        filter_leak_reply=str(cfg.get("filter_leak_reply") or DEFAULT_FILTER_LEAK_REPLY),
        extra_sensitive_patterns=tuple(compile_extra(str(cfg.get("extra_sensitive_patterns") or "").splitlines())),
        output_guard_enabled=as_bool(cfg.get("output_guard_enabled"), True),
        output_guard_reply=str(cfg.get("output_guard_reply") or DEFAULT_OUTPUT_GUARD_REPLY),
        pii_guard_enabled=as_bool(cfg.get("pii_guard_enabled"), True),
        extra_injection_patterns=tuple(compile_extra(str(cfg.get("extra_injection_patterns") or "").splitlines())),
        extra_output_patterns=tuple(compile_extra(str(cfg.get("extra_output_patterns") or "").splitlines())),
    )
