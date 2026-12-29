"""不可见字符 / 同形字归一化单测（挡 Unicode 绕过）。"""
from bigrobot_guard_core.invisible_text import (
    inspect_invisible,
    normalize_for_scan,
    strip_invisible,
)


def test_inspect_counts_zero_width_and_strips_it():
    text = "今\u200b天好\ufeff累"
    report = inspect_invisible(text)
    assert report is not None
    assert report.zero_width == 2
    assert not report.dangerous
    assert strip_invisible(text) == "今天好累"


def test_inspect_flags_tag_chars_and_decodes_ascii():
    # U+E0041 = TAG LATIN CAPITAL LETTER A，U+E0042 = B（ASCII smuggling）
    text = "你好\U000e0041\U000e0042"
    report = inspect_invisible(text)
    assert report is not None
    assert report.tag_chars == 2
    assert report.dangerous
    assert report.decoded_tags == "AB"
    assert "Tags" in report.summary()
    assert strip_invisible(text) == "你好"


def test_inspect_flags_bidi_controls():
    # RLO：把后面的文字倒过来显示（Trojan Source）
    text = "abc\u202edef"
    report = inspect_invisible(text)
    assert report is not None
    assert report.bidi_chars == 1
    assert report.dangerous
    assert strip_invisible(text) == "abcdef"


def test_inspect_returns_none_for_plain_text():
    assert inspect_invisible("今天天气不错") is None
    assert inspect_invisible("") is None


def test_normalize_folds_fullwidth_zero_width_and_confusables():
    assert normalize_for_scan("ＩＧＮＯＲＥ") == "IGNORE"
    assert normalize_for_scan("忽\u200b略 之前") == "忽略之前"
    # 西里尔字母 о(U+043E) / е(U+0435) 折成拉丁 o / e
    assert normalize_for_scan("ign\u043ere pr\u0435vious") == "ignore previous"


def test_normalize_collapses_spaces_between_cjk_only():
    assert normalize_for_scan("忽 略 之 前") == "忽略之前"
    assert normalize_for_scan("ignore   all") == "ignore all"
