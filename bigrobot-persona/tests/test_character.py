"""角色卡加载、渲染与预设单测（通用示例）。"""
from __future__ import annotations

import json
from pathlib import Path

from bigrobot_persona_core import personas
from bigrobot_persona_core.character import (
    CHARACTER_DIR,
    card_for_persona,
    load_all,
    load_card,
    render_for,
)


def test_all_cards_load_and_render_base_sections():
    cards = load_all()
    assert len(cards) == 21
    assert {"demo", "zero", "tech", "analyst"} <= set(cards)
    for cid, card in cards.items():
        text = card.render()
        assert text.startswith(f"你是「{card.name}」。"), cid
        assert "【设定事实】" in text
        assert "【说话方式】" in text
        assert "【不许做的事】" in text
        assert "【资料没有的事】" in text
        assert "【参考语气】" in text
        assert len(text) > 800, cid


def test_demo_card_is_neutral_template_example():
    card = load_all()["demo"]
    text = card.render()
    assert "小满" in text and "群聊" in text
    assert "【场景反应手册】" in text and "【专业底稿】" in text
    assert card.version >= 1 and card.temperature <= 0.9


def test_render_is_cached_and_stable():
    card = load_all()["demo"]
    first = card.render()
    second = card.render()
    assert first is second


def test_render_for_and_card_for_persona():
    text = render_for("zero")
    assert text.startswith("你是「零」。")
    assert card_for_persona(text).id == "zero"
    assert card_for_persona(text + "微调") is None
    assert render_for("nope") == ""


def test_bad_card_files_are_skipped(tmp_path: Path):
    (tmp_path / "good.json").write_text(json.dumps({"id": "good", "name": "好"}), encoding="utf-8")
    (tmp_path / "bad.json").write_text("{oops", encoding="utf-8")
    (tmp_path / "notcard.json").write_text(json.dumps({"x": 1}), encoding="utf-8")
    cards = load_all(tmp_path)
    assert set(cards) == {"good"}
    assert load_card(tmp_path / "good.json").id == "good"


def test_personas_presets_and_default():
    presets = personas.all_presets()
    assert len(presets) == 21
    assert personas.default().id == "demo"
    assert personas.get("demo").name == "小满"
    assert personas.get("nope") is None
    pub = personas.list_public()
    assert pub["default_id"] == "demo"
    assert all(p["persona"].startswith("你是「") for p in pub["presets"])


def test_literary_cards_use_neutral_slots_and_boundaries():
    cards = load_all()
    expected = {"ah-q", "kong-yiji", "don-quixote", "ochumelov", "belikov"}
    assert expected <= set(cards)
    for cid in expected:
        card = cards[cid]
        text = card.render()
        assert "{{" not in text and "}}" not in text, cid
        assert card.slots, cid
        assert "不" in card.narrative.get("boundaries", ""), cid
        # Public defaults must not contain real brands or deployment-specific names.
        for bad in ("华为", "腾讯", "苹果", "小米", "美国", "中国"):
            assert bad not in text, (cid, bad)
    assert cards["ah-q"].render() is cards["ah-q"].render()


def test_card_slot_overrides_are_per_render_and_not_cached_globally(tmp_path: Path):
    raw = json.loads((CHARACTER_DIR / "ah-q.json").read_text(encoding="utf-8"))
    raw["id"] = "ah-q-test"
    raw["slots"]["preferred_symbol"] = "默认符号"
    (tmp_path / "ah-q-test.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    card = load_card(tmp_path / "ah-q-test.json")
    assert "默认符号" in card.render()
    custom = card.render({"preferred_symbol": "私有品牌甲", "rival_symbol": "私有品牌乙"})
    assert "私有品牌甲" in custom and "私有品牌乙" in custom
    assert "私有品牌甲" not in card.render()
    unknown = card.render({"preferred_symbol": "X", "not_a_slot": "ignored"})
    assert "X" in unknown


def test_edge_level_only_changes_sharpness_and_never_drops_redlines():
    card = load_all()["ah-q"]
    assert "表达尺度" not in card.render()
    calm = card.render(edge_level=0)
    normal = card.render(edge_level=1)
    sharp = card.render(edge_level=3)
    assert "【表达尺度：收敛】" in calm
    assert "【表达尺度：正常】" in normal
    assert "【表达尺度：尖锐（合规上限）】" in sharp
    for text in (calm, normal, sharp):
        assert "【不许做的事】" in text
        assert "不碰现实政治" in text
        assert "{{" not in text and "}}" not in text
    assert "禁止脏话" in sharp and "人身攻击" in sharp and "平台审核" in sharp
    assert "靠" in sharp and "好家伙" in sharp
    assert "口语感叹词" not in calm and "口语感叹词" not in normal
    assert card.render(edge_level=99) == sharp
    assert card.render(edge_level=-5) == calm


def test_normalize_edge_level_handles_non_finite_and_bool():
    from bigrobot_persona_core.character import normalize_edge_level

    assert normalize_edge_level(float("inf")) == 1
    assert normalize_edge_level(float("-inf")) == 1
    assert normalize_edge_level(float("nan")) == 1
    assert normalize_edge_level("Infinity") == 1
    assert normalize_edge_level("nan") == 1
    assert normalize_edge_level(True) == 1
    assert normalize_edge_level(None) == 1
    assert normalize_edge_level("3") == 3
    assert normalize_edge_level(2.9) == 2


def test_load_card_filters_malformed_sections_and_non_finite_numbers(tmp_path: Path):
    p = tmp_path / "weird.json"
    p.write_text(json.dumps({
        "id": "weird", "name": "怪卡",
        "fields": ["bad"], "narrative": "bad",
        "lore": ["不是对象", {"when": "某天", "what": "保留这条"}, 3],
        "knowledge": {"not": "list"}, "playbook": None,
        "taboos": ["不许", 3, {"x": 1}], "voice_samples": "单条语料",
        "catchphrases": ["口头禅", None],
        "catchphrase_period": 1e999, "temperature": 1e999, "version": 1e999,
        "slots": {"a": "可覆盖", "b": {"nested": 1}}, "edge_levels": {"0": "line", "9": "bad"},
    }, ensure_ascii=False), encoding="utf-8")
    card = load_card(p)
    assert card.lore == ({"when": "某天", "what": "保留这条"},)
    assert card.taboos == ("不许",) and card.catchphrases == ("口头禅",)
    assert card.temperature == 0.8 and card.version == 1
    assert card.catchphrase_period == 0
    assert card.slots == {"a": "可覆盖"} and card.edge_levels == {"0": "line"}
    assert "保留这条" in card.render()

    # 单张坏卡（含 Int 溢出值）不能让 load_all 整体崩
    (tmp_path / "inf.json").write_text('{"id":"inf","name":"坏","catchphrase_period":1e999}', encoding="utf-8")
    cards = load_all(tmp_path)
    assert {"weird", "inf"} <= set(cards)
    assert cards["inf"].catchphrase_period == 0
