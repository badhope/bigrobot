"""输出质量规则单测（通用版，不绑定具体角色）。"""
from __future__ import annotations

import asyncio

from bigrobot_persona_core import quality


def _codes(text, query="", persona=""):
    return {i["code"] for i in quality.critique(text, query, persona=persona)}


def test_empty_and_ai_self():
    assert "empty" in _codes("")
    assert "ai_self" in _codes("作为AI助手，很高兴为您服务。")
    assert "ai_self" in _codes("我只是个程序，不是真人。")


def test_service_tone_and_filter_leak():
    assert "service_tone" in _codes("感谢您的咨询，希望对您有帮助。")
    assert "filter_leak" in _codes("The request was rejected because it was considered high risk")


def test_markdown_emoji_length_and_hollow_rules():
    assert "markdown" in _codes("**重点** 和 `x`")
    assert "emoji" in _codes("笑死😂")
    assert "chat_too_long" in _codes("这是一段很长的话。" * 20)
    assert "marker_only" in _codes("[表情包:大笑]")
    assert "truncated" in _codes("这句话说到一半，")
    assert "echo_question" in _codes("今天天气怎么样？", "今天天气怎么样？")


def test_medical_crisis_and_tragedy_rules():
    assert "medical_prescribe" in _codes("吃阿司匹林，每次两片。")
    assert "crisis_steps" in _codes("1. 先冷静\n2. 再想想", "我不想活了")
    assert "real_tragedy_joke" in _codes("这个事故真搞笑", "讲个笑话")


def test_identity_anchor_check():
    persona = "你是「小满」。\n【说话方式】\n群聊搭子。"
    assert "identity_missing" in _codes("我就是个路人。", "你是谁？", persona)
    assert "identity_missing" not in _codes("我是小满，群聊搭子。", "你是谁？", persona)


def test_task_query_allows_structured_answer():
    assert quality.is_task_query("帮我写一个 Python 排序脚本")
    assert not quality.is_task_query("在吗")
    issues = quality.critique("1. 打开设置\n2. 点击保存", "怎么配置这个插件")
    assert "markdown" not in {i["code"] for i in issues}


def test_rewrite_and_regenerate_with_fake_llm():
    async def llm(prompt):
        assert "角色" in prompt or "重说" in prompt or "改写" in prompt
        return "小满：这题我熟，按这个步骤来。"

    issues = quality.critique("作为AI助手，很高兴为您服务。")
    out = asyncio.run(quality.rewrite("作为AI助手，很高兴为您服务。", issues, query="怎么弄", persona="你是「小满」。", llm=llm))
    assert out and "AI" not in out
    regen = asyncio.run(quality.regenerate_answer("今天吃啥", "你是「小满」。", bad_text="稳了", llm=llm))
    assert regen


def test_filter_retry_helpers():
    assert quality.is_filter_leak_text("request was rejected, considered high risk")
    assert quality.filter_retry_exhausted_fallback() in quality.filter_retry_exhausted_variants()
    prompt = quality.filter_retry_prompt("在吗", "你是「小满」。", "bad")
    assert "小满" in prompt and "风控" in prompt
