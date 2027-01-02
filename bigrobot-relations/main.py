"""BigRobot Relations —— 群友印象与认人记忆插件。

解决的问题：LangBot 的多轮上下文和 LongTermMemory 都是按会话隔离的，机器人知道
「这个群聊过什么」，却不一定分得清「现在跟我说话的是谁、他有什么长期偏好、外号叫什么」。
本插件补上这一层很轻的群友关系记忆：

1. 自动认人：群消息到来时记下群昵称、群名与当前说话人（不存聊天原文）；
2. 印象卡：群友可用 /印象 加/外号/删/清空 管理自己的资料，管理员可维护群备注；
3. 模型工具 remember_peer：用户明确让「记住…」或说出稳定偏好时由模型落库；
4. PromptPreProcessing 时注入一段紧凑的「群友印象」内部参考，让机器人自然叫出昵称/外号；
5. 多协议：auto 跟随当前机器人协议；OneBot v11 走 NapCat HTTP 拉群历史，Telegram /
   Discord / 飞书等协议自动回退到本插件本地记录的最近群聊（/印象 协议 可切换）。

隐私与控制：不保存消息正文；备注禁止手机号/身份证/密码等隐私与提示词注入内容；
任何群友都能清空自己的印象卡；状态随插件存储持久化，重启不丢。
"""
from __future__ import annotations

import asyncio
import glob
import ipaddress
import json
import logging
import os
import re
import sys
import urllib.error
import urllib.request

_PLUGIN_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

from langbot_plugin.api.definition.plugin import BasePlugin

from bigrobot_relations_core.config import as_int, load_config
from bigrobot_relations_core.history import (
    HISTORY_LIMIT_MAX,
    format_history_messages,
)
from bigrobot_relations_core.protocols import (
    ResolvedProtocol,
    load_protocol_mode,
    protocol_catalog_text,
    protocol_from_user,
    protocol_mode_label,
    resolve_protocol,
)
from bigrobot_relations_core.store import (
    MAX_INJECT_CHARS,
    MAX_NOTES,
    MAX_RECENT_MESSAGES,
    RelationsStore,
    _plain,
    _s,
)

logger = logging.getLogger(__name__)

