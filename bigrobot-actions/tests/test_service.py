"""ActionService 全流程单测：分级放行、审批一次性、过期、篡改检测、失败落审计、状态往返。"""
from __future__ import annotations

import asyncio
import json

from bigrobot_actions_core.authz import Policy, Principal
from bigrobot_actions_core.registry import get_spec
from bigrobot_actions_core.service import ActionService, params_digest


class FakeClock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class RecordingExecutor:
    def __init__(self, result=None, fail: Exception | None = None):
        self.calls: list[tuple] = []
        self.result = result if result is not None else {"ok": True}
        self.fail = fail

    async def __call__(self, spec, params, bot_uuid):
        self.calls.append((spec.name, dict(params), bot_uuid))
        if self.fail is not None:
            raise self.fail
        return self.result


POLICY = Policy(
    deployment_tier=1,
    authorized_qq=frozenset({"10001"}),
    l2_enabled=True,
    t1_allowlist=frozenset({"send_message"}),
)
ADMIN = Principal("admin", "1")
AGENT = Principal("agent", "", Principal("qq", "10001"))
STRANGER_AGENT = Principal("agent", "", Principal("qq", "99999"))


def _svc(executor=None, clock=None, **kw):
    saves = []

    async def save():
        saves.append(1)

    svc = ActionService(
        kw.pop("policy", POLICY),
        executor=executor if executor is not None else RecordingExecutor(),
        now=clock or FakeClock(),
        save=save,
        **kw,
    )
    return svc, saves


def run(coro):
    return asyncio.run(coro)


def test_l0_agent_executes_directly_and_audits():
    ex = RecordingExecutor(result={"groups": [{"group_id": 1}]})
    svc, saves = _svc(ex)
    res = run(svc.request("get_group_list", {}, AGENT, "bot-1"))
    assert res["status"] == "executed"
    assert res["result"] == {"groups": [{"group_id": 1}]}
    assert ex.calls == [("get_group_list", {}, "bot-1")]
    kinds = [e["kind"] for e in svc.audit.entries]
    assert kinds == ["action.executing", "action.executed"]
    assert svc.audit.verify()["ok"] is True
    assert saves  # 每一步都落盘


def test_unknown_action_and_invalid_params_are_denied_with_audit():
    svc, _ = _svc()
    res = run(svc.request("drop_database", {}, ADMIN))
    assert res["status"] == "denied" and "未注册" in res["error"]

    res2 = run(svc.request("get_group_info", {"group_id": ""}, ADMIN))
    assert res2["status"] == "error" and "group_id" in res2["error"]

    kinds = [e["kind"] for e in svc.audit.entries]
    assert kinds == ["action.denied", "action.invalid"]
    assert svc.audit.verify()["ok"] is True


def test_stranger_agent_cannot_run_l1():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    res = run(svc.request("send_message", {"target_type": "group", "target_id": "1", "message": "hi"}, STRANGER_AGENT))
    assert res["status"] == "denied"
    assert ex.calls == []
    denied = svc.audit.entries[-1]
    assert denied["kind"] == "action.denied"
    assert "T0" in json.loads(denied["payload"])["reason"]


def test_agent_t1_allowlist_allows_and_drops_unknown_params():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    res = run(svc.request("send_message", {
        "target_type": "group", "target_id": "1", "message": "hi", "secret_extra": "x",
    }, AGENT, "bot-9"))
    assert res["status"] == "executed"
    assert res["dropped_params"] == ["secret_extra"]
    assert ex.calls == [("send_message", {"target_type": "group", "target_id": "1", "message": "hi"}, "bot-9")]


def test_l2_creates_approval_and_executes_exactly_once():
    ex = RecordingExecutor(result={"kicked": True})
    clock = FakeClock()
    svc, saves = _svc(ex, clock)
    params = {"group_id": "123456", "user_id": "20002"}

    res = run(svc.request("kick_member", params, AGENT, "bot-1"))
    assert res["status"] == "pending_approval"
    assert res["risk"] == 2 and res["risk_label"] == "破坏性"
    assert res["expires_in_s"] == 300
    ap_id = res["approval_id"]
    assert ex.calls == []  # 未执行

    pending = run(svc.pending())
    assert [p["id"] for p in pending] == [ap_id]
    assert pending[0]["action"] == "kick_member"

    out = run(svc.approve(ap_id, "admin:1"))
    assert out["status"] == "executed" and out["result"] == {"kicked": True}
    assert ex.calls == [("kick_member", params, "bot-1")]

    # 同一审批单不能再次执行
    again = run(svc.approve(ap_id, "admin:1"))
    assert again["status"] == "error" and "已处理" in again["error"]
    assert len(ex.calls) == 1

    assert run(svc.pending()) == []
    kinds = [e["kind"] for e in svc.audit.entries]
    assert kinds == [
        "action.pending_approval", "approval.approved", "action.executing", "action.executed",
    ]
    assert svc.audit.verify()["ok"] is True
    assert len(saves) >= 5


