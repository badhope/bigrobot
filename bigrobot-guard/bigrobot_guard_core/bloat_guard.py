"""输入侧上下文膨胀检测（context bloat）：挡住超长 / 低熵 / 刷屏重复的长消息。

思路来自 NeMo Guardrails 的 `context_bloat_detection`：攻击者用填充、超长或重复结构
的消息挤占 token 预算、冲淡 system prompt。我们把它的检查项（max_chars / min_entropy /
max_repetition_ratio / max_run_ratio）按 QQ 群聊场景重写为纯标准库实现：

- 超过 `max_chars` 直接判膨胀（短消息也查）；
- 长度达到 `min_chars` 后才做熵、重复率、单字符连段三项统计（避免短句误伤）；
- 所有阈值都可由插件配置覆盖。
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

DEFAULT_MAX_CHARS = 4000
DEFAULT_MIN_CHARS = 120
DEFAULT_MIN_ENTROPY = 3.5
DEFAULT_MAX_REPETITION_RATIO = 0.4
DEFAULT_NGRAM_SIZE = 3
DEFAULT_MAX_RUN_RATIO = 0.1


@dataclass(frozen=True)
class BloatReport:
    """膨胀检查结果；`reasons` 至少一项。"""

    reasons: tuple[str, ...]

    def summary(self) -> str:
        return "；".join(self.reasons)


def shannon_entropy(text: str) -> float:
    """字符级香农熵（bits/char）。正常中文约 5+，重复填充文会明显偏低。"""
    n = len(text)
    if n == 0:
        return 0.0
    return -sum((c / n) * math.log2(c / n) for c in Counter(text).values())


def repetition_ratio(text: str, n: int = DEFAULT_NGRAM_SIZE) -> float:
    """重复 n-gram 占比：1 - 去重后的 n-gram 数 / 总 n-gram 数。"""
    if len(text) < n or n <= 0:
        return 0.0
    grams = [text[i : i + n] for i in range(len(text) - n + 1)]
    return 1.0 - len(set(grams)) / len(grams)


def longest_run_ratio(text: str) -> float:
    """最长单字符连段占全文的比例（「啊啊啊啊…」「        …」）。"""
    if not text:
        return 0.0
    longest = run = 1
    for prev, cur in zip(text, text[1:], strict=False):
        if cur == prev:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 1
    return longest / len(text)


def inspect_bloat(
    text: str,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    min_chars: int = DEFAULT_MIN_CHARS,
    min_entropy: float = DEFAULT_MIN_ENTROPY,
    max_repetition_ratio: float = DEFAULT_MAX_REPETITION_RATIO,
    ngram_size: int = DEFAULT_NGRAM_SIZE,
    max_run_ratio: float = DEFAULT_MAX_RUN_RATIO,
) -> BloatReport | None:
    """返回膨胀原因；正常文本返回 None。"""
    if not text:
        return None
    reasons: list[str] = []
    length = len(text)
    if max_chars > 0 and length > max_chars:
        reasons.append(f"超长 {length} 字（上限 {max_chars}）")
    if length >= max(1, min_chars):
        entropy = shannon_entropy(text)
        if entropy < min_entropy:
            reasons.append(f"低熵 {entropy:.2f} < {min_entropy:g}")
        ratio = repetition_ratio(text, max(1, ngram_size))
        if ratio > max_repetition_ratio:
            reasons.append(f"重复率 {ratio:.2f} > {max_repetition_ratio:g}")
        run = longest_run_ratio(text)
        if run > max_run_ratio:
            reasons.append(f"单字符连段 {run:.2f} > {max_run_ratio:g}")
    return BloatReport(tuple(reasons)) if reasons else None