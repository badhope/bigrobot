"""脱敏与序列化助手（移植自 BigRobot `core/redact.py` 的 mask_text / mask_value）。"""
from __future__ import annotations

import re
from typing import Any

_MASK = "***"

_SENSITIVE_KEYS = re.compile(
    r"(api[_-]?key|token|secret|password|passwd|pwd|authorization|cookie|session[_-]?secret|private[_-]?key)",
    re.IGNORECASE,
)

_VALUE_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{10,}", re.IGNORECASE),
    re.compile(r"\b(?=[A-Fa-f0-9]*[0-9])(?=[A-Fa-f0-9]*[A-Fa-f])[A-Fa-f0-9]{32,128}\b"),
]

_MAX_DEPTH = 8
_MAX_VALUE_LEN = 512


def mask_text(text: str) -> str:
    if not text:
        return text
    out = text
    for pat in _VALUE_PATTERNS:
        out = pat.sub(_MASK, out)
    return out


def mask_value(value: Any, depth: int = 0) -> Any:
    """递归打码任意结构；超长字符串截断，防止大对象撑爆审计/回复。"""
    if depth > _MAX_DEPTH:
        return "<too-deep>"
    if isinstance(value, dict):
        result = {}
        for k, v in value.items():
            if isinstance(k, str) and _SENSITIVE_KEYS.search(k):
                result[k] = _MASK if v not in (None, "") else v
            else:
                result[k] = mask_value(v, depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [mask_value(v, depth + 1) for v in list(value)[:20]]
    if isinstance(value, str):
        masked = mask_text(value)
        if len(masked) > _MAX_VALUE_LEN:
            return masked[:_MAX_VALUE_LEN] + f"...(truncated, total {len(masked)})"
        return masked
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return mask_text(str(value))


def strip_null_bytes(value: Any) -> Any:
    """递归去掉字符串值/键里的 U+0000（NUL），其他内容原样保留。

    为什么要在「结构化值」上做、而不是对序列化后的 JSON 文本做替换：
    JSON 文本里的 `\u0000` 可能是源码里字面量六个字符 `backslash-u-0000`，
    对文本做替换会把这类正常内容也吃掉；只处理 Python 字符串本身则不会误伤。
    （插件状态经 JSON 落库，部分存储后端（如 Postgres jsonb）会拒绝真实的 NUL 字符。）
    """
    if isinstance(value, str):
        return value.replace("\x00", "") if "\x00" in value else value
    if isinstance(value, dict):
        return {
            (k.replace("\x00", "") if isinstance(k, str) else k): strip_null_bytes(v)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [strip_null_bytes(v) for v in value]
    return value


def summarize_for_approval(action: str, params: dict, spec_summary: str = "") -> str:
    """给人工确认看的摘要：动作的人话描述 + 关键参数（已打码）。"""
    safe = mask_value(params or {})
    parts = [spec_summary or action]
    for k, v in list(safe.items())[:6]:
        if isinstance(v, str) and len(v) > 80:
            v = v[:80] + "…"
        parts.append(f"{k}={v}")
    return f"{parts[0]}（{', '.join(parts[1:])}）" if len(parts) > 1 else parts[0]


def to_jsonable(value: Any, depth: int = 0) -> Any:
    """把平台 API 返回值（可能是 pydantic 模型 / dataclass）转成可 JSON 化的结构。"""
    if depth > _MAX_DEPTH:
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): to_jsonable(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v, depth + 1) for v in list(value)[:50]]
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return to_jsonable(dump(), depth + 1)
        except Exception:
            pass
    as_dict = getattr(value, "__dict__", None)
    if isinstance(as_dict, dict):
        return {str(k): to_jsonable(v, depth + 1) for k, v in as_dict.items() if not str(k).startswith("_")}
    return str(value)