def test_admin_direct_l2_also_needs_two_steps():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    first = run(svc.request("leave_group", {"group_id": "123"}, ADMIN, "bot-1"))
    assert first["status"] == "pending_approval"
    assert ex.calls == []
    second = run(svc.approve(first["approval_id"], "admin:1"))
    assert second["status"] == "executed"
    assert ex.calls == [("leave_group", {"group_id": "123"}, "bot-1")]


def test_l2_denied_when_switch_off():
    ex = RecordingExecutor()
    svc, _ = _svc(ex, policy=Policy(deployment_tier=3, allow_tier3=True,
                                     authorized_qq=frozenset({"10001"}), l2_enabled=False))
    res = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN))
    assert res["status"] == "denied" and "l2_enabled" in res["error"]
    assert ex.calls == []


def test_deny_flow_blocks_execution():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    p = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN))
    d = run(svc.deny(p["approval_id"], "admin:1", "误操作"))
    assert d["status"] == "denied"
    assert svc.approvals[p["approval_id"]]["reason"] == "误操作"
    after = run(svc.approve(p["approval_id"], "admin:1"))
    assert after["status"] == "error"
    assert ex.calls == []
    assert [e["kind"] for e in svc.audit.entries][-1] == "approval.denied"
    assert svc.audit.verify()["ok"] is True


def test_expired_approval_cannot_execute_and_pending_marks_it():
    ex = RecordingExecutor()
    clock = FakeClock()
    svc, _ = _svc(ex, clock)
    p = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN))
    clock.advance(301)
    out = run(svc.approve(p["approval_id"], "admin:1"))
    assert out["status"] == "error" and "过期" in out["error"]
    assert ex.calls == []
    assert svc.approvals[p["approval_id"]]["status"] == "expired"
    assert svc.audit.entries[-1]["kind"] == "approval.expired"

    p2 = run(svc.request("kick_member", {"group_id": "1", "user_id": "3"}, ADMIN))
    clock.advance(400)
    assert run(svc.pending()) == []
    assert svc.approvals[p2["approval_id"]]["status"] == "expired"
    assert svc.audit.verify()["ok"] is True


def test_tampered_stored_params_are_detected():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    p = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN))
    ap_id = p["approval_id"]
    # 模拟有人直接改存储：把被踢的人换掉，摘要对不上
    svc.approvals[ap_id]["params"]["user_id"] = "99999"
    assert params_digest(svc.approvals[ap_id]["params"]) != svc.approvals[ap_id]["params_digest"]
    out = run(svc.approve(ap_id, "admin:1"))
    assert out["status"] == "error" and "摘要" in out["error"]
    assert ex.calls == []
    assert svc.approvals[ap_id]["status"] == "failed"
    assert svc.audit.entries[-1]["kind"] == "approval.tampered"


def test_executor_failure_is_recorded_and_approval_fails():
    ex = RecordingExecutor(fail=RuntimeError("适配器超时"))
    svc, _ = _svc(ex)
    # L0 直接失败
    r0 = run(svc.request("get_group_list", {}, ADMIN))
    assert r0["status"] == "failed" and "适配器超时" in r0["error"]
    assert svc.audit.entries[-1]["kind"] == "action.failed"

    # L2 审批后执行失败：审批单标为 failed，不能重试
    p = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN))
    out = run(svc.approve(p["approval_id"], "admin:1"))
    assert out["status"] == "failed" and "适配器超时" in out["error"]
    assert svc.approvals[p["approval_id"]]["status"] == "failed"
    retry = run(svc.approve(p["approval_id"], "admin:1"))
    assert retry["status"] == "error"
    assert len(ex.calls) == 2
    assert svc.audit.verify()["ok"] is True


def test_approve_uses_context_bot_uuid_when_record_has_none():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    p = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN, ""))
    out = run(svc.approve(p["approval_id"], "admin:1", context_bot_uuid="bot-context"))
    assert out["status"] == "executed"
    assert ex.calls == [("kick_member", {"group_id": "1", "user_id": "2"}, "bot-context")]


def test_secrets_in_audit_are_masked_but_executor_gets_real_params():
    ex = RecordingExecutor()
    svc, _ = _svc(ex, policy=Policy(deployment_tier=2, authorized_qq=frozenset({"10001"})))
    res = run(svc.request("send_message", {
        "target_type": "group", "target_id": "1", "message": "我的 key 是 sk-abcdef1234567890abcd",
    }, AGENT, "bot-1"))
    assert res["status"] == "executed"
    # 执行器拿到原文
    assert "sk-abcdef1234567890abcd" in ex.calls[0][1]["message"]
    # 审计里已打码
    executing = json.loads(svc.audit.entries[0]["payload"])
    assert "sk-abcdef1234567890abcd" not in json.dumps(executing, ensure_ascii=False)
    assert "***" in executing["params"]["message"]


