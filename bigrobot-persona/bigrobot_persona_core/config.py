"""插件配置解析：纯逻辑、与 LangBot 宿主无关。"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field

from . import persona_caps
from .character import DEFAULT_EDGE_LEVEL, normalize_edge_level

logger = logging.getLogger(__name__)

VALID_MODES = ("off", "audit", "rewrite", "ensemble")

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


def _load_json(raw, field_name: str):
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except ValueError:
        logger.warning("bigrobot-persona: %s 不是合法 JSON，已忽略", field_name)
        return {}


def parse_slot_overrides(raw) -> dict[str, dict[str, str]]:
    """解析 persona_slot_overrides：{"card_id": {"slot": "value"}}，非法内容忽略。"""
    data = _load_json(raw, "persona_slot_overrides")
    if not isinstance(data, dict):
        return {}
    out: dict[str, dict[str, str]] = {}
    for pid, mapping in data.items():
        if not isinstance(pid, str) or not isinstance(mapping, dict):
            continue
        clean: dict[str, str] = {}
        for k, v in mapping.items():
            if not isinstance(k, str):
                continue
            if isinstance(v, bool):
                continue
            if isinstance(v, float) and not math.isfinite(v):
                continue
            if isinstance(v, (str, int, float)):
                clean[k[:64]] = str(v)[:200]
        if clean and pid.strip():
            out[pid.strip()[:64]] = clean
    return out


def parse_edge_overrides(raw) -> dict[str, int]:
    """解析 persona_edge_overrides：{"card_id": 0-3}，非法项忽略并钳制到 0-3。"""
    data = _load_json(raw, "persona_edge_overrides")
    if not isinstance(data, dict):
        return {}
    out: dict[str, int] = {}
    for pid, value in data.items():
        if not isinstance(pid, str) or isinstance(value, bool):
            continue
        if not isinstance(value, (int, float, str)):
            continue
        try:
            out[pid.strip()] = normalize_edge_level(value)
        except (TypeError, ValueError, OverflowError):
            continue
    return out


def parse_caps(raw) -> dict:
    data = _load_json(raw, "persona_caps_items")
    return persona_caps.normalize_items(data)


@dataclass(frozen=True)
class PersonaConfig:
    inject_enabled: bool = True
    inject_mode: str = "append"
    default_persona: str = "demo"
    slot_overrides: dict = field(default_factory=dict)
    edge_level: int = DEFAULT_EDGE_LEVEL
    edge_overrides: dict = field(default_factory=dict)
    gate_mode: str = "rewrite"
    gate_max_rounds: int = 1
    model_uuid: str = ""
    rewrite_timeout_s: float = 30.0
    attach_images_enabled: bool = True
    attach_max_images: int = 2
    caps_items: dict = field(default_factory=dict)


def load_config(raw, card_ids=None) -> PersonaConfig:
    cfg = raw if isinstance(raw, dict) else {}
    mode = str(cfg.get("inject_mode") or "append").strip().lower()
    default_id = str(cfg.get("default_persona") or "demo").strip()
    if card_ids is not None and default_id not in card_ids:
        default_id = "demo"
    gate_mode = str(cfg.get("gate_mode") or "rewrite").strip().lower()
    return PersonaConfig(
        inject_enabled=as_bool(cfg.get("inject_enabled"), True),
        inject_mode="replace" if mode == "replace" else "append",
        default_persona=default_id,
        slot_overrides=parse_slot_overrides(cfg.get("persona_slot_overrides")),
        edge_level=normalize_edge_level(cfg.get("persona_edge_level", DEFAULT_EDGE_LEVEL)),
        edge_overrides=parse_edge_overrides(cfg.get("persona_edge_overrides")),
        gate_mode=gate_mode if gate_mode in VALID_MODES else "rewrite",
        gate_max_rounds=as_int(cfg.get("gate_max_rounds"), 1, 1, 3),
        model_uuid=str(cfg.get("model_uuid") or "").strip(),
        rewrite_timeout_s=as_float(cfg.get("rewrite_timeout_s"), 30.0, 5.0, 120.0),
        attach_images_enabled=as_bool(cfg.get("attach_images_enabled"), True),
        attach_max_images=as_int(cfg.get("attach_max_images"), 2, 0, 4),
        caps_items=parse_caps(cfg.get("persona_caps_items")),
    )
