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
    assert len(cards) == 16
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
    assert len(presets) == 16
    assert personas.default().id == "demo"
    assert personas.get("demo").name == "小满"
    assert personas.get("nope") is None
    pub = personas.list_public()
    assert pub["default_id"] == "demo"
    assert all(p["persona"].startswith("你是「") for p in pub["presets"])