def test_state_roundtrip_preserves_approvals_and_chain():
    ex = RecordingExecutor()
    clock = FakeClock()
    svc, _ = _svc(ex, clock)
    run(svc.request("get_status", {}, ADMIN, "bot-1"))
    pending = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN, "bot-1"))
    run(svc.request("get_group_list", {}, ADMIN, "bot-1"))

    exported = json.loads(json.dumps(svc.export_state(), ensure_ascii=False, default=str))
    ex2 = RecordingExecutor(result={"resumed": True})
    svc2, _ = _svc(ex2, clock)
    svc2.import_state(exported)
    assert svc2.audit.verify()["ok"] is True
    assert len(svc2.audit) == 5
    assert [p["id"] for p in run(svc2.pending())] == [pending["approval_id"]]

    out = run(svc2.approve(pending["approval_id"], "admin:1"))
    assert out["status"] == "executed" and out["result"] == {"resumed": True}
    assert svc2.audit.verify()["ok"] is True
    assert len(svc2.audit) == 8
    # 新链的条目 id 继续递增，不与恢复前冲突
    assert [e["id"] for e in svc2.audit.entries] == list(range(1, 9))


def test_approval_ids_unique_and_pruning_keeps_pending():
    ex = RecordingExecutor()
    clock = FakeClock()
    svc, _ = _svc(ex, clock, max_approvals=10)
    ids = []
    for i in range(14):
        p = run(svc.request("kick_member", {"group_id": "1", "user_id": str(i)}, ADMIN))
        ids.append(p["approval_id"])
        # 让部分完成
        if i % 2 == 0:
            run(svc.approve(p["approval_id"], "admin:1"))
    assert len(set(ids)) == 14
    assert len(svc.approvals) <= 10
    # 还处于 pending 的记录一条都不能被清掉
    pending_ids = [ids[i] for i in range(14) if i % 2 == 1]
    assert all(pid in svc.approvals and svc.approvals[pid]["status"] == "pending" for pid in pending_ids)
    executed_kept = [ap for ap in svc.approvals.values() if ap["status"] == "executed"]
    assert len(executed_kept) <= 3
    assert svc.audit.verify()["ok"] is True


def test_approve_unknown_id_is_error():
    svc, _ = _svc()
    assert run(svc.approve("nope", "admin:1"))["status"] == "error"
    assert run(svc.deny("nope", "admin:1"))["status"] == "error"


# ---------------- 第 5 站：NUL 字节清理 / 批量拒绝 ----------------

def test_nul_bytes_stripped_before_approval_digest_and_execution():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    res = run(svc.request("set_group_special_title", {
        "group_id": "100", "user_id": "20002", "special_title": "头\x00衔\\u0000",
    }, AGENT, "bot-1"))
    assert res["status"] == "pending_approval"
    ap = svc.approvals[res["approval_id"]]
    expected = {"group_id": "100", "user_id": "20002", "special_title": "头衔\\u0000"}
    assert ap["params"] == expected
    assert ap["params_digest"] == params_digest(expected)
    assert "\x00" not in ap["summary"]

    out = run(svc.approve(res["approval_id"], "admin:1"))
    assert out["status"] == "executed"
    assert ex.calls == [("set_group_special_title", expected, "bot-1")]
    assert all("\x00" not in e["payload"] for e in svc.audit.entries)
    assert svc.audit.verify()["ok"] is True


def test_all_nul_required_param_counts_as_missing():
    svc, _ = _svc()
    res = run(svc.request("send_message", {
        "target_type": "group", "target_id": "1", "message": "\x00\x00",
    }, ADMIN, "bot-1"))
    assert res["status"] == "error" and "message" in res["error"]
    assert svc.audit.entries[-1]["kind"] == "action.invalid"


def test_deny_all_rejects_pending_and_expires_stale():
    ex = RecordingExecutor()
    clock = FakeClock()
    svc, saves = _svc(ex, clock)
    a1 = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, AGENT, "bot-1"))["approval_id"]
    a2 = run(svc.request("kick_member", {"group_id": "1", "user_id": "3"}, AGENT, "bot-1"))["approval_id"]
    clock.advance(400)  # a1/a2 过期待清理
    a3 = run(svc.request("leave_group", {"group_id": "1"}, AGENT, "bot-1"))["approval_id"]

    res = run(svc.deny_all("admin:1", "收尾清理"))
    assert res["count"] == 1 and res["ids"] == [a3] and res["expired"] == 2
    assert svc.approvals[a1]["status"] == "expired" and svc.approvals[a2]["status"] == "expired"
    assert svc.approvals[a3]["status"] == "denied"
    assert svc.approvals[a3]["decided_by"] == "admin:1" and svc.approvals[a3]["reason"] == "收尾清理"
    assert ex.calls == []
    assert run(svc.pending()) == []
    denied = [e for e in svc.audit.entries if e["kind"] == "approval.denied"]
    assert len(denied) == 1 and json.loads(denied[0]["payload"])["bulk"] is True
    assert sum(1 for e in svc.audit.entries if e["kind"] == "approval.expired") == 2
    assert svc.audit.verify()["ok"] is True
    assert run(svc.approve(a3, "admin:1"))["status"] == "error"

    before_saves = len(saves)
    again = run(svc.deny_all("admin:1", "重复清理"))
    assert again["count"] == 0 and again["expired"] == 0
    assert len(saves) == before_saves  # 没有可处理项就不落盘


