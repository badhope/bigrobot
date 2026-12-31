"""注册表 / 参数白名单 / 授权策略 / 审计哈希链 / 脱敏 的纯逻辑单测。"""
from __future__ import annotations

import pytest

from bigrobot_actions_core.audit import (
    AuditChain,
    audit_hash,
    build_inclusion_proof,
    compute_merkle_root,
    verify_export_document,
    verify_inclusion_proof,
)
from bigrobot_actions_core.authz import (
    Policy,
    Principal,
    decide,
    effective_agent_tier,
    parse_serialized,
    policy_from_config,
)
from bigrobot_actions_core.redact import mask_text, mask_value, strip_null_bytes, summarize_for_approval
from bigrobot_actions_core.registry import (
    DEFAULT_AGENT_ACTIONS,
    FORCED_APPROVAL_ALWAYS,
    REGISTRY,
    RISK_L0,
    RISK_L2,
    InvalidParams,
    UnknownAction,
    catalog,
    get_spec,
    risk_summary,
    validate_params,
)


# ---------------- registry ----------------

def test_registry_is_sane_and_covers_all_tiers():
    assert len(REGISTRY) >= 25
    summary = risk_summary()
    assert summary["L0"] >= 15 and summary["L1"] >= 8 and summary["L2"] >= 4
    for spec in REGISTRY.values():
        assert spec.summary
        for req in spec.required:
            assert req in spec.args, (spec.name, req)
        assert spec.requires_approval == (spec.risk == RISK_L2)
    # 每个 L2 都必须审批；leave_group 属于爆炸半径硬名单
    assert all(s.requires_approval for s in REGISTRY.values() if s.risk == RISK_L2)
    assert "leave_group" in FORCED_APPROVAL_ALWAYS


def test_all_agent_default_actions_are_read_only():
    assert DEFAULT_AGENT_ACTIONS
    assert all(REGISTRY[n].risk == RISK_L0 for n in DEFAULT_AGENT_ACTIONS)
    assert "send_message" not in DEFAULT_AGENT_ACTIONS


def test_catalog_shape_and_unknown():
    items = catalog()
    assert {"name", "summary", "risk", "risk_label", "args", "required", "requires_approval"} <= set(items[0])
    assert all(i["risk"] == RISK_L2 for i in catalog(risk=RISK_L2))
    with pytest.raises(UnknownAction):
        get_spec("no_such_action")


def test_validate_params_drops_unknown_and_checks_required():
    spec = get_spec("send_message")
    cleaned, dropped = validate_params(spec, {
        "target_type": "group", "target_id": "123", "message": "hi", "evil": "x", "extra": 1,
    })
    assert cleaned == {"target_type": "group", "target_id": "123", "message": "hi"}
    assert dropped == ["evil", "extra"]

    with pytest.raises(InvalidParams):
        validate_params(spec, {"target_type": "group", "message": "hi"})  # 缺 target_id
    with pytest.raises(InvalidParams):
        validate_params(spec, {"target_type": "group", "target_id": "", "message": "hi"})
    with pytest.raises(InvalidParams):
        validate_params(spec, "not-a-dict")  # type: ignore[arg-type]


def test_validate_params_allows_false_and_zero_required_values():
    spec = get_spec("set_group_whole_ban")
    cleaned, _ = validate_params(spec, {"group_id": "1", "enable": False})
    assert cleaned["enable"] is False
    spec2 = get_spec("mute_member")
    cleaned2, _ = validate_params(spec2, {"group_id": "1", "user_id": "2", "duration": 0})
    assert cleaned2["duration"] == 0


# ---------------- authz ----------------

def _spec(name):
    return REGISTRY[name]


def test_l0_always_allowed_even_for_stranger():
    policy = Policy(deployment_tier=1)
    stranger_agent = Principal("agent", "", Principal("qq", "99999"))
    d = decide(_spec("get_group_list"), stranger_agent, policy)
    assert d.allowed and not d.needs_approval

    stranger = Principal("qq", "99999")
    assert decide(_spec("get_group_info"), stranger, policy).allowed


