"""第 19 轮加固回归：脱敏键类型、审批导入清洗、审批执行兜底、鉴权与超长 ID。"""
from __future__ import annotations

import asyncio
import json

from bigrobot_actions_core.audit import canonical_payload
from bigrobot_actions_core.authz import Principal, is_approver_principal
from bigrobot_actions_core.group_card import sync_group_cards
from bigrobot_actions_core.redact import mask_value, strip_null_bytes, to_jsonable
from bigrobot_actions_core.service import params_digest

from tests.test_service import ADMIN, FakeClock, RecordingExecutor, _svc


def run(coro):
    return asyncio.run(coro)


def test_mask_and_strip_handle_non_string_dict_keys():
    payload = {"outer": {1: "one", "token": "secret-value", None: "n"}}
    masked = mask_value(payload)
    assert masked["outer"]["1"] == "one"
    assert masked["outer"]["token"] == "***"
    assert masked["outer"]["None"] == "n"
    # 非字符串键经 mask_value 归一为字符串后，审计 canonical_payload 的 json.dumps(sort_keys=True) 不再抛 TypeError
    assert canonical_payload(masked)
    stripped = strip_null_bytes({"a\x00b": {"c\x00": [1, "x\x00y"]}, 7: "z\x00"})
    assert stripped == {"ab": {"c": [1, "xy"]}, "7": "z"}


def test_import_state_rebuilds_whitelisted_approvals_without_crashing_pending():
    clock = FakeClock()
    svc, _ = _svc(RecordingExecutor(), clock)
    state = {
        "approvals": {
            "ok": {
                "id": "ok", "action": "send_message", "status": "pending", "risk": True,
                "params": {1: "one", "nested": {"token\x00": "s3cr3t", "x": [1, {"k": 2}]}},
                "params_digest": "d" * 200,
                "dropped": ["d" * 300] * 120,
                "principal": {"weird": True},
                "created_at": 10 ** 40,
                "expires_at": clock.t + 100,
                "decided_by": "x" * 400,
                "extra_field": "should-not-survive",
                "result": {"data": [object()]},
            },
            "exp": {"id": "exp", "action": "get_group_list", "status": "pending", "expires_at": "inf"},
            "bool_exp": {"id": "bool_exp", "action": "get_group_list", "status": "pending", "expires_at": True},
            "neg": {"id": "neg", "action": "get_group_list", "status": "pending", "expires_at": -5},
            "arr": [],
            "empty_action": {"id": "x"},
        }
    }
    svc.import_state(state)
    assert set(svc.approvals) == {"ok", "exp", "bool_exp", "neg"}
    ap = svc.approvals["ok"]
    assert "extra_field" not in ap
    assert ap["risk"] == 2 and ap["expires_at"] == clock.t + 100
    assert svc.approvals["bool_exp"]["expires_at"] == 0.0
    assert ap["params"]["1"] == "one"
    assert ap["params"]["nested"]["token"] == "s3cr3t"  # 落库保留原值用于摘要校验，审计展示时才 mask_value
    assert mask_value(ap["params"])["nested"]["token"] == "***"
    assert len(ap["params_digest"]) == 128
    assert len(ap["dropped"]) == 50 and all(len(x) == 120 for x in ap["dropped"])
    assert len(ap["decided_by"]) == 200
    assert ap["created_at"] == str(10 ** 40)
    assert svc.approvals["exp"]["expires_at"] == 0.0
    assert svc.approvals["neg"]["expires_at"] == 0.0
    # 关键：created_at 是异常类型也不会让 pending() 排序抛 TypeError
    out = run(svc.pending())
    assert {x["id"] for x in out} == {"ok"}


def test_approve_turns_executor_exception_into_failed_instead_of_stuck_executing():
    ex = RecordingExecutor()
    clock = FakeClock()
    svc, _ = _svc(ex, clock)
    pending = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN))
    pid = pending["approval_id"]
    assert svc.approvals[pid]["status"] == "pending"

    async def boom(*args, **kwargs):
        raise RuntimeError("executor crashed")

    svc._execute = boom  # type: ignore[method-assign]
    res = run(svc.approve(pid, "admin:1"))
    assert res["status"] == "failed" and "executor crashed" in res["error"]
    assert svc.approvals[pid]["status"] == "failed"
    assert svc.approvals[pid]["error"].startswith("执行异常：RuntimeError")
    kinds = [e["kind"] for e in svc.audit.entries]
    assert "action.failed" in kinds


def test_approver_identity_cannot_be_spoofed_with_origin():
    assert is_approver_principal("admin:1") is True
    assert is_approver_principal("schedule:nightly") is True
    assert is_approver_principal("admin@qq:123") is False
    assert is_approver_principal("admin:1@agent@qq:1") is False
    assert is_approver_principal("agent@admin:1") is False
    assert is_approver_principal(Principal("admin", "1", Principal("qq", "1")).serialize()) is False


def test_group_card_ids_handle_huge_and_unicode_digits_without_valueerror():
    calls = []

    async def api(bot_uuid, action, params):
        calls.append((action, params))
        if action == "call_platform_api" and params["action"] == "get_login_info":
            return {"retcode": 0, "data": {"user_id": "9" * 400}}
        if action == "get_group_list":
            return [{"id": "²³⁴⁵"}, {"id": "1" * 500}, {"id": "42"}]
        return {"retcode": 0}

    bots = [{"uuid": "qq", "adapter": "aiocqhttp", "enable": True}]
    res = asyncio.run(sync_group_cards(api, bots, "BigRobot"))
    assert res["total"] == 3 and res["ok"] == 3 and res["failed"] == 0
    card_calls = [p for a, p in calls if a == "call_platform_api" and p["action"] == "set_group_card"]
    assert [c["params"]["group_id"] for c in card_calls] == ["²³⁴⁵", "1" * 500, 42]
    assert all(c["params"]["user_id"] == "9" * 400 for c in card_calls)


def test_params_digest_roundtrips_canonical_json_with_mixed_keys():
    params = to_jsonable({1: "a", "b": {"2": [1, 2]}})
    assert params == {"1": "a", "b": {"2": [1, 2]}}
    digest = params_digest(params)
    assert isinstance(digest, str) and len(digest) == 64
    assert canonical_payload(params) == json.dumps(params, sort_keys=True, ensure_ascii=False)
