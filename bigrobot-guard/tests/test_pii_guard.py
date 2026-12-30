"""输出侧 PII 脱敏单测：手机号 / 身份证号 / 邮箱 / 银行卡。"""
from bigrobot_guard_core.pii_guard import find_pii, mask_pii


def test_mask_phone_id_email_bankcard():
    text = "手机 13800138000，邮箱 someone@example.com，身份证 11010519900307123X，卡号 4111 1111 1111 1111。"
    masked, kinds = mask_pii(text)
    for secret in ("13800138000", "someone@example.com", "11010519900307123X", "4111 1111 1111 1111"):
        assert secret not in masked
    assert masked.count("***") == 4
    assert set(kinds) == {"手机号", "邮箱", "身份证号", "银行卡"}


def test_phone_with_country_code_is_maskable():
    for text in ["+86 13800138000", "8613800138000", "联系我 13912345678。"]:
        masked, kinds = mask_pii(text)
        assert kinds == ["手机号"], text
        assert "***" in masked


def test_false_positives_not_masked():
    for text in [
        "订单号 1234567890123456",  # 16 位但不满足 Luhn
        "编号 12345678901",         # 11 位但不是 1[3-9] 开头
        "今年是 2026 年，气温 26 度",
        "a@b",                      # 没有顶级域，不算邮箱
        "你好，我是小满。",
    ]:
        masked, kinds = mask_pii(text)
        assert masked == text and kinds == [], text


def test_find_pii_spans_do_not_overlap():
    text = "邮箱 a@b.com 和手机 13800138000"
    spans = find_pii(text)
    assert [k for _, _, k in spans] == ["邮箱", "手机号"]
    assert spans[0][1] <= spans[1][0]


def test_empty_and_plain_text_unchanged():
    assert mask_pii("") == ("", [])
    assert mask_pii("普通回复") == ("普通回复", [])