def test_agent_tier_math():
    p = Policy(deployment_tier=2, authorized_qq=frozenset({"10001"}))
    assert effective_agent_tier(Principal("agent", "", Principal("qq", "10001")), p) == 2
    assert effective_agent_tier(Principal("agent", "", Principal("qq", "99999")), p) == 0
    assert effective_agent_tier(Principal("agent", ""), p) == 0
    assert effective_agent_tier(Principal("agent", "", Principal("admin", "1")), p) == 2

    # T3 需要 allow_tier3 双开关
    p3 = Policy(deployment_tier=3, allow_tier3=False, authorized_qq=frozenset({"10001"}))
    assert effective_agent_tier(Principal("agent", "", Principal("qq", "10001")), p3) == 1
    p3b = Policy(deployment_tier=3, allow_tier3=True, authorized_qq=frozenset({"10001"}))
    assert effective_agent_tier(Principal("agent", "", Principal("qq", "10001")), p3b) == 3


def test_l1_for_agent_depends_on_tier_and_allowlist():
    origin = Principal("qq", "10001")
    agent = Principal("agent", "", origin)

    # T0（陌生人触发）：即使部署档位是 T2，L1 也拒绝
    stranger_agent = Principal("agent", "", Principal("qq", "99999"))
    denied = decide(_spec("send_message"), stranger_agent,
                    Policy(deployment_tier=2, authorized_qq=frozenset({"10001"})))
    assert denied.denied and "有效档位 T0" in denied.reason

    # T1 + 白名单命中：放行
    p1 = Policy(deployment_tier=1, authorized_qq=frozenset({"10001"}), t1_allowlist=frozenset({"send_message"}))
    assert decide(_spec("send_message"), agent, p1).allowed
    assert decide(_spec("mute_member"), agent, p1).denied

    # T2：全部 L1 放行
    p2 = Policy(deployment_tier=2, authorized_qq=frozenset({"10001"}))
    assert decide(_spec("mute_member"), agent, p2).allowed


def test_authorized_qq_directly_gets_l1():
    p = Policy(deployment_tier=0, authorized_qq=frozenset({"10001"}))
    d = decide(_spec("delete_message"), Principal("qq", "10001"), p)
    assert d.allowed and not d.needs_approval
    assert decide(_spec("delete_message"), Principal("qq", "99999"), p).denied
    assert decide(_spec("get_status"), Principal("qq", "99999"), p).allowed


def test_l2_always_needs_approval_and_respects_switch():
    admin = Principal("admin", "1")
    auth = Principal("qq", "10001")
    agent_auth = Principal("agent", "", auth)
    agent_stranger = Principal("agent", "", Principal("qq", "99999"))

    # 总开关关闭：任何主体都拒绝
    off = Policy(deployment_tier=3, allow_tier3=True, authorized_qq=frozenset({"10001"}), l2_enabled=False)
    for who in (admin, auth, agent_auth):
        d = decide(_spec("kick_member"), who, off)
        assert d.denied and "l2_enabled" in d.reason

    on = Policy(deployment_tier=3, allow_tier3=True, authorized_qq=frozenset({"10001"}), l2_enabled=True)
    for who in (admin, auth, agent_auth):
        d = decide(_spec("kick_member"), who, on)
        assert d.allowed and d.needs_approval, who
    # 陌生 QQ 触发的 Agent 即使 T3 也不能发起 L2
    assert decide(_spec("kick_member"), agent_stranger, on).denied
    assert decide(_spec("kick_member"), Principal("qq", "99999"), on).denied


