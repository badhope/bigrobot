"""配置模块单测：JSON 覆盖解析、非法值忽略、与 manifest 默认值一致。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from bigrobot_persona_core.config import (
    VALID_MODES,
    as_bool,
    as_float,
    as_int,
    load_config,
    parse_caps,
    parse_edge_overrides,
    parse_slot_overrides,
)


def test_config_module_parses_overrides_and_clamps():
    cfg = load_config({
        "inject_mode": "REPLACE",
        "default_persona": "not-a-card",
        "gate_mode": "bogus",
        "gate_max_rounds": 99,
        "rewrite_timeout_s": "nan",
        "attach_max_images": True,
        "persona_slot_overrides": json.dumps({"demo": {"x": 1, "bad": []}, "skip": "no"}),
        "persona_edge_overrides": json.dumps({"demo": 9, "bad": True, "x": "abc"}),
        "persona_caps_items": json.dumps({"demo": {"tools": {"mode": "allow", "ids": ["a", "", "a"]}}, "bad id!": {}}),
    }, card_ids={"demo"})
    assert cfg.inject_mode == "replace"
    assert cfg.default_persona == "demo"
    assert cfg.gate_mode == "rewrite" and cfg.gate_mode in VALID_MODES
    assert cfg.gate_max_rounds == 3 and cfg.rewrite_timeout_s == 30.0
    assert cfg.attach_max_images == 2
    assert cfg.slot_overrides == {"demo": {"x": "1"}}
    assert cfg.edge_overrides == {"demo": 3, "x": 1}
    assert cfg.caps_items["demo"]["tools"] == {"mode": "allow", "ids": ["a"]}
    assert set(cfg.caps_items) == {"demo"}
    assert parse_slot_overrides("{bad json") == {}
    assert parse_edge_overrides("[]") == {} and parse_caps(None) == {}
    assert as_bool("off", True) is False and as_int(True, 5) == 5 and as_float("inf", 2.0) == 2.0


def test_manifest_config_defaults_match_code():
    root = Path(__file__).resolve().parents[1]
    manifest = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    defaults = {c["name"]: c.get("default") for c in manifest["spec"]["config"]}
    cfg = load_config({}, {"demo"})
    assert defaults == {
        "inject_enabled": cfg.inject_enabled,
        "inject_mode": cfg.inject_mode,
        "default_persona": cfg.default_persona,
        "persona_slot_overrides": "",
        "persona_edge_level": cfg.edge_level,
        "persona_edge_overrides": "",
        "gate_mode": cfg.gate_mode,
        "gate_max_rounds": cfg.gate_max_rounds,
        "model_uuid": cfg.model_uuid,
        "rewrite_timeout_s": cfg.rewrite_timeout_s,
        "attach_images_enabled": cfg.attach_images_enabled,
        "attach_max_images": cfg.attach_max_images,
        "persona_caps_items": "",
    }