STATE_KEY = "bigrobot_relations_state_v1"
PROTOCOL_KEY = "bigrobot_relations_protocol_v1"
RELATIONS_MARKER = "【群友印象｜内部参考"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """禁止 OneBot HTTP 客户端跟随重定向，避免把 Authorization 带到其它主机。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# 显式空 ProxyHandler：忽略环境变量里的 http_proxy，防止带 Bearer token 的本地 OneBot 请求被代理走。
_ONEBOT_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoRedirectHandler(),
)

_HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def _normalize_onebot_host(raw: str) -> str:
    """校验 NapCat HTTP 监听主机并规范化；非法返回空串。"""
    host = str(raw or "").strip()
    if not host:
        return ""
    if host in ("0.0.0.0", "::", "[::]"):
        return "127.0.0.1"
    if host.startswith("[") or host.endswith("]"):
        if not (host.startswith("[") and host.endswith("]")):
            return ""
        inner = host[1:-1]
        if not inner or "%" in inner:
            return ""
        try:
            ipaddress.IPv6Address(inner)
        except ValueError:
            return ""
        return f"[{inner}]"
    if ":" in host:
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            return ""
        return f"[{host}]"
    if len(host) > 253:
        return ""
    labels = host.split(".")
    if not labels or any(not _HOST_LABEL_RE.match(label) for label in labels):
        return ""
    return host


def _session_identity(session) -> tuple[str, str, bool]:
    """从 provider Session / ExecuteContext.session 取 (scope_id, user_id, is_group)。

    群聊：launcher_id = 群号，sender_id = 发言人；
    私聊：launcher_id = 对方 QQ（与事件注入的 session_key 保持一致，用 launcher_id）。
    """
    lt = _plain(getattr(session, "launcher_type", ""))
    launcher_id = _s(getattr(session, "launcher_id", ""))
    sender_id = _s(getattr(session, "sender_id", ""))
    if lt == "group":
        return launcher_id, (sender_id or launcher_id), True
    uid = launcher_id or sender_id
    return f"person_{uid}", uid, False


class BigRobotRelationsPlugin(BasePlugin):
    """群友印象插件。"""

    def __init__(self):
        super().__init__()
        self.store = RelationsStore()
        self._state_loaded = False
        self._storage_failed = False
        self._dirty = False
        self._pending_flush: asyncio.Task | None = None

        self.inject_enabled = True
        self.auto_learn_names = True
        self.max_other_peers = 6
        self.max_inject_chars = MAX_INJECT_CHARS
        self.max_notes = MAX_NOTES
        self.recent_context_enabled = True
        self.recent_context_max_messages = MAX_RECENT_MESSAGES
        self.history_fetch_enabled = True
        self.history_fetch_max_messages = HISTORY_LIMIT_MAX
        self.onebot_config_dir = os.environ.get("BIGROBOT_ONEBOT_CONFIG_DIR", "").strip()
        self.bot_ids: set[str] = {"1000001"}
        self.protocol_mode = "auto"
        self.protocol_override = ""
        self._protocol_loaded = False

    # ------------------------------------------------------------------ lifecycle

    async def initialize(self) -> None:
        self.sync_config()

    async def on_installation_revoked(self, binding=None) -> None:
        """插件被停用/卸载/升级时取消尚未触发的延迟落盘任务（SDK 不会替我们回收后台任务）。"""
        task = self._pending_flush
        self._pending_flush = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    def sync_config(self) -> None:
        env_dir = os.environ.get("BIGROBOT_ONEBOT_CONFIG_DIR", "").strip()
        cfg = load_config(self.get_config(), env_dir)
        self.inject_enabled = cfg.inject_enabled
        self.auto_learn_names = cfg.auto_learn_names
        self.max_other_peers = cfg.max_other_peers
        self.max_inject_chars = cfg.max_inject_chars
        self.max_notes = cfg.max_notes
        self.recent_context_enabled = cfg.recent_context_enabled
        self.recent_context_max_messages = cfg.recent_context_max_messages
        self.history_fetch_enabled = cfg.history_fetch_enabled
        self.history_fetch_max_messages = cfg.history_fetch_max_messages
        self.onebot_config_dir = cfg.onebot_config_dir
        self.bot_ids = set(cfg.bot_ids)
        self.protocol_mode = cfg.protocol

    async def ensure_ready(self) -> None:
        self.sync_config()
        if not self._protocol_loaded:
            self._protocol_loaded = True
            await self._load_protocol_override()
        if self._state_loaded:
            return
        self._state_loaded = True
        await self.load_state()

    # ------------------------------------------------------------------ protocol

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
        raw = str(value or "").strip()
        if raw.lower() in ("reset", "clear", "清除", "默认", "恢复"):
            self.protocol_override = ""
        else:
            parsed = protocol_from_user(raw)
            if parsed is None:
                return False, f"不认识的协议：{raw}（可用 /印象 协议 查看列表）"
            self.protocol_override = parsed
        try:
            await self.set_plugin_storage(PROTOCOL_KEY, self.protocol_override.encode("utf-8"))
        except Exception as e:
            logger.info("bigrobot-relations: protocol override not persisted: %s", e)
        if self.protocol_override:
            return True, f"已切换本插件协议为 {protocol_mode_label(self.protocol_override)}。"
        return True, f"已清除运行时协议覆盖，回到插件配置：{protocol_mode_label(self.protocol_mode)}。"

    async def _adapter_for_bot(self, bot_uuid: str) -> str:
        if not bot_uuid:
            return ""
        try:
            get_bots = getattr(self, "get_bots", None)
            if not callable(get_bots):
                return ""
            bots = await get_bots()
        except Exception:
            return ""
        for b in bots or []:
            if isinstance(b, dict) and str(b.get("uuid", "")) == str(bot_uuid):
                return str(b.get("adapter") or "")
        return ""

    async def resolve_protocol_for_bot(self, bot_uuid: str = "") -> ResolvedProtocol:
        mode = self.effective_protocol_mode()
        if load_protocol_mode(mode, "auto") != "auto":
            return resolve_protocol(mode, "")
        adapter = await self._adapter_for_bot(bot_uuid) if bot_uuid else ""
        return resolve_protocol("auto", adapter)

    async def protocol_status_text(self, bot_uuid: str = "") -> str:
        detected: list[tuple[str, str]] = []
        adapter = ""
        try:
            get_bots = getattr(self, "get_bots", None)
            bots = await get_bots() if callable(get_bots) else []
            for b in bots or []:
                if not isinstance(b, dict):
                    continue
                uid = str(b.get("uuid", "") or "")
                ad = str(b.get("adapter") or "")
                detected.append((uid, ad))
                if str(bot_uuid) and uid == str(bot_uuid):
                    adapter = ad
            if not adapter and len(detected) == 1:
                adapter = detected[0][1]
        except Exception:
            pass
        current = resolve_protocol(self.effective_protocol_mode(), adapter)
        return protocol_catalog_text(self.protocol_mode, self.protocol_override, current, detected)

    # ------------------------------------------------------------------ storage

    async def load_state(self) -> None:
        try:
            raw = await self.get_plugin_storage(STATE_KEY)
        except Exception as e:  # 没授 storage.plugin 或无 Host（单测）
            logger.info("bigrobot-relations: no plugin state loaded (%s)", e)
            return
        if not raw:
            return
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            data = json.loads(text)
        except Exception:
            logger.warning("bigrobot-relations: state is not valid JSON, ignored")
            return
        self.store.load_dict(data)

    async def persist(self, *, force: bool = False) -> None:
        if not force and not self._dirty:
            return
        try:
            payload = json.dumps(self.store.to_dict(), ensure_ascii=False).encode("utf-8")
            await self.set_plugin_storage(STATE_KEY, payload)
            self._storage_failed = False
            self._dirty = False
        except Exception as e:
            first_fail = not self._storage_failed
            self._storage_failed = True
            if first_fail:
                logger.warning("bigrobot-relations: 保存状态失败（是否未授予 storage.plugin？）: %s", e)

    def _touch(self) -> None:
        self._dirty = True

    def schedule_persist(self) -> None:
        """普通消息只做合并延迟落盘，避免每条群消息都写一次插件存储。"""
        self._touch()
        try:
            if self._pending_flush is not None and not self._pending_flush.done():
                return
            self._pending_flush = asyncio.create_task(self._debounced_persist())
        except RuntimeError:
            # 没有运行中的事件循环（单测直接调用）时忽略，调用方可手动 persist
            self._pending_flush = None

    async def _debounced_persist(self) -> None:
        try:
            await asyncio.sleep(3.0)
        except asyncio.CancelledError:
            return
        await self.persist()

    # ------------------------------------------------------------------ events

    def record_group_message(self, group_id, user_id, name: str, group_name: str = "") -> None:
        gid, uid = _s(group_id), _s(user_id)
        if not gid or not uid:
            return
        name = _s(name) or f"群友{uid[-4:]}"
        skey = f"group_{gid}"
        if self.auto_learn_names:
            self.store.remember_member(gid, uid, name, group_name=group_name)
            self.store.note_seen(gid, uid)
        else:
            if group_name:
                self.store._ensure_group(gid, name=group_name)
        self.store.set_last_speaker(skey, uid, name)

    def record_recent_group(self, group_id, user_id, name: str, text: str, *, kind: str = "text") -> bool:
        if not self.recent_context_enabled:
            return False
        ok = self.store.record_recent_message(group_id, user_id, name, text, kind=kind)
        if ok:
            self._touch()
        return ok

    def build_user_context(self, skey: str) -> str:
        """当前轮要附在用户消息尾部的动态上下文（不动 system，保 prompt cache）。"""
        if not self.inject_enabled:
            return ""
        parts: list[str] = []
        rel = self.store.build_injection(
            skey, max_other=self.max_other_peers, max_chars=self.max_inject_chars
        )
        if rel:
            parts.append(rel)
        if self.recent_context_enabled and self.recent_context_max_messages > 0 and skey.startswith("group_"):
            gid = skey[len("group_"):]
            recent = self.store.build_recent_block(
                gid, limit=self.recent_context_max_messages,
            )
            if recent:
                parts.append(recent)
        return "\n\n".join(parts)

    def record_private_message(self, user_id, name: str) -> None:
        uid = _s(user_id)
        if not uid:
            return
        name = _s(name) or f"朋友{uid[-4:]}"
        scope = f"person_{uid}"
        if self.auto_learn_names:
            self.store.remember_member(scope, uid, name)
            self.store.note_seen(scope, uid)
        self.store.set_last_speaker(scope, uid, name)

    # ------------------------------------------------------------------ command operations

    async def add_self_note(self, scope_id, user_id, note: str) -> tuple[bool, str]:
        ok, msg = self.store.add_note(scope_id, user_id, note, max_notes=self.max_notes)
        if ok:
            await self.persist(force=True)
        return ok, msg

    async def add_self_alias(self, scope_id, user_id, alias: str) -> tuple[bool, str]:
        ok, msg = self.store.add_alias(scope_id, user_id, alias)
        if ok:
            await self.persist(force=True)
        return ok, msg

    async def remove_self_note(self, scope_id, user_id, index: int) -> tuple[bool, str]:
        ok, msg = self.store.remove_note(scope_id, user_id, index)
        if ok:
            await self.persist(force=True)
        return ok, msg

    async def clear_self(self, scope_id, user_id) -> bool:
        ok = self.store.clear_member(scope_id, user_id)
        if ok:
            await self.persist(force=True)
        return ok

    async def admin_add_peer_note(self, scope_id, query: str, note: str) -> tuple[bool, str]:
        target = self.store.find_member(scope_id, query)
        if target is None:
            q = _s(query)
            if q.isdigit():
                target = self.store.remember_member(scope_id, q, f"群友{q[-4:]}")
            else:
                return False, f"本群没找到「{query}」。可填 QQ 号或完整群昵称，也可直接填一个 QQ 号先建档。"
        ok, msg = self.store.add_note(scope_id, target["user_id"], note, max_notes=self.max_notes)
        if ok:
            await self.persist(force=True)
        return ok, msg if ok else f"没记上：{msg}"

    async def recall_memories(self, scope_id, query: str, limit: int = 6) -> list[dict]:
        items = self.store.search_memories(scope_id, query, limit=limit)
        if items:
            self._touch()
            await self.persist(force=True)
        return items

    async def recall_memories_tool(self, scope_id, query: str, limit: int = 6) -> str:
        items = await self.recall_memories(scope_id, query, limit)
        return json.dumps({
            "ok": True,
            "query": _s(query),
            "count": len(items),
            "items": items,
            "text": self.store.format_recall(items, query),
        }, ensure_ascii=False)

    async def admin_forget(self, scope_id, query: str) -> bool:
        target = self.store.find_member(scope_id, query)
        if target is None:
            return False
        ok = self.store.forget_member(scope_id, target["user_id"])
        if ok:
            await self.persist(force=True)
        return ok

    # ------------------------------------------------------------------ model tool

    async def remember_peer_tool(self, scope_id, user_id, note: str = "", alias: str = "") -> str:
        note = _s(note)
        alias = _s(alias)
        if not note and not alias:
            return json.dumps({"ok": False, "error": "note 和 alias 不能都为空"}, ensure_ascii=False)
        result: dict = {"ok": False}
        errors: list[str] = []
        saved_note = False
        saved_alias = False
        if note:
            ok, msg = self.store.add_note(scope_id, user_id, note, max_notes=self.max_notes)
            if ok:
                saved_note = True
                result["note"] = msg
            elif msg == "这句已经记过了":
                saved_note = True
                result["note"] = "already_remembered"
            else:
                errors.append(f"note: {msg}")
        if alias:
            ok, msg = self.store.add_alias(scope_id, user_id, alias)
            if ok:
                saved_alias = True
                result["alias"] = msg
            elif msg in ("这个外号已经记过了", "这就是你现在的群昵称"):
                saved_alias = True
                result["alias"] = "already_remembered"
            else:
                errors.append(f"alias: {msg}")
        if saved_note or saved_alias:
            await self.persist(force=True)
            result["ok"] = True
            result["scope"] = "当前说话人"
        if errors:
            result["error"] = "；".join(errors)
        if not result["ok"] and "error" not in result:
            result["error"] = "没记住"
        return json.dumps(result, ensure_ascii=False)

    # ------------------------------------------------------------------ on-demand history

    def _resolve_onebot_http(self) -> tuple[str, str]:
        if not self.onebot_config_dir:
            raise RuntimeError(
                "未配置 NapCat 配置目录：请在插件配置 onebot_config_dir 或设置环境变量 BIGROBOT_ONEBOT_CONFIG_DIR"
            )
        patterns = [
            os.path.join(self.onebot_config_dir, f"onebot11_{bid}.json") for bid in sorted(self.bot_ids)
        ] + [
            os.path.join(self.onebot_config_dir, "onebot11_*.json"),
            os.path.join(self.onebot_config_dir, "onebot11.json"),
        ]
        seen: set[str] = set()
        for pattern in patterns:
            for path in sorted(glob.glob(pattern)):
                if path in seen or not os.path.isfile(path):
                    continue
                seen.add(path)
                try:
                    with open(path, encoding="utf-8") as fh:
                        data = json.load(fh)
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                network = data.get("network")
                if not isinstance(network, dict):
                    continue
                servers = network.get("httpServers") or []
                if not isinstance(servers, list):
                    continue
                for srv in servers:
                    if not isinstance(srv, dict) or not srv.get("enable", True):
                        continue
                    host = _normalize_onebot_host(str(srv.get("host") or "127.0.0.1"))
                    if not host:
                        continue
                    port = as_int(srv.get("port"), 3000)
                    if not 1 <= port <= 65535:
                        continue
                    token = str(srv.get("token") or "")
                    token = "".join(ch for ch in token if ch not in "\r\n")
                    return f"http://{host}:{port}", token
        raise RuntimeError("找不到可用的 NapCat OneBot HTTP 配置")

    def _fetch_group_history_sync(self, group_id: str, count: int) -> dict:
        url, token = self._resolve_onebot_http()
        endpoint = url + "/get_group_msg_history"
        body = json.dumps({"group_id": int(group_id), "count": int(count)}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with _ONEBOT_OPENER.open(req, timeout=12) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"OneBot HTTP {exc.code}") from exc
        except Exception as exc:
            raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
        try:
            res = json.loads(raw)
        except Exception as exc:
            raise RuntimeError("OneBot 返回不是 JSON") from exc
        if not isinstance(res, dict) or res.get("retcode") not in (0, "0", None):
            if isinstance(res, dict):
                msg = res.get("message") or res.get("wording") or ""
                code = res.get("retcode")
            else:
                msg, code = "", ""
            raise RuntimeError(f"OneBot 返回错误：{str(msg)[:120] or code}")
        data = res.get("data")
        messages = data.get("messages") if isinstance(data, dict) else data
        if not isinstance(messages, list):
            messages = []
        lines = format_history_messages(messages, self.bot_ids, limit=count)
        return {
            "ok": True,
            "group_id": group_id,
            "count": len(lines),
            "messages": "\n".join(lines),
        }

    async def fetch_group_history_tool(self, group_id, count=None, bot_uuid: str = "") -> str:
        self.sync_config()
        if not self.history_fetch_enabled:
            return json.dumps({"ok": False, "error": "按需拉取群聊记录已关闭"}, ensure_ascii=False)
        gid = _s(group_id)
        if not gid:
            return json.dumps({"ok": False, "error": "只能在群聊里拉取群消息"}, ensure_ascii=False)
        n = as_int(count, self.history_fetch_max_messages)
        n = max(1, min(self.history_fetch_max_messages, n))
        resolved = await self.resolve_protocol_for_bot(bot_uuid)
        transport = "onebot_http" if resolved.is_auto_unknown else resolved.history_transport
        if transport != "onebot_http":
            # 非 OneBot 协议没法统一读平台历史：回退到本插件已记录、已脱敏的最近群聊。
            lines = self.store.recent_history_lines(gid, limit=n)
            payload = {
                "ok": True,
                "protocol": resolved.key,
                "protocol_label": resolved.label,
                "source": "local_recent",
                "group_id": gid,
                "count": len(lines),
                "messages": "\n".join(lines),
                "hint": (
                    f"当前协议「{resolved.label}」不支持直接拉取平台历史，已改用本插件本地记录的最近群聊"
                    "（仅保留最近的短摘要，最多 30 条）。"
                    if lines else
                    f"当前协议「{resolved.label}」不支持直接拉取平台历史，本地也还没有记录到本群消息。"
                ),
            }
            return json.dumps(payload, ensure_ascii=False)
        if not gid.isdigit():
            return json.dumps({"ok": False, "error": "只能在群聊里拉取群消息"}, ensure_ascii=False)
        try:
            result = await asyncio.to_thread(self._fetch_group_history_sync, gid, n)
        except Exception as exc:  # noqa: BLE001
            return json.dumps(
                {"ok": False, "error": f"拉取群聊记录失败：{str(exc)[:160]}"},
                ensure_ascii=False,
            )
        if isinstance(result, dict):
            result.setdefault("protocol", "onebot11")
            result.setdefault("source", "onebot_http")
        if not result.get("count"):
            result["hint"] = "最近没有拉到可读的群聊消息（可能都是图片/敏感内容或没有新消息）"
        return json.dumps(result, ensure_ascii=False)

    # ------------------------------------------------------------------ status

    def status_line(self) -> str:
        return self.store.status_line()

    def status_text(self) -> str:
        self.sync_config()
        return "\n".join([
            "BigRobot Relations｜群友印象",
            self.store.status_line(),
            f"注入：{'开' if self.inject_enabled else '关'}；自动记群昵称：{'开' if self.auto_learn_names else '关'}；"
            f"最近群聊背景：{'开' if self.recent_context_enabled else '关'}（最近 {self.recent_context_max_messages} 条）；"
            f"按需拉取历史：{'开' if self.history_fetch_enabled else '关'}（最多 {self.history_fetch_max_messages} 条）；"
            f"同群展示上限：{self.max_other_peers} 人；单条注入上限：{self.max_inject_chars} 字",
            f"协议：{protocol_mode_label(self.protocol_mode)}"
            + (f"；运行时覆盖：{protocol_mode_label(self.protocol_override)}" if self.protocol_override else "")
            + "（OneBot v11 走平台历史，其他协议回退本地最近群聊）",
            "群友命令：/印象、/印象 加 <内容>、/印象 外号 <外号>、/印象 删 <序号>、/印象 清空",
            "群友命令还有：/印象 搜 <关键词>（按关键词召回本群相关印象）",
            "管理员：/印象 名单、/印象 给 <QQ或群昵称> <内容>、/印象 群加 <内容>、/印象 群删 <序号>、/印象 忘 <QQ或群昵称>",
        ])