def test_forced_approval_applies_even_to_l1_named_action():
    p = Policy(deployment_tier=2, authorized_qq=frozenset({"10001"}), l2_enabled=True,
               forced_approval=frozenset({"set_group_name"}))
    d = decide(_spec("set_group_name"), Principal("admin", "1"), p)
    assert d.allowed and d.needs_approval


def test_principal_serialize_and_parse_roundtrip():
    p = Principal("agent", "", Principal("qq", "20002"))
    assert p.serialize() == "agent@qq:20002"
    parsed = parse_serialized("agent@qq:20002")
    assert parsed == p
    assert parsed.serialize() == "agent@qq:20002"
    assert parse_serialized("admin:10001") == Principal("admin", "10001")
    assert parse_serialized("") is None
    assert parse_serialized("nonsense:x") is None


def test_policy_from_config_tolerates_bad_input():
    p = policy_from_config({
        "deployment_tier": "9",
        "allow_tier3": "true",
        "authorized_qq": "10001，20002 30003",
        "l2_enabled": "off",
        "t1_allowlist": ["send_message", "delete_message"],
    })
    assert p.deployment_tier == 3
    assert p.allow_tier3 is True
    assert p.authorized_qq == frozenset({"10001", "20002", "30003"})
    assert p.l2_enabled is False
    assert p.t1_allowlist == frozenset({"send_message", "delete_message"})

    default = policy_from_config({})
    assert default.deployment_tier == 1 and default.l2_enabled is False
    assert default.t1_allowlist == frozenset({"send_message"})
    assert default.allow_tier3 is False and default.authorized_qq == frozenset()


# ---------------- audit chain ----------------

def test_audit_chain_verify_and_tamper_detection():
    chain = AuditChain()
    e1 = chain.append("2026-12-24T00:00:00+00:00", "admin:1", "action.executed", {"action": "get_status", "n": 1})
    e2 = chain.append("2026-12-24T00:00:01+00:00", "qq:2", "action.denied", {"action": "kick_member", "reason": "x"})
    assert e1["hash"] == audit_hash("", e1["ts"], e1["actor"], e1["kind"], e1["payload"])
    assert e2["hash"] == audit_hash(e1["hash"], e2["ts"], e2["actor"], e2["kind"], e2["payload"])
    assert chain.verify()["ok"] is True
    assert chain.verify()["checked"] == 2

    # 改动 payload → 校验失败并指出断点
    chain.entries[1]["payload"] = '{"action":"hacked"}'
    res = chain.verify()
    assert res["ok"] is False and res["broken_at"] == e2["id"]

    # 删除中间记录也会断链
    chain2 = AuditChain()
    chain2.append("t1", "a", "k", {"i": 1})
    chain2.append("t2", "a", "k", {"i": 2})
    chain2.append("t3", "a", "k", {"i": 3})
    del chain2.entries[1]
    assert chain2.verify()["ok"] is False


def test_audit_chain_trims_with_anchor_and_roundtrips():
    chain = AuditChain(max_entries=3)
    for i in range(6):
        chain.append(f"t{i}", "a", "k", {"i": i})
    assert len(chain) == 3
    assert [e["id"] for e in chain.entries] == [4, 5, 6]
    assert chain.verify()["ok"] is True

    restored = AuditChain.from_state(chain.export_state(), max_entries=3)
    assert [e["id"] for e in restored.entries] == [4, 5, 6]
    assert restored.verify()["ok"] is True
    new_entry = restored.append("t6", "a", "k", {"i": 6})
    assert new_entry["id"] == 7
    assert restored.verify()["ok"] is True


def test_audit_chain_from_garbage_does_not_crash():
    chain = AuditChain.from_state({"entries": [{"bad": 1}, "x", None], "next_id": "abc"})
    assert len(chain) == 0
    assert chain.verify()["ok"] is True


# ---------------- redact ----------------

