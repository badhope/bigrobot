"""BigRobot Actions —— 从 BigRobot（badhope/bigrobot）移植的「动作风险分级 + 审批 + 审计」插件。

三件事：
1. 动作注册表 + 参数白名单：把 LangBot 4.12 适配器实际支持的平台 API 整理成 31 个动作，
   按 L0 只读 / L1 可逆写 / L2 破坏性 分级；支持 18 种 LangBot 协议，auto 跟随当前机器人，
   也可在配置或 /actions protocol 里切换（OneBot 专有动作与群名片同步仅在 OneBot v11 生效）；
2. 授权与审批：Agent 工具调用按「部署档位 × 触发者」判定；L2 动作永远进审批单，管理员
   `/actions approve <id>` 后才会一次性执行；
3. 审计哈希链：每次请求、拒绝、执行、批准、失败都写入 sha256 链式审计（存插件 KV），
   `/actions audit --verify` 可校验是否被改动。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time

_PLUGIN_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

from langbot_plugin.api.definition.plugin import BasePlugin

from bigrobot_actions_core.config import load_config
from bigrobot_actions_core.authz import (
    PRINCIPAL_ADMIN,
    PRINCIPAL_QQ,
    Principal,
    policy_from_config,
)
from bigrobot_actions_core.executor import PlatformExecutor
from bigrobot_actions_core.protocols import (
    ResolvedProtocol,
    protocol_catalog_text,
    protocol_from_user,
    protocol_mode_label,
    resolve_protocol,
)
from bigrobot_actions_core.group_card import (
    format_sync_result,
    sync_group_cards as sync_group_cards_api,
)
from bigrobot_actions_core.registry import (
    FORCED_APPROVAL_ALWAYS,
    RISK_LABEL,
    catalog,
    risk_summary,
)
from bigrobot_actions_core.service import ActionService

logger = logging.getLogger(__name__)

STATE_KEY = "bigrobot_actions_state_v1"
CARD_SYNC_KEY = "bigrobot_actions_card_sync_v1"
PROTOCOL_KEY = "bigrobot_actions_protocol_v1"


def _safe_nonneg_int(value, default: int = 0) -> int:
    """把持久化里可能被写脏的计数/时间戳转成非负整数；布尔、NaN、对象都回退默认值。"""
    if isinstance(value, bool):
        return default
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if n != n or n in (float("inf"), float("-inf")):
        return default
    try:
        return max(0, int(n))
    except (OverflowError, ValueError):
        return default


def principal_from_context(context) -> Principal:
    """从命令/事件上下文取触发者：privilege>=2 视为管理员，否则按 QQ。"""
    sender = str(getattr(context, "sender_id", "") or "")
    try:
        privilege = int(getattr(context, "privilege", 0) or 0)
    except (TypeError, ValueError):
        privilege = 0
    if privilege >= 2:
        return Principal(PRINCIPAL_ADMIN, sender or "admin")
    return Principal(PRINCIPAL_QQ, sender)


def principal_from_session(session) -> Principal:
    """LLM 工具调用：trigger = agent@qq:<sender_id>。"""
    sender = str(getattr(session, "sender_id", "") or "")
    origin = Principal(PRINCIPAL_QQ, sender) if sender else None
    return Principal("agent", "", origin=origin)


class BigRobotActionsPlugin(BasePlugin):
    def __init__(self):
        super().__init__()
        self.service = ActionService(save=self._save_state)
        self.tool_enabled = True
        self._state_loaded = False
        self._storage_failed = False
        self.auto_sync_group_card = True
        self.group_card_name = "BigRobot"
        self._card_sync_lock = asyncio.Lock()
        self._card_sync_state: dict = {}
        self._card_sync_task = None
        self.protocol_mode = "auto"
        self.protocol_override = ""
        self._protocol_loaded = False

    # ------------------------------------------------------------------ lifecycle

    async def initialize(self) -> None:
        self.sync_config()

    def sync_config(self) -> None:
        raw = self.get_config() or {}
        cfg = load_config(raw)
        self.tool_enabled = cfg.tool_enabled
        policy = policy_from_config(raw, FORCED_APPROVAL_ALWAYS)
        self.service.set_policy(policy)
        self.service.approval_ttl_s = cfg.approval_ttl_s
        self.service.audit.max_entries = cfg.max_audit_entries
        self.service.audit.trim()
        self.auto_sync_group_card = cfg.auto_sync_group_card
        self.group_card_name = cfg.group_card_name
        prev_protocol = getattr(self, "protocol_mode", "auto")
        self.protocol_mode = cfg.protocol
        # 协议配置从非 OneBot 切回 OneBot 时，之前“跳过”的群名片同步应允许重试
        if prev_protocol != self.protocol_mode and isinstance(self._card_sync_state, dict)                 and self._card_sync_state.get("skipped"):
            self._card_sync_state = {}

    async def ensure_ready(self) -> None:
        self.sync_config()
        if not self._state_loaded:
            self._state_loaded = True
            await self.load_state()
            await self._load_card_sync_state()
        if not self._protocol_loaded:
            self._protocol_loaded = True
            await self._load_protocol_override()
        # 每次刷新执行器：宿主代理对象/测试替身可能被替换
        self.service.executor = PlatformExecutor(
            self.call_platform_api,
            self.send_message,
            protocol_resolver=self._resolve_bot_protocol,
        )

    # ------------------------------------------------------------------ storage

    async def _save_state(self) -> None:
        await self.persist()

    async def load_state(self) -> None:
        try:
            raw = await self.get_plugin_storage(STATE_KEY)
        except Exception as e:  # 权限未授予 / 无 Host（单测）
            logger.info("bigrobot-actions: no plugin state loaded (%s)", e)
            return
        if not raw:
            return
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            data = json.loads(text)
        except Exception:
            logger.warning("bigrobot-actions: plugin state is not valid JSON, ignored")
            return
        self.service.import_state(data)

    async def _load_card_sync_state(self) -> None:
        try:
            raw = await self.get_plugin_storage(CARD_SYNC_KEY)
        except Exception:
            return
        if not raw:
            return
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            data = json.loads(text)
        except Exception:
            return
        if isinstance(data, dict):
            self._card_sync_state = data

    async def _load_protocol_override(self) -> None:
        try:
            raw = await self.get_plugin_storage(PROTOCOL_KEY)
        except Exception:
            return
        if not raw:
            return
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
        except Exception:
            return
        parsed = protocol_from_user(text)
        if parsed is not None:
            self.protocol_override = parsed

    def effective_protocol_mode(self) -> str:
        return self.protocol_override or self.protocol_mode

    async def set_protocol_override(self, value: str) -> tuple[bool, str]:
        """管理员运行时切换协议：auto / 协议 key / 别名；reset 清除覆盖回到配置值。"""
        raw = str(value or "").strip()
        if raw.lower() in ("reset", "clear", "清除", "默认", "恢复"):
            self.protocol_override = ""
        else:
            parsed = protocol_from_user(raw)
            if parsed is None:
                return False, f"不认识的协议：{raw}（可用 /actions protocol 查看列表）"
            self.protocol_override = parsed
        try:
            await self.set_plugin_storage(PROTOCOL_KEY, self.protocol_override.encode("utf-8"))
        except Exception as e:
            logger.info("bigrobot-actions: protocol override not persisted: %s", e)
        # 切到 OneBot 后应能重新尝试群名片同步；清掉之前因协议不支持留下的 skipped 状态
        if isinstance(self._card_sync_state, dict) and self._card_sync_state.get("skipped"):
            self._card_sync_state = {}
            try:
                await self.set_plugin_storage(CARD_SYNC_KEY, b"{}")
            except Exception as e:
                logger.info("bigrobot-actions: reset skipped card-sync state failed: %s", e)
        if self.protocol_override:
            return True, f"已切换本插件协议为 {protocol_mode_label(self.protocol_override)}。"
        return True, f"已清除运行时协议覆盖，回到插件配置：{protocol_mode_label(self.protocol_mode)}。"

    async def _resolve_bot_protocol(self, bot_uuid: str) -> ResolvedProtocol:
        adapter = ""
        try:
            for b in await self.get_bots():
                if isinstance(b, dict) and str(b.get("uuid", "")) == str(bot_uuid):
                    adapter = str(b.get("adapter") or "")
                    break
        except Exception:
            pass
        return resolve_protocol(self.effective_protocol_mode(), adapter)

    async def protocol_status_text(self, bot_uuid: str = "") -> str:
        detected: list[tuple[str, str]] = []
        adapter = ""
        try:
            for b in await self.get_bots():
                if not isinstance(b, dict):
                    continue
                uid = str(b.get("uuid", "") or "")
                ad = str(b.get("adapter") or "")
                detected.append((uid, ad))
                if str(bot_uuid) and uid == str(bot_uuid):
                    adapter = ad
        except Exception:
            pass
        current = resolve_protocol(self.effective_protocol_mode(), adapter)
        return protocol_catalog_text(self.protocol_mode, self.protocol_override, current, detected)

    def _card_sync_done(self) -> bool:
        st = self._card_sync_state
        if str(st.get("card", "")) != self.group_card_name:
            return False
        if st.get("skipped") is True:
            return _safe_nonneg_int(st.get("at")) > 0
        # 做过一轮且在至少一个群生效即算完成。个别群是普通成员改不了名片，
        # 以前 failed>0 会被当成没做过，导致每条群消息都全量 set_group_card 一遍，
        # 对 QQ 来说就是一串明显的机械 API 痕迹。失败群留给管理员手动重跑。
        if _safe_nonneg_int(st.get("at")) <= 0:
            return False
        ok = _safe_nonneg_int(st.get("ok"))
        failed = _safe_nonneg_int(st.get("failed"))
        return ok > 0 or failed == 0

    async def maybe_auto_sync_group_cards(self) -> dict | None:
        """在消息事件（有 run scope）里补一次群名片同步；做过就跳过。"""
        if not self.auto_sync_group_card:
            return None
        await self.ensure_ready()
        if self._card_sync_done():
            return None
        if self._card_sync_lock.locked():
            return None
        try:
            return await self.sync_group_cards(self.group_card_name)
        except Exception as e:
            logger.info("bigrobot-actions: 群名片自动同步暂未成功，跳过：%s", e)
            return None

    async def sync_group_cards(self, card_name: str | None = None) -> dict:
        """给所有群设置机器人群名片，并记录最近一次结果。"""
        await self.ensure_ready()
        name = str(card_name or self.group_card_name or "BigRobot").strip() or "BigRobot"
        async with self._card_sync_lock:
            bots = await self.get_bots()
            res = await sync_group_cards_api(
                self.call_platform_api,
                bots,
                name,
                protocol_mode=self.effective_protocol_mode(),
            )
            res["at"] = int(time.time())
            self._card_sync_state = res
            try:
                await self.set_plugin_storage(
                    CARD_SYNC_KEY,
                    json.dumps(res, ensure_ascii=False, default=str).encode("utf-8"),
                )
            except Exception as e:
                logger.info("bigrobot-actions: 群名片同步结果未写入 storage：%s", e)
            return res

    def format_card_sync(self, res: dict | None = None) -> str:
        return format_sync_result(res if res is not None else self._card_sync_state)

    async def persist(self) -> None:
        payload = self.service.export_state()
        try:
            await self.set_plugin_storage(
                STATE_KEY,
                json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"),
            )
            self._storage_failed = False
        except Exception as e:
            first_fail = not self._storage_failed
            self._storage_failed = True
            if first_fail:
                logger.warning(
                    "bigrobot-actions: 保存状态失败（是否未授予 storage.plugin 权限？）: %s", e
                )

    # ------------------------------------------------------------------ tool entry

    async def run_tool(self, action: str, params, session, *, raw_params: bool = False) -> str:
        """LLM 工具调用入口：返回 JSON 字符串。"""
        await self.ensure_ready()
        if not self.tool_enabled:
            return json.dumps({"status": "denied", "error": "动作工具已在插件配置中关闭"}, ensure_ascii=False)
        if raw_params and isinstance(params, str):
            try:
                params = json.loads(params) if params.strip() else {}
            except Exception:
                return json.dumps({"status": "error", "error": "params 不是合法的 JSON 对象"}, ensure_ascii=False)
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return json.dumps({"status": "error", "error": "params 必须是 JSON 对象"}, ensure_ascii=False)
        principal = principal_from_session(session)
        bot_uuid = str(getattr(session, "bot_uuid", "") or "")
        result = await self.service.request(action, params, principal, bot_uuid)
        return json.dumps(result, ensure_ascii=False, default=str)

    # ------------------------------------------------------------------ ops text

    def status_text(self) -> str:
        policy = self.service.policy
        risk = risk_summary()
        lines = ["动作风控（BigRobot Actions）状态"]
        lines.append(
            f"· 动作注册表：共 {sum(risk.values())} 个（L0 只读 {risk['L0']} / L1 可逆写 {risk['L1']} / L2 破坏性 {risk['L2']}）"
        )
        lines.append(
            f"· 部署档位：T{policy.deployment_tier}"
            + ("（已允许 T3 自治）" if policy.deployment_tier == 3 and policy.allow_tier3 else "（T3 未解锁，按 T1 生效）" if policy.deployment_tier == 3 else "")
        )
        lines.append(
            f"· L2 破坏性动作审批：{'开' if policy.l2_enabled else '关（L2 一律拒绝）'}"
            f"；审批有效期 {self.service.approval_ttl_s}s"
        )
        lines.append(
            f"· 被授权 QQ：{', '.join(sorted(policy.authorized_qq)) or '未配置'}"
            f"；T1 白名单：{', '.join(sorted(policy.t1_allowlist)) or '无'}"
        )
        lines.append(f"· LLM 工具入口：{'开' if self.tool_enabled else '关'}")
        mode_line = protocol_mode_label(self.protocol_mode)
        if self.protocol_override:
            mode_line += f"；运行时覆盖：{protocol_mode_label(self.protocol_override)}"
        lines.append(f"· 协议：{mode_line}")
        st = self._card_sync_state
        if st:
            lines.append(f"· {self.format_card_sync(st).replace(chr(10), ' ')}")
        else:
            lines.append(f"· 群名片同步：尚未同步（目标：{self.group_card_name}）")
        pending = sum(1 for a in self.service.approvals.values() if a.get("status") == "pending")
        lines.append(f"· 待审批：{pending} 条；审计记录：{len(self.service.audit)} 条")
        return "\n".join(lines)

    def format_pending(self, items: list[dict]) -> str:
        if not items:
            return "当前没有待审批的动作。"
        lines = [f"待审批动作（{len(items)} 条）："]
        for it in items:
            lines.append(
                f"· {it['id']} | {it['action']}（{RISK_LABEL.get(it['risk'], '?')}）| {it['summary']} | "
                f"发起人 {it['principal']} | {it['expires_in_s']}s 后过期"
            )
        lines.append("批准：/actions approve <id>　拒绝：/actions deny <id>　详情：/actions show <id>　全部拒绝：/actions clear [原因]")
        return "\n".join(lines)

    def format_approval_detail(self, detail: dict) -> str:
        status_labels = {
            "pending": "待审批", "executing": "执行中", "executed": "已执行",
            "failed": "执行失败", "denied": "已拒绝", "expired": "已过期",
        }
        st = detail.get("status", "")
        lines = [f"审批单 {detail.get('id', '')} · {status_labels.get(st, st)}"]
        lines.append(f"· 动作：{detail.get('action', '')}（{detail.get('risk_label', '?')}）")
        lines.append(f"· 摘要：{detail.get('summary', '')}")
        if detail.get("principal"):
            lines.append(f"· 发起人：{detail['principal']}")
        lines.append(f"· 创建：{detail.get('created_at', '')}")
        if st == "pending":
            lines.append(f"· 剩余有效期：{detail.get('expires_in_s', 0)}s")
        else:
            lines.append(f"· 到期：{detail.get('expires_at', '')}")
        if detail.get("decided_by"):
            who = f"{detail['decided_by']}"
            if detail.get("decided_at"):
                who += f" @ {detail['decided_at']}"
            lines.append(f"· 处理人：{who}")
        if detail.get("reason"):
            lines.append(f"· 拒绝原因：{detail['reason']}")
        if detail.get("error"):
            lines.append(f"· 错误：{detail['error']}")
        if detail.get("result") is not None:
            result_text = json.dumps(detail["result"], ensure_ascii=False, default=str)
            if len(result_text) > 500:
                result_text = result_text[:500] + "…（已截断）"
            lines.append(f"· 执行结果：{result_text}")
        params_text = json.dumps(detail.get("params") or {}, ensure_ascii=False, default=str)
        if len(params_text) > 600:
            params_text = params_text[:600] + "…（已截断）"
        lines.append(f"· 参数（已脱敏）：{params_text}")
        if detail.get("dropped"):
            lines.append(f"· 已忽略未声明参数：{', '.join(detail['dropped'])}")
        if detail.get("params_digest"):
            lines.append(f"· 参数摘要：{detail['params_digest'][:16]}…")
        events = detail.get("audit_events") or []
        if events:
            lines.append(f"· 审计记录（{len(events)} 条）：")
            for e in events[-6:]:
                lines.append(f"  - #{e['id']} {e['ts']} [{e['kind']}] {e['actor']}")
        if st == "pending":
            lines.append(f"批准：/actions approve {detail.get('id', '')}　拒绝：/actions deny {detail.get('id', '')} [原因]")
        return "\n".join(lines)

    def format_catalog(self) -> str:
        lines = ["动作目录（L0 只读 / L1 可逆写 / L2 破坏性=需审批）"]
        for item in catalog():
            mark = "需审批" if item["requires_approval"] else item["risk_label"]
            args = f" 参数: {', '.join(item['args'])}" if item["args"] else ""
            lines.append(f"· [{mark}] {item['name']} — {item['summary']}{args}")
        return "\n".join(lines)

    def format_audit(self, tail: list[dict]) -> str:
        if not tail:
            return "审计链为空。"
        lines = [f"最近 {len(tail)} 条审计记录："]
        for e in tail:
            payload = e.get("payload") or {}
            action = payload.get("action") or payload.get("approval_id") or ""
            extra = payload.get("reason") or payload.get("error") or ""
            lines.append(f"· #{e['id']} {e['ts']} [{e['kind']}] {e['actor']} {action} {extra}".rstrip())
        return "\n".join(lines)