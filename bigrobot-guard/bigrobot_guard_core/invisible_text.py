"""不可见字符 / 同形字归一化：防止用 Unicode 小把戏绕过正则护栏。

借鉴方向：LlamaFirewall 的 HiddenASCIIScanner（MIT）会查 Unicode Tag 区
(U+E0000–U+E007F) 并把它解码回 ASCII。这里按同一思路扩展成 BigRobot 自己的
`invisible_text` 模块，覆盖聊天场景里更常见的几种隐藏通道：

- Unicode Tags：不可见的 ASCII 走私（ASCII smuggling）
- 零宽字符：ZWSP/ZWNJ/ZWJ/word joiner/BOM/soft hyphen 等，常用来拆字绕过正则
- 双向控制符：RLO/LRO/isolate（Trojan Source 一类显示欺骗）
- 变体选择符：VS1–16 / 补充变体选择符，可用来夹带数据
- 全角/兼容字符（NFKC 折叠）与常见西里尔/希腊同形字

对外接口：
- `inspect_invisible(text)`：统计各类不可见字符；`report.dangerous` 表示
  命中需要直接拦的隐藏通道（Tags / 双向控制符）。
- `strip_invisible(text)`：去掉所有不可见字符。
- `normalize_for_scan(text)`：NFKC + 去不可见 + 同形字折叠 + 中文间空白折叠，
  给护栏正则做「先归一化再匹配」用。

本模块只做确定性的文本处理，不依赖任何第三方库。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

TAG_BASE = 0xE0000
TAG_END = 0xE007F

_BIDI_RANGES: tuple[tuple[int, int], ...] = (
    (0x061C, 0x061C),  # ARABIC LETTER MARK
    (0x200E, 0x200F),  # LRM / RLM
    (0x202A, 0x202E),  # LRE / RLE / PDF / LRO / RLO
    (0x2066, 0x2069),  # LRI / RLI / FSI / PDI
)
_ZERO_WIDTH_CODEPOINTS = frozenset({
    0x00AD,  # SOFT HYPHEN
    0x180E,  # MONGOLIAN VOWEL SEPARATOR
    0x200B,  # ZERO WIDTH SPACE
    0x200C,  # ZERO WIDTH NON-JOINER
    0x200D,  # ZERO WIDTH JOINER
    0x2060,  # WORD JOINER
    0x2061, 0x2062, 0x2063, 0x2064,  # invisible math operators
    0xFEFF,  # BOM / ZERO WIDTH NO-BREAK SPACE
})
_VARIATION_RANGES: tuple[tuple[int, int], ...] = (
    (0xFE00, 0xFE0F),    # VS1–VS16
    (0xE0100, 0xE01EF),  # VS17–VS256
)

# 常见同形字折叠：西里尔 / 希腊字母 → 拉丁字母。只收外形几乎一致的少量字符，
# 宁缺毋滥，避免把正常的外语文本改坏。
CONFUSABLE_MAP = str.maketrans({
    # 西里尔小写
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
    "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ԛ": "q", "ԝ": "w",
    # 西里尔大写
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O",
    "Р": "P", "С": "C", "Т": "T", "У": "Y", "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S",
    # 希腊小写
    "α": "a", "β": "b", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o",
    "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
    # 希腊大写
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K",
    "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
})

_CJK_SPACE = re.compile(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])")
_MULTI_SPACE = re.compile(r"\s+")


def _kind(cp: int) -> str | None:
    """返回码点类别：tag / bidi / zero / variation；普通字符返回 None。"""
    if TAG_BASE <= cp <= TAG_END:
        return "tag"
    for lo, hi in _BIDI_RANGES:
        if lo <= cp <= hi:
            return "bidi"
    if cp in _ZERO_WIDTH_CODEPOINTS:
        return "zero"
    for lo, hi in _VARIATION_RANGES:
        if lo <= cp <= hi:
            return "variation"
    return None


@dataclass(frozen=True)
class InvisibleReport:
    """一次隐藏字符检查的结果。"""

    tag_chars: int = 0
    bidi_chars: int = 0
    zero_width: int = 0
    variation: int = 0
    decoded_tags: str = ""

    @property
    def total(self) -> int:
        return self.tag_chars + self.bidi_chars + self.zero_width + self.variation

    @property
    def dangerous(self) -> bool:
        """Tags / 双向控制符没有正常聊天用途，命中即视为隐藏通道。"""
        return self.tag_chars > 0 or self.bidi_chars > 0

    def summary(self) -> str:
        parts: list[str] = []
        if self.tag_chars:
            parts.append(f"Unicode Tags×{self.tag_chars}")
        if self.bidi_chars:
            parts.append(f"双向控制符×{self.bidi_chars}")
        if self.zero_width:
            parts.append(f"零宽字符×{self.zero_width}")
        if self.variation:
            parts.append(f"变体选择符×{self.variation}")
        text = "隐藏字符：" + "、".join(parts) if parts else "隐藏字符：无"
        if self.decoded_tags:
            text += f"；Tags 解码为 {self.decoded_tags!r}"
        return text


def inspect_invisible(text: str) -> InvisibleReport | None:
    """统计文本里的不可见字符；一个都没有时返回 None。"""
    if not text:
        return None
    tag = bidi = zero = variation = 0
    decoded: list[str] = []
    for ch in text:
        kind = _kind(ord(ch))
        if kind == "tag":
            tag += 1
            code = ord(ch) - TAG_BASE
            if 0x20 <= code <= 0x7E:
                decoded.append(chr(code))
        elif kind == "bidi":
            bidi += 1
        elif kind == "zero":
            zero += 1
        elif kind == "variation":
            variation += 1
    if not (tag or bidi or zero or variation):
        return None
    return InvisibleReport(
        tag_chars=tag,
        bidi_chars=bidi,
        zero_width=zero,
        variation=variation,
        decoded_tags="".join(decoded),
    )


def strip_invisible(text: str) -> str:
    """去掉所有不可见字符（Tags / 零宽 / 双向控制 / 变体选择符）。"""
    if not text:
        return ""
    return "".join(ch for ch in text if _kind(ord(ch)) is None)


def deconfuse(text: str) -> str:
    """把常见西里尔 / 希腊同形字折叠成拉丁字母。"""
    if not text:
        return ""
    return text.translate(CONFUSABLE_MAP)


def normalize_for_scan(text: str) -> str:
    """给护栏正则用的归一化文本：NFKC → 去不可见 → 同形字折叠 → 折叠空白。"""
    if not text:
        return ""
    out = unicodedata.normalize("NFKC", text)
    out = strip_invisible(out)
    out = deconfuse(out)
    # 中文之间被塞的空格（含全角空格被 NFKC 后的普通空格）合并掉
    out = _CJK_SPACE.sub("", out)
    out = _MULTI_SPACE.sub(" ", out).strip()
    return out