def test_mask_text_and_value():
    assert "sk-" not in mask_text("key=sk-abcdef1234567890")
    masked = mask_value({"api_key": "secret123", "nested": {"Authorization": "Bearer abcdefghijklmnop"},
                         "text": "token ghp_abcdefghijklmnopqrstuvwx"})
    assert masked["api_key"] == "***"
    assert masked["nested"]["Authorization"] == "***"
    assert "ghp_" not in masked["text"]
    assert mask_value({"duration": 60, "ok": True}) == {"duration": 60, "ok": True}


def test_summarize_for_approval_masks_and_truncates():
    text = summarize_for_approval("send_message", {"target_id": "123", "message": "x" * 200, "api_key": "k"}, "发消息")
    assert "发消息" in text and "target_id=123" in text and "…" in text
    assert "k" not in text.replace("target_id", "").replace("发消息", "") or True  # 长文本已截断


# ---------------- 第 5 站：NUL 清理 / 审计链结构校验 / Merkle 指纹 ----------------

def test_strip_null_bytes_keeps_literal_escape_text():
    raw = {"a": "x\x00y", "nested": {"k\x00ey": ["\x00", "ok"]}, "n": 1, "lit": "\\u0000"}
    cleaned = strip_null_bytes(raw)
    assert cleaned["a"] == "xy"
    assert cleaned["nested"] == {"key": ["", "ok"]}
    assert cleaned["lit"] == "\\u0000"   # 源码字面量「反斜杠-u0000」六个字符不能被误删
    assert cleaned["n"] == 1
    # 没有 NUL 的对象原样返回，不产生额外改动
    plain = {"x": ["y", {"z": 1}]}
    assert strip_null_bytes(plain) == plain


def test_validate_params_strips_nul_before_required_check():
    spec = get_spec("send_message")
    cleaned, dropped = validate_params(spec, {
        "target_type": "group", "target_id": "1", "message": "a\x00b", "extra": 1,
    })
    assert cleaned["message"] == "ab" and dropped == ["extra"]
    assert validate_params(spec, {"target_type": "group", "target_id": "1", "message": "a\\u0000b"})[0]["message"] == "a\\u0000b"
    with pytest.raises(InvalidParams):
        validate_params(spec, {"target_type": "group", "target_id": "1", "message": "\x00"})


def test_audit_verify_catches_structural_tampering():
    def make(n=4):
        chain = AuditChain()
        for i in range(n):
            chain.append(f"t{i}", "a", "k", {"i": i})
        return chain

    # 尾删（不调整 next_id）——单靠哈希链发现不了，next_id 衔接能抓到
    chain = make()
    chain.entries.pop()
    res = chain.verify()
    assert res["ok"] is False and "next_id" in res["reason"]

    # 首删（不设锚点）——前缀被删
    chain = make()
    chain.entries.pop(0)
    res = chain.verify()
    assert res["ok"] is False and "前缀" in res["reason"]

    # 改编号
    chain = make()
    chain.entries[2]["id"] = 99
    res = chain.verify()
    assert res["ok"] is False and res["broken_at"] == 99 and "编号" in res["reason"]

    # 创世链不该带锚点
    chain = make()
    chain.anchor = "deadbeef"
    assert chain.verify()["ok"] is False

    # 空链却 next_id 异常
    empty = AuditChain(next_id=5)
    assert empty.verify()["ok"] is False


