"""BigRobot Persona —— 从 BigRobot（badhope/bigrobot）移植的角色卡与人设质量插件。

三件事（各自可关）：
1. 角色卡注入：21 张角色卡（其中 demo 是通用模板示例，5 张文学讽刺卡支持 {{slot}} 槽位）（data/characters/*.json）渲染成系统提示词，在
   PromptPreProcessing 时注入（追加或替换 system 消息）；支持全局切换与单会话覆盖。
2. 输出质量闸门：NormalMessageResponded 时用确定性规则体检回复（自称 AI、客服腔、
   报模型名、markdown、emoji、超长、骂人、医疗越界、只喊口号、复读、半截话…），
   再叠加角色守卫（通用助手腔 / 身份漂移 / 禁忌词 / 口癖）。命中高危或空转时按模式
   调用宿主模型重写一次（rewrite）或「改写 + 重新生成」两版择优（ensemble）。
3. 角色能力边界（声明式）：/persona caps 查看按角色收缩的 tools/skills/mcp/extensions
   白名单；LangBot 当前没有按角色过滤工具列表的钩子，这里只做声明与展示。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sys
import time
from collections import deque

_PLUGIN_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

from langbot_plugin.api.definition.plugin import BasePlugin
from langbot_plugin.api.entities.builtin.provider import message as provider_message

from bigrobot_persona_core import ensemble, persona_caps, personas, quality
from bigrobot_persona_core.character import DEFAULT_EDGE_LEVEL, EDGE_LABELS, CharacterCard, load_all, normalize_edge_level
from bigrobot_persona_core.character_guard import check_reply

logger = logging.getLogger(__name__)

STATE_KEY = "bigrobot_persona_state_v1"

VALID_MODES = ("off", "audit", "rewrite", "ensemble")
PERSONA_MARKER = "【角色人设 · "
PERSONA_END = "【角色人设结束】"
AGENT_CONTEXT_LIMIT = 1200  # AgentContextRequested.context_text 的宿主上限
RECENT_MAX = 20
STAT_KEYS = ("injected", "agent_context", "checked", "high", "rewritten", "regen", "ensemble_chosen",
             "rewrite_failed", "no_llm", "guard_hits", "images_attached")


def _as_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        s = value.strip().lower()
        if s in ("0", "false", "no", "off", ""):
            return False
        if s in ("1", "true", "yes", "on"):
            return True
    return default


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default

def _as_int(value, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value.strip()))
        except ValueError:
            return default
    return default



def _plain(value) -> str:
    """把枚举/字符串统一成小写字符串（LauncherTypes.GROUP → group）。"""
    v = getattr(value, "value", value)
    return str(v or "").strip().lower()


def session_key(launcher_type, launcher_id) -> str:
    return f"{_plain(launcher_type)}_{launcher_id}"


def message_text(msg) -> str:
    """从宿主返回的 provider Message 里取纯文本（content 可能是 str 或 list[ContentElement]）。"""
    if msg is None:
        return ""
    if isinstance(msg, str):
        return msg
    content = getattr(msg, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for el in content:
            if isinstance(el, str):
                parts.append(el)
            else:
                t = getattr(el, "text", None)
                if t:
                    parts.append(str(t))
        return "".join(parts)
    if content is not None:
        return str(content)
    chain_fn = getattr(msg, "get_content_platform_message_chain", None)
    if callable(chain_fn):
        try:
            return str(chain_fn())
        except Exception:
            return ""
    return ""


class BigRobotPersonaPlugin(BasePlugin):
    """角色卡 + 人设注入 + 输出质量闸门。"""

    def __init__(self):
        super().__init__()
        self.cards: dict[str, CharacterCard] = load_all()
        self.persona_id: str | None = None  # None = 跟随配置 default_persona；"" = 关闭注入
        self.chat_overrides: dict[str, str] = {}
        self.stats: dict[str, int] = {k: 0 for k in STAT_KEYS}
        self.recent: deque = deque(maxlen=RECENT_MAX)
        self.last_user: dict[str, str] = {}
        self.caps_items: dict = {}
        self.slot_overrides: dict[str, dict[str, str]] = {}
        self.edge_level: int = DEFAULT_EDGE_LEVEL
        self.edge_overrides: dict[str, int] = {}
        self._state_loaded = False
        self._storage_failed = False
        self._dirty = False
        self._model_uuid_cache: str | None = None
        self._llm_warned = False

        # 配置派生值
        self.inject_enabled = True
        self.inject_mode = "append"
        self.default_persona = "demo"
        self.gate_mode = "rewrite"
        self.gate_max_rounds = 1
        self.model_uuid = ""
        self.rewrite_timeout_s = 30.0
        self.attach_images_enabled = True
        self.attach_max_images = 2

    # ------------------------------------------------------------------ lifecycle

    async def initialize(self) -> None:
        self.sync_config()

    def sync_config(self) -> None:
        cfg = self.get_config() or {}
        self.inject_enabled = _as_bool(cfg.get("inject_enabled"), True)
        mode = str(cfg.get("inject_mode") or "append").strip().lower()
        self.inject_mode = "replace" if mode == "replace" else "append"
        default_id = str(cfg.get("default_persona") or "demo").strip()
        self.default_persona = default_id if default_id in self.cards else "demo"
        gm = str(cfg.get("gate_mode") or "rewrite").strip().lower()
        self.gate_mode = gm if gm in VALID_MODES else "rewrite"
        self.gate_max_rounds = max(1, min(3, _as_int(cfg.get("gate_max_rounds"), 1)))
        self.model_uuid = str(cfg.get("model_uuid") or "").strip()
        self.rewrite_timeout_s = min(120.0, max(5.0, _as_float(cfg.get("rewrite_timeout_s"), 30.0)))
        self.caps_items = self._parse_caps(cfg.get("persona_caps_items"))
        self.slot_overrides = self._parse_slot_overrides(cfg.get("persona_slot_overrides"))
        self.edge_level = normalize_edge_level(cfg.get("persona_edge_level", DEFAULT_EDGE_LEVEL))
        self.edge_overrides = self._parse_edge_overrides(cfg.get("persona_edge_overrides"))
        self.attach_images_enabled = _as_bool(cfg.get("attach_images_enabled"), True)
        try:
            max_img = int(float(cfg.get("attach_max_images", 2)))
        except (TypeError, ValueError):
            max_img = 2
        self.attach_max_images = max(0, min(4, max_img))

    @staticmethod
    def _parse_slot_overrides(raw) -> dict[str, dict[str, str]]:
        """解析 persona_slot_overrides：{"card_id": {"slot": "value"}}，非法内容忽略。"""
        if isinstance(raw, dict):
            data = raw
        else:
            text = str(raw or "").strip()
            if not text:
                return {}
            try:
                data = json.loads(text)
            except ValueError:
                logger.warning("bigrobot-persona: persona_slot_overrides 不是合法 JSON，已忽略")
                return {}
        if not isinstance(data, dict):
            return {}
        out: dict[str, dict[str, str]] = {}
        for pid, mapping in data.items():
            if not isinstance(pid, str) or not isinstance(mapping, dict):
                continue
            clean = {str(k): str(v) for k, v in mapping.items()
                     if isinstance(k, str) and isinstance(v, (str, int, float))}
            if clean:
                out[pid.strip()] = clean
        return out

    @staticmethod
    def _parse_edge_overrides(raw) -> dict[str, int]:
        """解析 persona_edge_overrides：{"card_id": 0-3}，非法项忽略并钳制到 0-3。"""
        if isinstance(raw, dict):
            data = raw
        else:
            text = str(raw or "").strip()
            if not text:
                return {}
            try:
                data = json.loads(text)
            except ValueError:
                logger.warning("bigrobot-persona: persona_edge_overrides 不是合法 JSON，已忽略")
                return {}
        if not isinstance(data, dict):
            return {}
        out: dict[str, int] = {}
        for pid, value in data.items():
            if not isinstance(pid, str) or isinstance(value, bool):
                continue
            if not isinstance(value, (int, float, str)):
                continue
            try:
                out[pid.strip()] = normalize_edge_level(value)
            except (TypeError, ValueError):
                continue
        return out

    def edge_level_for(self, card: CharacterCard) -> int:
        """当前卡生效的表达尺度：卡级覆盖优先，其次全局配置，范围 0-3。"""
        return normalize_edge_level(self.edge_overrides.get(card.id, self.edge_level))

    def card_text(self, card: CharacterCard) -> str:
        """渲染角色卡：注入槽位覆盖，并追加当前表达尺度段（仅调锋利度，红线不变）。"""
        overrides = self.slot_overrides.get(card.id)
        return card.render(overrides, edge_level=self.edge_level_for(card))

    @staticmethod
    def _parse_caps(raw) -> dict:
        if isinstance(raw, dict):
            data = raw
        else:
            text = str(raw or "").strip()
            if not text:
                return {}
            try:
                data = json.loads(text)
            except ValueError:
                logger.warning("bigrobot-persona: persona_caps_items 不是合法 JSON，已忽略")
                return {}
        return persona_caps.normalize_items(data)

    async def ensure_ready(self) -> None:
        self.sync_config()
        if not self._state_loaded:
            self._state_loaded = True
            await self.load_state()

    # ------------------------------------------------------------------ storage

    async def load_state(self) -> None:
        try:
            raw = await self.get_plugin_storage(STATE_KEY)
        except Exception as e:  # 权限未授予 / 无 Host（单测）都走这里
            logger.info("bigrobot-persona: no plugin state loaded (%s)", e)
            return
        if not raw:
            return
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            data = json.loads(text)
        except Exception:
            logger.warning("bigrobot-persona: plugin state is not valid JSON, ignored")
            return
        if not isinstance(data, dict):
            return
        pid = data.get("persona_id")
        if pid is None or pid == "" or (isinstance(pid, str) and pid in self.cards):
            self.persona_id = pid
        overrides = data.get("chat_overrides")
        if isinstance(overrides, dict):
            self.chat_overrides = {str(k): str(v) for k, v in overrides.items()
                                   if isinstance(v, str) and (v == "" or v in self.cards)}
        stats = data.get("stats")
        if isinstance(stats, dict):
            for k in STAT_KEYS:
                if isinstance(stats.get(k), int):
                    self.stats[k] = stats[k]
        recent = data.get("recent")
        if isinstance(recent, list):
            self.recent = deque([r for r in recent if isinstance(r, dict)][-RECENT_MAX:], maxlen=RECENT_MAX)

    async def persist(self, *, force: bool = False) -> None:
        if not force and not self._dirty:
            return
        payload = {
            "version": 1,
            "persona_id": self.persona_id,
            "chat_overrides": self.chat_overrides,
            "stats": self.stats,
            "recent": list(self.recent),
        }
        try:
            await self.set_plugin_storage(STATE_KEY, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            self._storage_failed = False
            self._dirty = False
        except Exception as e:
            first_fail = not self._storage_failed
            self._storage_failed = True
            if first_fail:
                logger.warning("bigrobot-persona: 保存状态失败（是否未授予 storage.plugin 权限？）: %s", e)

    def _touch(self) -> None:
        self._dirty = True

    # ------------------------------------------------------------------ persona resolution

    def global_persona_id(self) -> str:
        if self.persona_id is None:
            return self.default_persona
        return self.persona_id

    def current_persona_id(self, skey: str | None = None) -> str:
        if skey and skey in self.chat_overrides:
            return self.chat_overrides[skey]
        return self.global_persona_id()

    def current_card(self, skey: str | None = None) -> CharacterCard | None:
        pid = self.current_persona_id(skey)
        return self.cards.get(pid) if pid else None

    def set_global_persona(self, pid: str | None) -> None:
        self.persona_id = pid
        self._touch()

    def set_chat_persona(self, skey: str, pid: str | None) -> None:
        if pid is None:
            self.chat_overrides.pop(skey, None)
        else:
            self.chat_overrides[skey] = pid
        self._touch()

    # ------------------------------------------------------------------ injection

    def persona_block(self, card: CharacterCard) -> str:
        """完整静态人设块：整段放进同一条 system 消息，保持逐字节稳定，利于 prompt cache。"""
        body = f"{PERSONA_MARKER}{card.name}（{card.id}）】\n{self.card_text(card)}"
        return f"{body}\n{PERSONA_END}"

    def tail_reminder_block(self, card: CharacterCard) -> str:
        """可选末尾提醒钩子；模板默认不追加，私有角色可在自己的构建里扩展。"""
        return ""

    def agent_context_text(self, skey: str | None = None) -> str:
        """Agent 路由用的人设摘要：宿主限制 context_text ≤1200 字，超出按上限截断。"""
        card = self.current_card(skey)
        if card is None:
            return ""
        block = self.persona_block(card).strip()
        if len(block) <= AGENT_CONTEXT_LIMIT:
            return block
        suffix = "\n…（角色卡超过 1200 字上限，已截断；完整版以系统提示为准）"
        keep = max(1, AGENT_CONTEXT_LIMIT - len(suffix))
        return block[:keep].rstrip() + suffix

    def inject_into_messages(self, messages: list, skey: str | None = None) -> bool:
        """把当前角色人设注入 default_prompt（原地修改 list）。返回是否改动。

        - append：追加到最后一条文本 system 消息末尾；没有 system 就插一条新的；
        - replace：用角色卡渲染稿替换最后一条文本 system 的消息内容；
        已经带有人设标记时跳过（避免重复堆叠）。
        """
        self.sync_config()
        if not self.inject_enabled or not messages:
            return False
        pid = self.current_persona_id(skey)
        card = self.cards.get(pid) if pid else None
        if card is None:
            return False
        block = self.persona_block(card)
        target = None
        for msg in reversed(messages):
            if getattr(msg, "role", "") == "system" and isinstance(getattr(msg, "content", None), str):
                target = msg
                break
        changed = False
        if self.inject_mode == "replace":
            rendered = self.card_text(card)
            if target is None:
                messages.insert(0, provider_message.Message(role="system", content=rendered))
            else:
                target.content = rendered
            changed = True
        else:  # append — 必须只改 system，绝不动用户消息与历史消息
            has_block = any(
                getattr(msg, "role", "") == "system" and isinstance(getattr(msg, "content", None), str)
                and PERSONA_MARKER in msg.content
                for msg in messages
            )
            if not has_block:
                if target is None:
                    messages.insert(0, provider_message.Message(role="system", content=block))
                else:
                    base = target.content.rstrip()
                    target.content = (base + "\n\n" + block) if base else block
                changed = True
        return changed

    # ------------------------------------------------------------------ image attachment

    @staticmethod
    def _current_user_elements(ev) -> list:
        """取当前用户消息内容；优先保留其它插件/user_message_alter 已写入的部分。"""
        ce = provider_message.ContentElement

        def norm(item):
            if isinstance(item, ce):
                return item
            if isinstance(item, dict):
                try:
                    return ce.model_validate(item)
                except Exception:
                    return None
            if isinstance(item, str):
                return ce.from_text(item)
            if hasattr(item, "model_dump"):
                try:
                    return ce.model_validate(item.model_dump())
                except Exception:
                    pass
            t = getattr(item, "type", None)
            if t == "text":
                return ce.from_text(str(getattr(item, "text", "") or ""))
            if t == "image_base64" and getattr(item, "image_base64", None):
                return ce.from_image_base64(str(item.image_base64))
            if t == "image_url":
                url = getattr(item, "image_url", None)
                url = getattr(url, "url", url)
                if url:
                    return ce.from_image_url(str(url))
            return None

        raw = getattr(ev, "user_message_alter", None)
        if isinstance(raw, list):
            return [x for x in (norm(i) for i in raw) if x is not None]
        if isinstance(raw, str):
            return [ce.from_text(raw)]
        if raw is not None:
            n = norm(raw)
            return [n] if n is not None else []
        qmsg = getattr(getattr(ev, "query", None), "user_message", None)
        content = getattr(qmsg, "content", None)
        if isinstance(content, list):
            return [x for x in (norm(i) for i in content) if x is not None]
        if isinstance(content, str):
            return [ce.from_text(content)]
        txt = str(getattr(ev, "text_message", "") or "")
        return [ce.from_text(txt)] if txt else []

    @classmethod
    def _collect_images(cls, chain, *, max_bytes: int = 4 * 1024 * 1024) -> list[dict]:
        """递归收集当前消息与引用消息里的图片（含 data URL），按内容去重。"""
        out: list[dict] = []
        seen: set[str] = set()

        def add(comp, origin: str):
            raw = getattr(comp, "base64", None) or getattr(comp, "base64_data", None)
            if not isinstance(raw, str) or not raw.strip():
                return
            b64 = raw.strip()
            if b64.startswith("base64://"):
                b64 = "data:image/jpeg;base64," + b64[len("base64://"):]
            elif not b64.startswith("data:image/"):
                b64 = "data:image/jpeg;base64," + b64
            payload = b64.split(";base64,", 1)[-1]
            if len(payload) > 4 * ((max_bytes + 2) // 3):
                return
            h = hashlib.sha256(payload.encode("ascii", "ignore")).hexdigest()
            if h in seen:
                return
            seen.add(h)
            out.append({"data": b64, "origin": origin})

        def walk(comps, origin: str, depth: int = 0):
            if depth > 8:
                return
            for comp in comps or []:
                t = str(getattr(comp, "type", "") or comp.__class__.__name__)
                if t in ("Image", "image"):
                    add(comp, origin)
                elif t in ("Quote", "quote"):
                    walk(getattr(comp, "origin", None) or [], "quote", depth + 1)
                elif t in ("Forward", "forward"):
                    for node in getattr(comp, "node_list", None) or []:
                        walk(getattr(node, "message_chain", None) or [], origin, depth + 1)

        walk(chain, "message")
        return out

    def attach_images_to_user_message(self, ev) -> bool:
        """把当前消息/引用里的原图直接放进 user 多模态内容，主模型无需再调附件工具。"""
        if not self.attach_images_enabled or self.attach_max_images <= 0:
            return False
        images = self._collect_images(getattr(ev, "message_chain", None))
        if not images:
            return False
        elements = self._current_user_elements(ev)
        have = {
            getattr(el, "image_base64", None)
            for el in elements
            if getattr(el, "type", "") == "image_base64"
        }
        fresh = [im for im in images if im["data"] not in have][: self.attach_max_images]
        if not fresh:
            return False
        elements.append(provider_message.ContentElement.from_text(
            "\n【当前消息/引用里的原图已直接附在下面，直接用眼睛看图回答；"
            "不要再说看不到图、让用户重发，也不用再调用 langbot_read_input_attachment。】"
        ))
        for i, im in enumerate(fresh, 1):
            label = "引用里的图" if im["origin"] == "quote" else "图"
            elements.append(provider_message.ContentElement.from_text(f"\n【{label}{i}】"))
            elements.append(provider_message.ContentElement.from_image_base64(im["data"]))
        ev.user_message_alter = elements
        self.stats["images_attached"] = self.stats.get("images_attached", 0) + 1
        self._touch()
        return True

    # ------------------------------------------------------------------ user query memory

    def remember_user_message(self, launcher_type, launcher_id, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.last_user[session_key(launcher_type, launcher_id)] = text[:500]
        if len(self.last_user) > 200:
            # 简单截断，避免无界增长
            for k in list(self.last_user)[:50]:
                self.last_user.pop(k, None)

    def last_user_text(self, skey: str | None) -> str:
        if not skey:
            return ""
        return self.last_user.get(skey, "")

    # ------------------------------------------------------------------ rule audit

    def audit_reply(self, text: str, query: str = "", skey: str | None = None,
                    channel: str = "qq_group") -> tuple[list[dict], list]:
        """规则体检 + 角色守卫。返回 (issues, violations)。"""
        card = self.current_card(skey)
        persona = self.card_text(card) if card else ""
        issues = quality.critique(text, query, channel=channel, persona=persona)
        violations = []
        if card is not None:
            result = check_reply(text, card, strict_voice=False)
            violations = result.violations
            for v in violations:
                issues.append({"code": f"char_{v.kind}", "severity": quality.SEV_HIGH, "detail": v.detail})
        return issues, violations

    def _score_with_guard(self, text: str, query: str, card: CharacterCard | None,
                          channel: str) -> float:
        persona = self.card_text(card) if card else ""
        score = ensemble.score_answer_with_persona(text, query, channel, persona)
        if card is not None:
            guard = check_reply(text, card, strict_voice=False)
            score -= 20.0 * len(guard.violations)
        return round(score, 3)

    # ------------------------------------------------------------------ LLM bridge

    async def resolve_model_uuid(self) -> str:
        if self.model_uuid:
            return self.model_uuid
        if self._model_uuid_cache:
            return self._model_uuid_cache
        try:
            models = await self.get_llm_models()
        except Exception as e:
            if not self._llm_warned:
                self._llm_warned = True
                logger.info("bigrobot-persona: get_llm_models unavailable (%s)", e)
            return ""
        first = ""
        for item in models or []:
            if isinstance(item, str) and item.strip():
                first = item.strip()
                break
            if isinstance(item, dict):
                cand = item.get("uuid") or item.get("llm_model_uuid") or item.get("id")
                if cand:
                    first = str(cand)
                    break
        if first:
            self._model_uuid_cache = first
        return first

    def make_llm(self, uuid: str = ""):
        """构造注入给 quality/ensemble 的 async llm(prompt)->str。"""
        async def llm(prompt: str) -> str:
            model = uuid or await self.resolve_model_uuid()
            if not model:
                return ""
            try:
                reply = await self.invoke_llm(
                    model,
                    [provider_message.Message(role="user", content=prompt)],
                    timeout=self.rewrite_timeout_s,
                )
            except Exception as e:
                logger.warning("bigrobot-persona: invoke_llm failed: %s", type(e).__name__)
                return ""
            return message_text(reply).strip()
        return llm

    # ------------------------------------------------------------------ gate

    def _record(self, entry: dict) -> None:
        self.recent.append(entry)
        self._touch()

    async def gate_reply(self, text: str, query: str = "", skey: str | None = None,
                         channel: str = "qq_group") -> dict:
        """输出质量闸门：只判不改(audit) / 改写(rewrite) / 改写+重答择优(ensemble)。

        返回 {"text","changed","action","issues_before","issues_after","error"}。
        任何异常都不允许拖垮回复：出错时原样返回原文。
        """
        self.sync_config()
        original = text or ""
        out = {"text": original, "changed": False, "action": "keep",
               "issues_before": [], "issues_after": [], "rounds": 0, "error": None}
        if not original.strip() or self.gate_mode == "off":
            return out
        try:
            issues, violations = self.audit_reply(original, query, skey, channel)
            out["issues_before"] = issues
            out["issues_after"] = issues
            self.stats["checked"] += 1
            if any(i["severity"] == quality.SEV_HIGH for i in issues):
                self.stats["high"] += 1
            if violations:
                self.stats["guard_hits"] += 1
            card = self.current_card(skey)
            if not quality.needs_rewrite(issues) or self.gate_mode == "audit":
                self._record(self._entry("audit" if self.gate_mode == "audit" else "clean",
                                         issues, original, original))
                return out

            uuid = await self.resolve_model_uuid()
            if not uuid:
                self.stats["no_llm"] += 1
                self._record(self._entry("no_llm", issues, original, original))
                return out
            llm = self.make_llm(uuid)

            base_score = self._score_with_guard(original, query, card, channel)
            best_text, best_score, action = original, base_score, "keep"
            current_text, current_issues = original, issues
            rounds_done = 0

            # gate_max_rounds：第一轮改写后若仍命中高危/空转问题，最多再给 2 次机会（1-3 轮）；
            # 每轮都以当前最佳文本为输入、按规则分严格递增才采纳，问题清干净就提前停。
            for _round in range(self.gate_max_rounds):
                if not current_text or not quality.needs_rewrite(current_issues):
                    break
                rounds_done += 1
                if self.gate_mode == "rewrite":
                    rewritten = await quality.rewrite(current_text, current_issues, query=query,
                                                      persona=self.card_text(card) if card else "", llm=llm)
                    candidates = [("rewrite", rewritten)]
                else:  # ensemble：改写 + 重新生成 两版并行，按规则择优
                    rewritten, regenerated = await asyncio.gather(
                        quality.rewrite(current_text, current_issues, query=query,
                                        persona=self.card_text(card) if card else "", llm=llm),
                        quality.regenerate_answer(query, self.card_text(card) if card else "",
                                                  bad_text=current_text, llm=llm),
                    )
                    candidates = [("rewrite", rewritten), ("regen", regenerated)]
                improved = False
                for name, cand in candidates:
                    if not cand or cand == current_text:
                        continue
                    score = self._score_with_guard(cand, query, card, channel)
                    if score > best_score:
                        best_text, best_score, action = cand, score, name
                        improved = True
                if not improved:
                    break
                after_issues, _ = self.audit_reply(best_text, query, skey, channel)
                if not quality.needs_rewrite(after_issues):
                    break
                if best_text == current_text:
                    break
                current_text, current_issues = best_text, after_issues

            if action == "keep":
                if rounds_done:
                    self.stats["rewrite_failed"] += 1
                self._record(self._entry("keep", issues, original, original))
                out["rounds"] = rounds_done
                return out

            self.stats["rewritten"] += 1
            if self.gate_mode != "rewrite":
                if action == "regen":
                    self.stats["regen"] += 1
                self.stats["ensemble_chosen"] += 1
            after_issues, _ = self.audit_reply(best_text, query, skey, channel)
            out.update({"text": best_text, "changed": True, "action": action,
                        "issues_after": after_issues, "rounds": rounds_done})
            self._record(self._entry(action, issues, original, best_text))
            return out
        except Exception as e:  # noqa: BLE001 - 质量闸门绝不能拖垮回复
            logger.exception("bigrobot-persona: gate failed")
            out["error"] = f"{type(e).__name__}: {e}"
            return out

    @staticmethod
    def _entry(action: str, issues: list[dict], before: str, after: str) -> dict:
        return {
            "t": int(time.time()),
            "action": action,
            "codes": sorted({i["code"] for i in issues}),
            "before": (before or "")[:60],
            "after": (after or "")[:60],
        }

    # ------------------------------------------------------------------ formatting

    def status_text(self) -> str:
        pid = self.current_persona_id()
        card = self.cards.get(pid) if pid else None
        lines = ["角色人设与质量闸门（BigRobot Persona）状态"]
        lines.append(
            f"· 人设注入：{'开' if self.inject_enabled else '关'}（方式 {self.inject_mode}）；"
            f"当前角色：{card.name + '（' + card.id + '）' if card else '未启用（/persona use <id>）'}；"
            f"默认角色：{self.default_persona}；单会话覆盖 {len(self.chat_overrides)} 个"
        )
        lines.append(
            f"· 质量闸门：{self.gate_mode}；重写模型：{self.model_uuid or '自动取宿主第一个模型'}"
            f"（超时 {self.rewrite_timeout_s:g}s）；角色卡 {len(self.cards)} 张"
        )
        edge_desc = f"{self.edge_level}·{EDGE_LABELS.get(self.edge_level, EDGE_LABELS[1])}"
        lines.append(
            f"· 表达尺度：{edge_desc}（0 收敛 / 1 正常 / 2 毒舌 / 3 尖锐·合规上限）；"
            f"单角色覆盖 {len(self.edge_overrides)} 个（仅调讽刺锋利度，不开放脏话、人身攻击或违规内容）"
        )
        lines.append(
            "· 累计统计：注入 {injected} 次 / 体检 {checked} 条 / 高危 {high} 条 / 改写 {rewritten} 条 / "
            "重答 {regen} 条 / 择优选中 {ensemble_chosen} 次 / 改写失败 {rewrite_failed} 次 / "
            "未配置模型 {no_llm} 次 / 角色守卫命中 {guard_hits} 次".format(**self.stats)
        )
        if self.recent:
            lines.append("· 最近体检：")
            for r in list(self.recent)[-5:]:
                ts = time.strftime("%H:%M:%S", time.localtime(r.get("t", 0)))
                codes = ",".join(r.get("codes") or []) or "无问题"
                lines.append(f"  - {ts} [{r.get('action')}] {codes}｜{r.get('before', '')[:24]}")
        return "\n".join(lines)

    def format_list(self) -> str:
        lines = [f"可用角色卡（{len(personas.PRESETS)} 张）："]
        for p in personas.PRESETS:
            mark = " ← 当前" if p.id == self.current_persona_id() else ""
            lines.append(f"· {p.id}｜{p.name}｜{p.category}｜温度 {p.temperature:g}｜{p.description}{mark}")
        lines.append("切换：/persona use <id>（全局）或 /persona use <id> here（仅本会话）")
        return "\n".join(lines)

    def format_persona(self, pid: str) -> str:
        card = self.cards.get(pid)
        if card is None:
            return f"没有这个角色：{pid}。用 /persona list 查看可用 id。"
        rendered = self.card_text(card)
        lines = [
            f"角色卡：{card.name}（{card.id}）",
            f"一句话：{card.tagline or '—'}",
            f"温度：{card.temperature:g}｜版本 v{card.version}｜渲染后 {len(rendered)} 字",
            f"结构化事实 {len(card.fields)} 条｜经历 {len(card.lore)} 条｜专业底稿 {len(card.knowledge)} 条｜"
            f"参考语气 {len(card.voice_samples)} 条｜禁忌 {len(card.taboos)} 条",
            f"表达尺度：{self.edge_level_for(card)}·{EDGE_LABELS.get(self.edge_level_for(card), EDGE_LABELS[1])}",
        ]
        if card.catchphrases:
            lines.append("标志性口癖：" + " / ".join(card.catchphrases))
        preview = rendered[:260].replace("\n", " ")
        lines.append(f"预览：{preview}…")
        return "\n".join(lines)

    def check_text(self, text: str, skey: str | None = None, channel: str = "qq_group") -> str:
        text = (text or "").strip()
        if not text:
            return "用法：/persona check <一段回复文本>"
        issues, violations = self.audit_reply(text, "", skey, channel)
        if not issues:
            card = self.current_card(skey)
            name = card.name if card else "未启用"
            return f"体检通过：没有规则问题（当前角色：{name}）。"
        lines = [f"体检结果：{len(issues)} 个问题" + ("（需重写）" if quality.needs_rewrite(issues) else "（轻微）")]
        for i in issues:
            lines.append(f"· [{i['severity']}] {i['code']}：{i['detail']}")
        return "\n".join(lines)

    def format_caps(self, pid: str) -> str:
        pid = (pid or self.current_persona_id() or "").strip()
        if not pid:
            return "当前没有启用角色。"
        group = self.caps_items.get(pid)
        if not group:
            return f"角色 {pid} 未配置能力边界：默认继承全部工具/技能/MCP/扩展。"
        lines = [f"角色 {pid} 的能力边界（声明式；LangBot 当前无按角色过滤工具列表的钩子）："]
        for kind in persona_caps.KINDS:
            g = group.get(kind) or {}
            if g.get("mode") == "allow":
                ids = g.get("ids") or []
                lines.append(f"· {kind}：只允许 {', '.join(ids) if ids else '（空 = 全部禁止）'}")
            else:
                lines.append(f"· {kind}：不限")
        return "\n".join(lines)

    def reset_stats(self) -> None:
        self.stats = {k: 0 for k in STAT_KEYS}
        self.recent.clear()
        self._touch()