def test_only_admin_principals_can_resolve_approvals():
    ex = RecordingExecutor()
    svc, _ = _svc(ex)
    ap = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, AGENT, "bot-1"))["approval_id"]
    for who in ("qq:10001", AGENT.serialize(), "nonsense", ""):
        assert "管理员" in run(svc.approve(ap, who))["error"]
        assert "管理员" in run(svc.deny(ap, who, "x"))["error"]
        assert "管理员" in run(svc.deny_all(who))["error"]
    assert svc.approvals[ap]["status"] == "pending" and ex.calls == []
    # 定时任务自身（schedule）也属于可信人类，可以处理
    assert run(svc.deny(ap, Principal("schedule", "job-1").serialize(), "定时清理"))["status"] == "denied"
    assert run(svc.approve(ap, "admin:1"))["status"] == "error"  # 已处理


def test_approval_detail_masks_sensitive_params_and_includes_events():
    svc, _ = _svc()
    spec = get_spec("kick_member")
    cleaned = {"group_id": "100", "user_id": "20002", "token": "sk-abcdef1234567890"}
    res = run(svc._create_approval(spec, cleaned, [], "admin", "bot-1", "L2 需要人工确认", "2026-01-01T00:00:00Z"))
    ap_id = res["approval_id"]
    detail = run(svc.approval_detail(ap_id))
    assert detail is not None and detail["status"] == "pending"
    assert detail["action"] == "kick_member" and detail["risk_label"] == "破坏性"
    assert "sk-abcdef1234567890" not in json.dumps(detail["params"], ensure_ascii=False)
    assert detail["params"]["token"] != "sk-abcdef1234567890"
    assert detail["params_digest"] == svc.approvals[ap_id]["params_digest"]
    assert detail["expires_in_s"] > 0
    assert {e["kind"] for e in detail["audit_events"]} >= {"action.pending_approval"}
    assert run(svc.approval_detail("missing")) is None


def test_import_state_sanitizes_malformed_approvals():
    ex = RecordingExecutor()
    clock = FakeClock()
    svc, _ = _svc(ex, clock)
    pending = run(svc.request("kick_member", {"group_id": "1", "user_id": "2"}, ADMIN))
    pid = pending["approval_id"]
    state = json.loads(json.dumps(svc.export_state(), default=str))
    state["approvals"].update({
        "bad1": "not-a-dict",
        "bad2": {"id": "bad2", "action": "kick_member", "status": "pending",
                 "params": "oops", "expires_at": "never"},
        "bad3": {"id": "bad3", "action": "kick_member", "status": "weird",
                 "params": [], "risk": 99, "expires_at": float("inf")},
        "missing_action": {"id": "empty", "params": {}},
        "no_id": {"action": "kick_member", "status": "pending",
                  "params": {"group_id": "1", "user_id": "2"}, "expires_at": clock.t + 100},
    })
    svc2, _ = _svc(ex, clock)
    svc2.import_state(state)
    assert set(svc2.approvals) == {pid, "bad2", "bad3", "no_id"}
    assert svc2.approvals["no_id"]["id"] == "no_id"
    assert svc2.approvals["bad3"]["status"] == "failed"
    assert svc2.approvals["bad3"]["risk"] == 2
    assert svc2.approvals["bad3"]["params"] == {} and svc2.approvals["bad3"]["expires_at"] == 0.0

    # 缺失/非法过期时间的 pending 在 pending() 里安全转为过期，不再抛异常
    out = run(svc2.pending())
    assert {x["id"] for x in out} == {pid, "no_id"}
    assert svc2.approvals["bad2"]["status"] == "expired"
    detail = run(svc2.approval_detail("bad2"))
    assert detail["status"] == "expired" and detail["params"] == {}
    # 缺少 params_digest 的导入审批在批准时按参数篡改拒绝，不会执行
    res = run(svc2.approve("no_id", "admin:1"))
    assert res["status"] == "error" and "校验失败" in res["error"]
    assert ex.calls == []