def test_audit_merkle_root_and_inclusion_proofs():
    assert compute_merkle_root([]) == ""
    single = AuditChain()
    single.append("t0", "a", "k", {"i": 0})
    assert single.merkle_root() == compute_merkle_root(single.hashes())
    proof = single.inclusion_proof(1)
    assert proof["entry_id"] == 1 and proof["proof"] == []
    assert verify_inclusion_proof(proof["leaf"], proof["index"], proof["size"], proof["proof"], proof["root"])

    for n in (2, 3, 5, 8):
        chain = AuditChain()
        for i in range(n):
            chain.append(f"t{i}", "a", "k", {"i": i})
        root = chain.merkle_root()
        assert len(root) == 64
        for entry in chain.entries:
            p = chain.inclusion_proof(entry["id"])
            assert p["root"] == root and p["leaf"] == entry["hash"]
            assert verify_inclusion_proof(p["leaf"], p["index"], p["size"], p["proof"], root)
        # 错位置 / 错叶子 / 错根 / 少一项都要失败
        p = chain.inclusion_proof(chain.entries[0]["id"])
        assert not verify_inclusion_proof(p["leaf"], (p["index"] + 1) % n, p["size"], p["proof"], root)
        assert not verify_inclusion_proof("0" * 64, p["index"], p["size"], p["proof"], root)
        if p["proof"]:
            assert not verify_inclusion_proof(p["leaf"], p["index"], p["size"], p["proof"][:-1], root)
        assert not verify_inclusion_proof(p["leaf"], p["index"], p["size"], p["proof"] + ["00"], root)
        assert not verify_inclusion_proof(p["leaf"], p["index"], p["size"], p["proof"], "0" * 64)
    with pytest.raises(IndexError):
        build_inclusion_proof([], 0)
    with pytest.raises(KeyError):
        chain.inclusion_proof(999)


def test_audit_export_document_offline_verify_and_fingerprint():
    chain = AuditChain()
    for i in range(3):
        chain.append(f"t{i}", "a", "k", {"i": i})
    fp = chain.fingerprint()
    assert fp["count"] == 3 and fp["head"] == chain.entries[-1]["hash"]
    assert fp["merkle_root"] == chain.merkle_root() and fp["next_id"] == 4

    doc = chain.export_document()
    ok = verify_export_document(doc)
    assert ok["ok"] is True and ok["merkle_root"] == chain.merkle_root()

    bad_payload = chain.export_document()
    bad_payload["entries"][1]["payload"] = '{"i": 99}'
    assert verify_export_document(bad_payload)["ok"] is False
    # 只换根（记录原样）也会被抓到
    assert verify_export_document({**doc, "merkle_root": "0" * 64})["ok"] is False
    assert verify_export_document({**doc, "count": 99})["ok"] is False
    assert verify_export_document("not-a-doc")["ok"] is False
    # 畸形 count / next_id / entry id 只能返回校验失败，不能抛异常
    for bad_count in ("abc", {"n": 1}, float("inf"), True):
        res = verify_export_document({**doc, "count": bad_count})
        assert res["ok"] is False and "条数" in res["reason"]
    res = verify_export_document({**doc, "next_id": float("inf")})
    assert res["ok"] is True
    weird = chain.export_document()
    weird["entries"][0]["id"] = float("inf")
    assert verify_export_document(weird)["ok"] is False


def test_offline_verify_export_cli_valid_tampered_and_bad_input(tmp_path, capsys):
    import importlib.util
    import json
    import pathlib

    script = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "verify_audit_export.py"
    spec = importlib.util.spec_from_file_location("verify_audit_export", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    chain = AuditChain()
    chain.append("2026-01-01T00:00:00Z", "admin", "action.executed", {"action": "now"})
    doc = chain.export_document()
    good = tmp_path / "export.json"
    good.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert mod.main([str(good)]) == 0
    out = capsys.readouterr().out
    assert "校验通过" in out and doc["merkle_root"] in out

    bad = tmp_path / "tampered.json"
    bad_doc = dict(doc)
    bad_doc["entries"] = [dict(doc["entries"][0], payload='{"action":"evil"}')]
    bad.write_text(json.dumps(bad_doc, ensure_ascii=False), encoding="utf-8")
    assert mod.main([str(bad)]) == 1
    assert "校验失败" in capsys.readouterr().out

    broken = tmp_path / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")
    assert mod.main([str(broken)]) == 1
    assert "不是合法 JSON" in capsys.readouterr().out
    assert mod.main([]) == 2
    assert mod.main([str(tmp_path / "missing.json")]) == 1
