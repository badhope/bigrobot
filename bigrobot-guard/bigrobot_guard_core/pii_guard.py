"""输出侧 PII 脱敏：把回复里的手机号 / 身份证号 / 邮箱 / 银行卡换成 ***。

借鉴 NeMo Guardrails 的 `sensitive_data_detection`（Presidio + masking strategy）与
LlamaFirewall RegexScanner 的 PII 正则思路；这里不引第三方 NLP 依赖，用确定性正则 +
Luhn 校验，按「邮箱 → 身份证号 → 手机号 → 银行卡」优先级匹配，重叠片段先命中者优先。

只遮住命中片段（而不是整条换兜底话术），尽量不影响正常回复。
"""
from __future__ import annotations

import re

MASK = "***"

_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
)
# 18 位大陆居民身份证：6 位地区 + 出生日期 + 3 位顺序码 + 校验位（数字或 X）
_ID_RE = re.compile(
    r"(?<![0-9A-Za-z])"
    r"[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]"
    r"(?![0-9A-Za-z])"
)
# 大陆手机号，允许 +86 / 86 前缀
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
# 16–19 位银行卡（允许 4 位一组的空格/连字符），命中后还要过 Luhn 校验
_BANK_RE = re.compile(r"(?<!\d)\d{4}(?:[ -]?\d{4}){3}(?:[ -]?\d{1,3})?(?!\d)")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def find_pii(text: str) -> list[tuple[int, int, str]]:
    """返回不重叠的 PII 片段 (start, end, 类型名)，按位置排序。"""
    if not text:
        return []
    spans: list[tuple[int, int, str]] = []

    def _free(s: int, e: int) -> bool:
        return all(e <= s0 or s >= e0 for s0, e0, _ in spans)

    def _add(regex: re.Pattern, kind: str, check=None) -> None:
        for m in regex.finditer(text):
            s, e = m.span()
            if not _free(s, e):
                continue
            if check is not None and not check(m):
                continue
            spans.append((s, e, kind))

    _add(_EMAIL_RE, "邮箱")
    _add(_ID_RE, "身份证号")
    _add(_PHONE_RE, "手机号")
    _add(_BANK_RE, "银行卡", lambda m: _luhn_ok(re.sub(r"\D", "", m.group(0))))
    spans.sort()
    return spans


def mask_pii(text: str) -> tuple[str, list[str]]:
    """把文本里的 PII 换成 ***；返回 (脱敏后的文本, 命中的类型列表)。"""
    spans = find_pii(text)
    if not spans:
        return text, []
    out: list[str] = []
    last = 0
    kinds: list[str] = []
    for start, end, kind in spans:
        out.append(text[last:start])
        out.append(MASK)
        last = end
        if kind not in kinds:
            kinds.append(kind)
    out.append(text[last:])
    return "".join(out), kinds