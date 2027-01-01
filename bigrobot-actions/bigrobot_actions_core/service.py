"""动作审批服务：风险分级 → 直接执行 / 建审批单 → 人工批准 → 单次执行 → 审计落链。

移植自 BigRobot `core/actions/service.py`（MIT），把 SQLite 换成插件 KV 可序列化的
`export_state()` / `import_state()`，并由 `save` 协程回调负责落盘。

审批单的不变量：
- 存下来的 params 才是批准后真正执行的东西，`params_digest` 防止存储被改；
- 一次批准只执行一次（pending → executing → executed/failed，任何非 pending 状态都拒绝再次批准）；
- 过期即作废；
- 无论成功失败，每一步都写哈希链审计。
"""
from __future__ import annotations

import hashlib
import json
import math
import secrets
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from .audit import AuditChain, canonical_payload
from .authz import Policy, Principal, decide, is_approver_principal
from .redact import mask_text, mask_value, strip_null_bytes, summarize_for_approval, to_jsonable
from .registry import (
    REGISTRY,
    RISK_LABEL,
    InvalidParams,
    UnknownAction,
    get_spec,
    validate_params,
)

SaveCallback = Callable[[], Awaitable[None]]


def params_digest(params: dict) -> str:
    return hashlib.sha256(canonical_payload(params).encode("utf-8")).hexdigest()


def _clean_text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return str(value).replace("\x00", "")[:limit]


