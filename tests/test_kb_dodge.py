"""知识库命中却答「不知道」：必须识别出来并按资料重答。"""
from core.quality import _regen_prompt, is_kb_dodge


def test_dodge_detected():
    assert is_kb_dodge("这个数我真没有。跑分说明不了什么，看真体验。")
    assert is_kb_dodge("这个梗我不记得了，查了好多，没找到来源")
    assert not is_kb_dodge("2020年某发布会上说的，全场说了14次")


def test_regen_prompt_carries_facts_and_forbids_dodge():
    p = _regen_prompt("甲公司和乙公司有什么矛盾", "", "这个数我真没有",
                      kb_text="点胶门：2014年乙公司4芯片没点胶，双方高管下场")
    assert "点胶门" in p and "不许再说不知道" in p
