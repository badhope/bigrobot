"""配置模块单测：类型容错、钳制、额外正则编译，以及与 manifest 默认值一致。"""
from __future__ import annotations

from pathlib import Path

import yaml

from bigrobot_guard_core.config import as_bool, as_float, as_int, load_config, parse_ids


def test_config_module_parses_clamps_and_compiles_patterns():
    cfg = load_config({
        "loop_mute_minutes": 0,
        "burst_max_triggers": "abc",
        "typing_cps": "nan",
        "owner_ids": "10001, 10002；10003",
        "bot_qq_ids": "20001 20002",
        "extra_injection_patterns": "bad[regex\n隐藏\\s*暗号",
        "extra_output_patterns": "泄漏密钥",
        "timeout_fallback_reply": "  ",
        "bloat_max_chars": 5,
        "loop_guard_enabled": "off",
    })
    assert cfg.loop_mute_minutes == 1.0
    assert cfg.burst_max_triggers == 3
    assert cfg.typing_cps == 14.0
    assert cfg.owner_ids == frozenset({"10001", "10002", "10003"})
    assert cfg.bot_qq_ids == frozenset({"20001", "20002"})
    assert cfg.timeout_fallback_reply == "卡了一下，你再说一遍？"
    assert cfg.bloat_max_chars == 200
    assert cfg.loop_guard_enabled is False
    assert len(cfg.extra_injection_patterns) == 1  # 坏正则跳过
    assert cfg.extra_injection_patterns[0].search("隐藏 暗号")
    assert cfg.extra_output_patterns[0].search("这是泄漏密钥")
    assert as_bool(1, False) is True and as_int(True, 7) == 7
    assert as_float("inf", 2.0) == 2.0 and parse_ids(None) == frozenset()


def test_manifest_config_defaults_match_code():
    root = Path(__file__).resolve().parents[1]
    manifest = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    defaults = {c["name"]: c.get("default") for c in manifest["spec"]["config"]}
    cfg = load_config({})
    assert defaults == {
        "loop_guard_enabled": cfg.loop_guard_enabled,
        "loop_mute_minutes": cfg.loop_mute_minutes,
        "owner_ids": "",
        "entry_guard_enabled": cfg.entry_guard_enabled,
        "self_qq_id": cfg.self_qq_id,
        "bot_qq_ids": "",
        "burst_window_s": cfg.burst_window_s,
        "burst_max_triggers": cfg.burst_max_triggers,
        "fast_reply_guard_enabled": cfg.fast_reply_guard_enabled,
        "fast_reply_window_s": cfg.fast_reply_window_s,
        "busy_guard_enabled": cfg.busy_guard_enabled,
        "busy_timeout_s": cfg.busy_timeout_s,
        "busy_cooldown_s": cfg.busy_cooldown_s,
        "timeout_fallback_enabled": cfg.timeout_fallback_enabled,
        "timeout_fallback_s": cfg.timeout_fallback_s,
        "timeout_fallback_reply": cfg.timeout_fallback_reply,
        "pending_notice_enabled": cfg.pending_notice_enabled,
        "humanize_enabled": cfg.humanize_enabled,
        "typing_cps": cfg.typing_cps,
        "delay_cap_s": cfg.delay_cap_s,
        "group_min_gap_s": cfg.group_min_gap_s,
        "group_hourly_cap": cfg.group_hourly_cap,
        "injection_guard_enabled": cfg.injection_guard_enabled,
        "injection_reply": cfg.injection_reply,
        "bloat_guard_enabled": cfg.bloat_guard_enabled,
        "bloat_max_chars": cfg.bloat_max_chars,
        "bloat_min_chars": cfg.bloat_min_chars,
        "bloat_reply": cfg.bloat_reply,
        "sensitive_guard_enabled": cfg.sensitive_guard_enabled,
        "sensitive_reply": cfg.sensitive_reply,
        "filter_leak_reply": cfg.filter_leak_reply,
        "extra_sensitive_patterns": "",
        "output_guard_enabled": cfg.output_guard_enabled,
        "output_guard_reply": cfg.output_guard_reply,
        "pii_guard_enabled": cfg.pii_guard_enabled,
        "extra_injection_patterns": "",
        "extra_output_patterns": "",
    }