class ActionService:
    def __init__(
        self,
        policy: Optional[Policy] = None,
        *,
        executor=None,
        now: Callable[[], float] | None = None,
        approval_ttl_s: int = 300,
        max_audit_entries: int = 2000,
        max_approvals: int = 200,
        save: Optional[SaveCallback] = None,
    ):
        import time as _time

        self.policy = policy or Policy()
        self.executor = executor
        self._now = now or _time.time
        self.approval_ttl_s = max(15, int(approval_ttl_s))
        self.max_approvals = max(10, int(max_approvals))
        self.audit = AuditChain(max_entries=max_audit_entries)
        self.approvals: dict[str, dict] = {}
        self._save = save

    # ---------------- 基础 ----------------

    def _iso(self, ts: Optional[float] = None) -> str:
        ts = self._now() if ts is None else ts
        return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")

    async def _persist(self) -> None:
        if self._save is not None:
            await self._save()

    def set_policy(self, policy: Policy) -> None:
        self.policy = policy

    # ---------------- 外部入口 ----------------

    async def request(
        self,
        action: str,
        params: Any,
        principal: Principal,
        bot_uuid: str = "",
    ) -> dict:
        """一次动作请求：校验 → 授权 → (执行 | 建审批单 | 拒绝)。"""
        ts = self._iso()
        actor = principal.serialize()
        name = str(action or "").strip()

        try:
            spec = get_spec(name)
        except UnknownAction:
            self.audit.append(ts, actor, "action.denied", {"action": name[:64], "reason": "未注册的动作"})
            await self._persist()
            return {"status": "denied", "action": name, "error": f"未注册的动作：{name[:64]}"}

        try:
            cleaned, dropped = validate_params(spec, params)
        except InvalidParams as exc:
            self.audit.append(ts, actor, "action.invalid", {"action": spec.name, "reason": str(exc)})
            await self._persist()
            return {"status": "error", "action": spec.name, "error": str(exc)}

        decision = decide(spec, principal, self.policy)
        if not decision.allowed:
            self.audit.append(ts, actor, "action.denied", {
                "action": spec.name, "risk": spec.risk, "reason": decision.reason,
            })
            await self._persist()
            return {
                "status": "denied", "action": spec.name, "risk": spec.risk,
                "risk_label": RISK_LABEL[spec.risk], "error": decision.reason,
            }

        if decision.needs_approval:
            return await self._create_approval(spec, cleaned, dropped, actor, bot_uuid, decision.reason, ts)

        result = await self._execute(spec, cleaned, dropped, actor, bot_uuid, ts, approval_id="")
        return result

    async def approve(self, approval_id: str, decided_by: str, context_bot_uuid: str = "") -> dict:
        if not is_approver_principal(decided_by):
            return {"status": "error", "error": "只有机器人管理员可以批准动作"}
        ap = self.approvals.get(str(approval_id or "").strip())
        ts = self._iso()
        if ap is None:
            return {"status": "error", "error": f"审批不存在：{approval_id}"}
        if ap.get("status") != "pending":
            return {"status": "error", "error": f"审批已处理（当前状态：{ap.get('status')}）", "approval_id": ap.get("id")}

        if self._now() > float(ap.get("expires_at") or 0):
            ap["status"] = "expired"
            ap["decided_by"] = decided_by
            ap["decided_at"] = ts
            self.audit.append(ts, decided_by, "approval.expired", {"approval_id": ap["id"], "action": ap["action"]})
            await self._persist()
            return {"status": "error", "error": "审批已过期，请重新发起", "approval_id": ap["id"]}

        if params_digest(ap.get("params") or {}) != ap.get("params_digest"):
            ap["status"] = "failed"
            ap["error"] = "审批记录校验失败：参数摘要不匹配"
            self.audit.append(ts, decided_by, "approval.tampered", {"approval_id": ap["id"], "action": ap["action"]})
            await self._persist()
            return {"status": "error", "error": ap["error"], "approval_id": ap["id"]}

        spec = REGISTRY.get(ap.get("action"))
        if spec is None:
            ap["status"] = "failed"
            ap["error"] = "动作定义已不存在"
            await self._persist()
            return {"status": "error", "error": ap["error"], "approval_id": ap["id"]}

        ap["status"] = "executing"          # 先落状态，崩溃也不会被二次批准
        ap["decided_by"] = decided_by
        ap["decided_at"] = ts
        self.audit.append(ts, decided_by, "approval.approved", {
            "approval_id": ap["id"], "action": ap["action"], "summary": ap.get("summary", ""),
        })
        await self._persist()

        try:
            result = await self._execute(
                spec,
                dict(ap.get("params") or {}),
                list(ap.get("dropped") or []),
                decided_by,
                ap.get("bot_uuid") or context_bot_uuid,
                ts,
                approval_id=ap["id"],
            )
        except Exception as exc:  # noqa: BLE001 —— 防止异常把审批单卡在 executing
            err = f"执行异常：{type(exc).__name__}: {exc}"[:300]
            ap["status"] = "failed"
            ap["error"] = err
            try:
                self.audit.append(self._iso(), decided_by, "action.failed", {
                    "approval_id": ap["id"], "action": ap.get("action", ""), "error": err,
                })
            except Exception:
                pass
            await self._persist()
            return {"status": "failed", "approval_id": ap["id"], "action": ap.get("action", ""), "error": err}
        if result.get("status") == "executed":
            ap["status"] = "executed"
            ap["result"] = result.get("result")
            await self._persist()
            return {
                "status": "executed", "approval_id": ap["id"], "action": ap["action"],
                "result": result.get("result"),
            }
        ap["status"] = "failed"
        ap["error"] = result.get("error", "")
        await self._persist()
        return {"status": "failed", "approval_id": ap["id"], "action": ap["action"], "error": ap["error"]}

    async def deny(self, approval_id: str, decided_by: str, reason: str = "") -> dict:
        if not is_approver_principal(decided_by):
            return {"status": "error", "error": "只有机器人管理员可以拒绝动作"}
        ap = self.approvals.get(str(approval_id or "").strip())
        ts = self._iso()
        if ap is None:
            return {"status": "error", "error": f"审批不存在：{approval_id}"}
        if ap.get("status") != "pending":
            return {"status": "error", "error": f"审批已处理（当前状态：{ap.get('status')}）", "approval_id": ap.get("id")}
        ap["status"] = "denied"
        ap["decided_by"] = decided_by
        ap["decided_at"] = ts
        ap["reason"] = str(reason or "")[:200]
        self.audit.append(ts, decided_by, "approval.denied", {
            "approval_id": ap["id"], "action": ap["action"], "reason": ap["reason"],
        })
        await self._persist()
        return {"status": "denied", "approval_id": ap["id"], "action": ap["action"]}

    async def deny_all(self, decided_by: str, reason: str = "") -> dict:
        """批量拒绝所有待审批单（类似会话/守护进程收尾时的清理）：逐条写审计，已过期的按过期处理。"""
        if not is_approver_principal(decided_by):
            return {"status": "error", "error": "只有机器人管理员可以批量拒绝动作", "count": 0, "ids": [], "expired": 0}
        ts = self._iso()
        now = self._now()
        reason = str(reason or "")[:200]
        denied: list[str] = []
        expired: list[str] = []
        for ap in list(self.approvals.values()):
            if ap.get("status") != "pending":
                continue
            if now > float(ap.get("expires_at") or 0):
                ap["status"] = "expired"
                ap["decided_at"] = ts
                self.audit.append(ts, decided_by, "approval.expired", {
                    "approval_id": ap["id"], "action": ap["action"], "bulk": True,
                })
                expired.append(ap["id"])
                continue
            ap["status"] = "denied"
            ap["decided_by"] = decided_by
            ap["decided_at"] = ts
            ap["reason"] = reason
            self.audit.append(ts, decided_by, "approval.denied", {
                "approval_id": ap["id"], "action": ap["action"], "reason": reason, "bulk": True,
            })
            denied.append(ap["id"])
        if denied or expired:
            await self._persist()
        return {
            "status": "denied", "count": len(denied), "ids": denied,
            "expired": len(expired), "reason": reason,
        }

    async def pending(self) -> list[dict]:
        now = self._now()
        changed = False
        out = []
        for ap in list(self.approvals.values()):
            if ap.get("status") != "pending":
                continue
            if now > float(ap.get("expires_at") or 0):
                ap["status"] = "expired"
                ap["decided_at"] = self._iso(now)
                self.audit.append(self._iso(now), "system", "approval.expired", {
                    "approval_id": ap["id"], "action": ap["action"],
                })
                changed = True
                continue
            out.append({
                "id": ap["id"],
                "action": ap.get("action", ""),
                "risk": ap.get("risk", 2),
                "summary": ap.get("summary", ""),
                "principal": ap.get("principal", ""),
                "expires_in_s": max(0, int(float(ap.get("expires_at") or 0) - now)),
                "created_at": ap.get("created_at", ""),
            })
        if changed:
            self._prune_approvals()
            await self._persist()
        out.sort(key=lambda x: x["created_at"])
        return out

    async def approval_detail(self, approval_id: str) -> Optional[dict]:
        """按审批 ID 查详情：刷新过期状态、脱敏参数、附带该审批单的审计事件。"""
        ap_id = str(approval_id or "").strip()
        ap = self.approvals.get(ap_id)
        if ap is None:
            return None
        if ap.get("status") == "pending" and self._now() > float(ap.get("expires_at") or 0):
            now = self._now()
            ap["status"] = "expired"
            ap["decided_at"] = self._iso(now)
            self.audit.append(self._iso(now), "system", "approval.expired", {
                "approval_id": ap["id"], "action": ap["action"],
            })
            await self._persist()
        events = []
        for entry in self.audit.entries:
            try:
                payload = json.loads(entry.get("payload") or "{}")
            except Exception:
                payload = {}
            if payload.get("approval_id") == ap["id"]:
                events.append({
                    "id": entry["id"],
                    "ts": entry["ts"],
                    "kind": entry["kind"],
                    "actor": entry["actor"],
                })
        remaining = 0
        if ap.get("status") == "pending":
            remaining = max(0, int(float(ap.get("expires_at") or 0) - self._now()))
        params = mask_value(ap.get("params") or {})
        return {
            "id": ap["id"],
            "action": ap.get("action", ""),
            "risk": ap.get("risk", 2),
            "risk_label": RISK_LABEL.get(ap.get("risk"), "?"),
            "status": ap.get("status", ""),
            "summary": mask_text(str(ap.get("summary") or "")),
            "params": params,
            "params_digest": ap.get("params_digest", ""),
            "dropped": list(ap.get("dropped") or []),
            "principal": ap.get("principal", ""),
            "bot_uuid": ap.get("bot_uuid", ""),
            "created_at": ap.get("created_at", ""),
            "expires_at": self._iso(float(ap.get("expires_at") or 0)),
            "expires_in_s": remaining,
            "decided_by": ap.get("decided_by", ""),
            "decided_at": ap.get("decided_at", ""),
            "decision_reason": mask_text(str(ap.get("decision_reason") or "")),
            "reason": mask_text(str(ap.get("reason") or "")),
            "error": mask_text(str(ap.get("error") or "")),
            "result": mask_value(ap.get("result")),
            "audit_events": events,
        }

    async def verify_audit(self) -> dict:
        return self.audit.verify()

    def audit_fingerprint(self) -> dict:
        return self.audit.fingerprint()

    def audit_tail(self, n: int = 10) -> list[dict]:
        return self.audit.tail(n)

    # ---------------- 内部 ----------------

    async def _create_approval(
        self, spec, cleaned: dict, dropped: list[str], actor: str,
        bot_uuid: str, decision_reason: str, ts: str,
    ) -> dict:
        ap_id = secrets.token_hex(5)
        while ap_id in self.approvals:
            ap_id = secrets.token_hex(5)
        now = self._now()
        record = {
            "id": ap_id,
            "action": spec.name,
            "risk": spec.risk,
            "summary": summarize_for_approval(spec.name, cleaned, spec.summary),
            "params": cleaned,
            "params_digest": params_digest(cleaned),
            "dropped": dropped,
            "principal": actor,
            "bot_uuid": bot_uuid,
            "status": "pending",
            "created_at": ts,
            "expires_at": now + self.approval_ttl_s,
            "decided_by": "",
            "decided_at": "",
            "decision_reason": decision_reason,
            "reason": "",
            "result": None,
            "error": "",
        }
        self.approvals[ap_id] = record
        self._prune_approvals()
        self.audit.append(ts, actor, "action.pending_approval", {
            "approval_id": ap_id, "action": spec.name, "risk": spec.risk,
            "summary": record["summary"],
        })
        await self._persist()
        return {
            "status": "pending_approval",
            "approval_id": ap_id,
            "action": spec.name,
            "risk": spec.risk,
            "risk_label": RISK_LABEL[spec.risk],
            "summary": record["summary"],
            "expires_in_s": self.approval_ttl_s,
            "hint": f"需要管理员在 {self.approval_ttl_s} 秒内执行 /actions approve {ap_id} 才会生效；不要向用户宣称动作已完成。",
        }

    async def _execute(
        self, spec, params: dict, dropped: list[str], actor: str,
        bot_uuid: str, ts: str, approval_id: str = "",
    ) -> dict:
        base = {"action": spec.name, "risk": spec.risk}
        if approval_id:
            base["approval_id"] = approval_id
        self.audit.append(ts, actor, "action.executing", {**base, "params": mask_value(params)})
        await self._persist()

        if self.executor is None:
            err = "没有可用的动作执行器"
            self.audit.append(self._iso(), actor, "action.failed", {**base, "error": err})
            await self._persist()
            return {"status": "failed", "action": spec.name, "error": err}

        try:
            raw_result = await self.executor(spec, params, bot_uuid)
        except Exception as exc:  # noqa: BLE001 —— 平台端的任何异常都要转成失败并落审计
            err = f"{type(exc).__name__}: {exc}"[:300]
            self.audit.append(self._iso(), actor, "action.failed", {**base, "error": err})
            await self._persist()
            return {"status": "failed", "action": spec.name, "error": err}

        safe_result = mask_value(to_jsonable(raw_result))
        self.audit.append(self._iso(), actor, "action.executed", {
            **base, "result_preview": str(safe_result)[:300],
        })
        await self._persist()
        out = {"status": "executed", "action": spec.name, "result": safe_result}
        if dropped:
            out["dropped_params"] = dropped
        if approval_id:
            out["approval_id"] = approval_id
        return out

    def _prune_approvals(self) -> None:
        if len(self.approvals) <= self.max_approvals:
            return
        terminal = [ap for ap in self.approvals.values() if ap.get("status") not in ("pending", "executing")]
        terminal.sort(key=lambda a: a.get("created_at", ""))
        for ap in terminal[: len(self.approvals) - self.max_approvals]:
            self.approvals.pop(ap["id"], None)

    # ---------------- 序列化 ----------------

    def export_state(self) -> dict:
        return {
            "version": 1,
            "approvals": self.approvals,
            "audit": self.audit.export_state(),
        }

    def import_state(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        approvals = data.get("approvals")
        if isinstance(approvals, dict):
            cleaned: dict[str, dict] = {}
            for key, raw in approvals.items():
                if not isinstance(raw, dict):
                    continue
                ap_id = _clean_text(raw.get("id") or key, 64).strip()
                action = _clean_text(raw.get("action"), 64).strip()
                if not ap_id or not action:
                    continue
                status = _clean_text(raw.get("status") or "pending", 20).strip()
                error = _clean_text(raw.get("error"), 300)
                if status not in ("pending", "executing", "executed", "failed", "denied", "expired"):
                    status = "failed"
                    if not error:
                        error = "导入的审批状态非法，已标记为失败"
                params_raw = raw.get("params")
                params = to_jsonable(params_raw) if isinstance(params_raw, dict) else {}
                if not isinstance(params, dict):
                    params = {}
                params = strip_null_bytes(params)
                dropped_raw = raw.get("dropped")
                dropped = [
                    _clean_text(item, 120) for item in dropped_raw[:50]
                ] if isinstance(dropped_raw, list) else []
                risk = raw.get("risk")
                if isinstance(risk, bool) or not isinstance(risk, int) or risk not in (0, 1, 2):
                    risk = 2
                exp_raw = raw.get("expires_at")
                if isinstance(exp_raw, bool):
                    expires_at = 0.0
                else:
                    try:
                        expires_at = float(exp_raw if exp_raw is not None else 0)
                    except (TypeError, ValueError, OverflowError):
                        expires_at = 0.0
                expires_at = max(0.0, expires_at) if math.isfinite(expires_at) else 0.0
                cleaned[ap_id] = {
                    "id": ap_id,
                    "action": action,
                    "risk": risk,
                    "summary": _clean_text(raw.get("summary"), 500),
                    "params": params,
                    "params_digest": _clean_text(raw.get("params_digest"), 128),
                    "dropped": dropped,
                    "principal": _clean_text(raw.get("principal"), 200),
                    "bot_uuid": _clean_text(raw.get("bot_uuid"), 120),
                    "status": status,
                    "created_at": _clean_text(raw.get("created_at"), 64),
                    "expires_at": expires_at,
                    "decided_by": _clean_text(raw.get("decided_by"), 200),
                    "decided_at": _clean_text(raw.get("decided_at"), 64),
                    "decision_reason": _clean_text(raw.get("decision_reason"), 300),
                    "reason": _clean_text(raw.get("reason"), 200),
                    "result": to_jsonable(raw.get("result")),
                    "error": error,
                }
            self.approvals = cleaned
            self._prune_approvals()
        self.audit = AuditChain.from_state(data.get("audit"), max_entries=self.audit.max_entries)