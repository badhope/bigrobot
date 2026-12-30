"""输入侧上下文膨胀检测单测。"""
from bigrobot_guard_core.bloat_guard import (
    inspect_bloat,
    longest_run_ratio,
    repetition_ratio,
    shannon_entropy,
)


def test_normal_chinese_message_passes():
    text = "今天下午三点开会，记得把上周的报表带上，顺便把客户反馈里提到的两个问题整理一下。" * 2
    assert inspect_bloat(text) is None


def test_too_long_text_is_flagged():
    text = "今天天气不错，我们出去走走。" * 300  # 4500 字 > 默认 4000
    report = inspect_bloat(text)
    assert report is not None
    assert "超长" in report.summary()


def test_repetition_is_flagged():
    text = "abcabc" * 40  # 240 字，重复率高
    report = inspect_bloat(text, min_chars=50)
    assert report is not None
    assert "重复率" in report.summary()
    assert repetition_ratio(text, 3) > 0.4


def test_long_single_char_run_is_flagged():
    text = "哈" * 40 + "今天去吃饭看电影逛街买东西" * 10
    report = inspect_bloat(text, min_chars=50)
    assert report is not None
    assert "单字符连段" in report.summary()
    assert longest_run_ratio(text) > 0.1


def test_low_entropy_is_flagged():
    text = "ab" * 100
    report = inspect_bloat(text, min_chars=50)
    assert report is not None
    assert "低熵" in report.summary()
    assert shannon_entropy(text) < 3.5


def test_short_message_only_checks_max_chars():
    assert inspect_bloat("哈哈哈哈哈哈哈哈哈哈") is None
    report = inspect_bloat("啊" * 30, max_chars=20)
    assert report is not None
    assert "超长" in report.summary()
    assert inspect_bloat("") is None
