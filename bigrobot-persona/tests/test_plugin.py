"""插件核心逻辑测试（通用模板版）。"""
from __future__ import annotations

import json

import asyncio

from langbot_plugin.api.entities.builtin.provider.message import Message

from main import BigRobotPersonaPlugin, PERSONA_END, PERSONA_MARKER

DEFAULT_CFG = {
    "inject_enabled": True,
    "inject_mode": "append",
    "default_persona": "demo",
    "gate_mode": "rewrite",
    "model_uuid": "model-uuid-1",
    "rewrite_timeout_s": 30.0,
    "persona_caps_items": "",
}


class FakeHost:
    def __init__(self):
        self.storage: dict[str, bytes] = {}
        self.fail_storage = False
        self.models = ["model-uuid-1"]
        self.llm_replies: list[str] = []
        self.llm_calls: list[dict] = []

    def attach(self, plugin):
        host = self

        async def get_plugin_storage(key):
            return host.storage.get(key)

        async def set_plugin_storage(key, value):
            if host.fail_storage:
                raise RuntimeError("permission denied")
            host.storage[key] = value

        async def get_llm_models():
            return host.models

        async def invoke_llm(uuid, messages, **kw):
            host.llm_calls.append({"uuid": uuid, "messages": messages, "kw": kw})
            text = host.llm_replies.pop(0) if host.llm_replies else ""
            return Message(role="assistant", content=text)

        plugin.get_plugin_storage = get_plugin_storage
        plugin.set_plugin_storage = set_plugin_storage
        plugin.get_llm_models = get_llm_models
        plugin.invoke_llm = invoke_llm


def _make(cfg=None, host=None):
    host = host or FakeHost()
    plugin = BigRobotPersonaPlugin()
    plugin._legacy_config = {**DEFAULT_CFG, **(cfg or {})}
    plugin.sync_config()
    host.attach(plugin)
    return plugin, host


def test_initial_cards_and_defaults():
    plugin, _ = _make()
    assert len(plugin.cards) == 21
    assert plugin.global_persona_id() == "demo"
    assert plugin.current_card().id == "demo"
    assert plugin.gate_mode == "rewrite" and plugin.inject_mode == "append"


def test_bad_config_falls_back_safely():
    plugin, _ = _make({"inject_mode": "wat", "default_persona": "ghost",
                       "gate_mode": "nonsense", "rewrite_timeout_s": 999,
                       "persona_caps_items": "{bad json"})
    plugin.sync_config()
    assert plugin.inject_mode == "append" and plugin.default_persona == "demo"
    assert plugin.gate_mode == "rewrite" and plugin.rewrite_timeout_s == 120.0
    assert plugin.caps_items == {}


def test_inject_append_replace_and_skip_duplicate():
    plugin, _ = _make()
    msgs = [Message(role="system", content="基础系统提示。"), Message(role="user", content="在吗")]
    assert plugin.inject_into_messages(msgs, "group_1") is True
    content = msgs[0].content
    assert content.startswith("基础系统提示。") and PERSONA_MARKER in content and PERSONA_END in content
    assert "你是「小满」。" in content
    assert plugin.inject_into_messages(msgs, "group_1") is False
    assert msgs[0].content.count(PERSONA_MARKER) == 1

    plugin2, _ = _make({"inject_mode": "replace"})
    msgs2 = [Message(role="system", content="旧提示"), Message(role="user", content="hi")]
    assert plugin2.inject_into_messages(msgs2) is True
    assert msgs2[0].content.startswith("你是「小满」。") and "旧提示" not in msgs2[0].content


def test_global_and_chat_persona_switch_and_state_roundtrip():
    plugin, host = _make()
    plugin.set_global_persona("zero")
    assert plugin.current_card().id == "zero"
    plugin.set_chat_persona("group_1", "tech")
    assert plugin.current_card("group_1").id == "tech"
    asyncio.run(plugin.persist(force=True))
    plugin2, host2 = _make(host=host)
    asyncio.run(plugin2.ensure_ready())
    assert plugin2.global_persona_id() == "zero"
    assert plugin2.current_card("group_1").id == "tech"


def test_gate_audit_keeps_original_and_rewrite_improves():
    plugin, host = _make({"gate_mode": "audit"})
    bad = "作为AI助手，很高兴为您服务。"
    res = asyncio.run(plugin.gate_reply(bad, "在吗", "group_1"))
    assert res["changed"] is False and res["text"] == bad

    plugin2, host2 = _make({"gate_mode": "rewrite"})
    host2.llm_replies = ["这题我熟，直接说重点。"]
    res2 = asyncio.run(plugin2.gate_reply(bad, "在吗", "group_1"))
    assert res2["changed"] is True and "AI" not in res2["text"]
    assert plugin2.stats["rewritten"] == 1


def test_gate_clean_reply_is_untouched():
    plugin, _ = _make({"gate_mode": "rewrite"})
    good = "这题我熟，先把报错贴全，我看看是哪一行。"
    res = asyncio.run(plugin.gate_reply(good, "报错了", "group_1"))
    assert res["changed"] is False and res["text"] == good


def test_status_and_commands_formatting():
    plugin, _ = _make()
    st = plugin.status_text()
    assert "角色人设与质量闸门" in st and "小满" in st and "demo" in st
    lst = plugin.format_list()
    assert "小满" in lst and "零" in lst
    assert "小满" in plugin.format_persona("demo")
    assert "体检结果" in plugin.check_text("作为AI助手，很高兴为您服务。")


