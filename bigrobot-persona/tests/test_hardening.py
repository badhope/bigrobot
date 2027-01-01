"""第 19 轮加固回归：状态清洗、图片 data URL、质检评分、能力边界与角色卡字段。"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from main import STATE_KEY
from bigrobot_persona_core import media, persona_caps, quality
from bigrobot_persona_core.character import load_card
from bigrobot_persona_core.config import parse_slot_overrides

from tests.test_plugin import _make


def test_load_state_caps_overrides_and_handles_huge_timestamps_and_stats():
    plugin, host = _make()
    overrides = {f"g{i}": "tech" for i in range(600)}
    overrides["k" * 201] = "zero"
    overrides["empty"] = ""
    recent = [
        {"t": 10 ** 400, "action": "audit", "codes": ["x"]},
        {"t": True, "action": "audit"},
        {"t": float("inf"), "action": "audit"},
    ] + [{"t": 1700000000 + i, "action": "audit"} for i in range(1, 30)] + [
        {"t": 1700000000 + 30, "action": "audit", "codes": [f"c{i}" for i in range(30)]},
    ]
    host.storage[STATE_KEY] = json.dumps({
        "version": 1, "persona_id": "ghost", "chat_overrides": overrides,
        "stats": {"checked": -3, "high": True, "rewritten": 7},
        "recent": recent,
    }).encode("utf-8")
    asyncio.run(plugin.ensure_ready())
    assert plugin.persona_id == "ghost" or plugin.global_persona_id() == "demo"
    assert len(plugin.chat_overrides) == 500
    assert "g599" in plugin.chat_overrides and "g0" not in plugin.chat_overrides
    assert ("k" * 201) not in plugin.chat_overrides
    assert plugin.stats["checked"] == 0 and plugin.stats["high"] == 0 and plugin.stats["rewritten"] == 7
    assert len(plugin.recent) == 20
    assert all(r["t"] < 4102444800 for r in plugin.recent)
    newest = list(plugin.recent)[-1]
    assert newest["t"] == 1700000000 + 30
    codes = [r for r in plugin.recent if r["codes"]]
    assert codes and len(codes[0]["codes"]) == 20


def test_media_collect_images_rejects_empty_and_non_base64_data_urls():
    def img(raw):
        return SimpleNamespace(type="Image", base64=raw)

    chain = [
        img(""), img("   "), img("base64://"), img("base64://   "),
        img("data:image/svg+xml;charset=utf-8,<svg></svg>"),
        img("data:image/png;base64,   "),
        img("data:image/png;base64,QUJD"),
    ]
    images = media.collect_images(chain)
    assert [im["data"] for im in images] == ["data:image/png;base64,QUJD"]


def test_quality_judge_handles_bool_infinity_strings_and_truncates_fields():
    async def fake_return(raw):
        async def llm(_prompt):
            return raw
        return await quality.judge("回复", "问题", llm=llm)

    res = asyncio.run(fake_return('{"A": true, "B": Infinity, "C": "5", "D": null, "worst": "' + "w" * 30 + '", "reason": "' + "r" * 80 + '"}'))
    assert res["ok"] is True
    assert res["A"] == 3 and res["B"] == 3 and res["C"] == 5 and res["D"] == 3
    assert len(res["worst"]) == 10 and len(res["reason"]) == 40

    bad = asyncio.run(fake_return("完全不是 JSON"))
    assert bad["ok"] is False and bad["error"] == "bad json"
    res2 = asyncio.run(fake_return('{"A": 1e400, "B": 2, "C": 3, "D": 4}'))
    assert res2["ok"] is True and res2["A"] == 3


def test_persona_caps_normalize_group_ignores_bad_ids_and_caps_size():
    g = persona_caps._normalize_group({"mode": "allow", "ids": 123})
    assert g == {"mode": "allow", "ids": []}
    assert persona_caps._normalize_group({"mode": "allow", "ids": "abc"})["ids"] == []
    mixed = [True, False, {"x": 1}, ["a"], ("b",), {"c"}, None, "", " tool1 ", "tool1", "t"]
    assert persona_caps._normalize_group({"mode": "allow", "ids": mixed})["ids"] == ["tool1", "t"]
    many = [f"id{i}" for i in range(300)]
    assert len(persona_caps._normalize_group({"mode": "allow", "ids": many})["ids"]) == 200


def test_parse_slot_overrides_rejects_bool_nan_and_truncates():
    raw = json.dumps({
        "demo": {
            "ok": "text", "num": 12, "flt": 1.5, "b": True, "nan": float("nan"),
            "inf": float("inf"), "k" * 100: "v" * 500,
        },
        "  ": {"x": "y"},
        "tech": "not-a-dict",
        "zero": {"z": None},
    })
    out = parse_slot_overrides(raw)
    assert set(out) == {"demo"}
    demo = out["demo"]
    assert "ok" in demo and demo["num"] == "12" and demo["flt"] == "1.5"
    assert "b" not in demo and "nan" not in demo and "inf" not in demo
    truncated = [k for k in demo if k.startswith("kkk")]
    assert truncated and len(truncated[0]) == 64 and len(demo[truncated[0]]) == 200


def test_load_card_filters_bool_nan_slots_and_non_string_edge_levels(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({
        "id": "c", "name": "卡",
        "slots": {"ok": "值", "int": 3, "flag": True, "nan": float("nan"), "inf": float("inf"), "obj": {}},
        "edge_levels": {"0": " 零级 ", "1": True, "2": None, "3": 5, "9": "坏", "x": "bad"},
    }, ensure_ascii=False), encoding="utf-8")
    card = load_card(p)
    assert card.slots == {"ok": "值", "int": "3"}
    assert card.edge_levels == {"0": "零级"}