def test_slot_overrides_from_config_and_fallback():
    cfg = {"default_persona": "ah-q",
           "persona_slot_overrides": json.dumps({"ah-q": {"preferred_symbol": "测试品牌甲",
                                                           "rival_symbol": "测试品牌乙"}})}
    plugin, _ = _make(cfg)
    assert plugin.default_persona == "ah-q"
    text = plugin.card_text(plugin.cards["ah-q"])
    assert "测试品牌甲" in text and "测试品牌乙" in text
    assert "{{" not in text
    bad, _ = _make({"persona_slot_overrides": "{bad json"})
    assert bad.slot_overrides == {}


def test_edge_level_config_override_and_clamp():
    plugin, _ = _make({"default_persona": "ah-q", "persona_edge_level": 2})
    text = plugin.card_text(plugin.cards["ah-q"])
    assert "【表达尺度：毒舌】" in text
    assert "【不许做的事】" in text
    assert "不碰现实政治" in text

    plugin2, _ = _make({"default_persona": "ah-q", "persona_edge_level": 0,
                        "persona_edge_overrides": json.dumps({"ah-q": 3, "belikov": 99})})
    assert plugin2.edge_level == 0
    assert plugin2.edge_level_for(plugin2.cards["ah-q"]) == 3
    assert plugin2.edge_level_for(plugin2.cards["belikov"]) == 3
    assert "【表达尺度：尖锐（合规上限）】" in plugin2.card_text(plugin2.cards["ah-q"])
    assert "【表达尺度：收敛】" in plugin2.card_text(plugin2.cards["demo"])

    bad, _ = _make({"persona_edge_level": "oops", "persona_edge_overrides": "{bad json"})
    assert bad.edge_level == 1 and bad.edge_overrides == {}


def test_gate_max_rounds_clamps_and_multi_round_until_clean():
    plugin, _ = _make({"gate_max_rounds": 99})
    assert plugin.gate_max_rounds == 3
    plugin2, _ = _make({"gate_max_rounds": 0})
    assert plugin2.gate_max_rounds == 1
    plugin3, _ = _make({"gate_max_rounds": "bad"})
    assert plugin3.gate_max_rounds == 1


def test_gate_rewrites_multiple_rounds_until_issues_clear():
    plugin, host = _make({"gate_mode": "rewrite", "gate_max_rounds": 3})
    high = lambda code: {"code": code, "severity": "high", "detail": "x"}

    def fake_audit(text, query="", skey=None, channel="qq_group"):
        if text == "坏原文":
            return [high("ai_self")], []
        if text == "第一版":
            return [high("model_leak")], []
        return [], []

    plugin.audit_reply = fake_audit
    scores = {"坏原文": 0.1, "第一版": 0.5, "第二版": 0.9, "第三版": 0.95}
    plugin._score_with_guard = lambda text, *a: scores.get(text, 0.0)
    host.llm_replies = ["第一版", "第二版", "第三版"]
    res = asyncio.run(plugin.gate_reply("坏原文", "在吗", "group_1"))
    assert res["changed"] is True and res["text"] == "第二版" and res["action"] == "rewrite"
    assert res["rounds"] == 2
    assert len(host.llm_calls) == 2  # 第二轮清干净后提前停止，不再调第三轮
    assert plugin.stats["rewritten"] == 1

    # 第一轮就清干净：只跑 1 轮，不浪费调用
    plugin4, host4 = _make({"gate_mode": "rewrite", "gate_max_rounds": 3})
    plugin4.audit_reply = lambda text, *a, **k: (([high("ai_self")], []) if text == "坏原文" else ([], []))
    plugin4._score_with_guard = lambda text, *a: 0.1 if text == "坏原文" else 0.8
    host4.llm_replies = ["干净版", "不该被调用"]
    res4 = asyncio.run(plugin4.gate_reply("坏原文", "在吗", "group_1"))
    assert res4["text"] == "干净版" and res4["rounds"] == 1
    assert len(host4.llm_calls) == 1


def test_non_finite_edge_level_config_is_clamped_not_crashing():
    plugin, _ = _make({
        "persona_edge_level": float("inf"),
        "persona_edge_overrides": json.dumps({"ah-q": float("inf"), "belikov": float("nan"), "zero": 3}),
    })
    assert plugin.edge_level == 1
    assert plugin.edge_overrides["ah-q"] == 1
    assert plugin.edge_overrides["belikov"] == 1
    assert plugin.edge_overrides["zero"] == 3
    assert "角色人设" in plugin.status_text()


def test_load_state_sanitizes_corrupt_recent_and_stats():
    from main import STATE_KEY

    plugin, host = _make()
    host.storage[STATE_KEY] = json.dumps({
        "version": 1,
        "stats": {"checked": True, "high": 4, "rewritten": "9"},
        "recent": [
            {"t": "昨天", "action": "audit", "codes": 123, "before": 99},
            {"t": 1700000000, "action": "audit", "codes": ["ai_self"], "before": "一句坏话", "after": 5},
            "不是对象",
        ],
    }).encode("utf-8")
    asyncio.run(plugin.ensure_ready())
    assert plugin.stats["checked"] == 0 and plugin.stats["high"] == 4 and plugin.stats["rewritten"] == 0
    text = plugin.status_text()
    assert "一句坏话" in text and "ai_self" in text
