"""BigRobot Emotes —— 从 BigRobot（badhope/bigrobot）移植的 QQ 表情 / 梗图库插件。

三件事：
1. 表情净化：模型写的 [表情:得意] / [得意] / emoji / markdown 统一翻成 QQ 原生表情组件
   （LangBot `platform_message.Face`）与纯文本，绝不把标记原文或 CQ 码发出去；
   非 OneBot 协议（Telegram / Discord / 飞书等）自动降级为 Unicode emoji，auto 跟随当前机器人；
2. 梗图库：[表情包:关键词] 从收藏库里按「原词 > 同义词」匹配挑一张真图（Image 组件），
   没命中就删掉标记、不随机甩图；库存在插件 KV 里，支持 /emote add/del 管理；
3. 拟人分段：长回复按句子拆成最多 N 条连发（后续气泡在首条之后按间隔补发）。
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import random
import re
import sys

_PLUGIN_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

from langbot_plugin.api.definition.plugin import BasePlugin
from langbot_plugin.api.entities.builtin.platform import message as platform_message

from bigrobot_emotes_core.chain import build_chains
from bigrobot_emotes_core.config import load_config
from bigrobot_emotes_core.emote_lib import EmoteLib
from bigrobot_emotes_core.protocols import (
    ResolvedProtocol,
    load_protocol_mode,
    protocol_catalog_text,
    protocol_from_user,
    protocol_mode_label,
    resolve_protocol,
)

logger = logging.getLogger(__name__)

STATE_KEY = "bigrobot_emotes_state_v1"
PROTOCOL_KEY = "bigrobot_emotes_protocol_v1"
DEFAULT_STATS = {"rendered": 0, "faces": 0, "images": 0, "emote_rounds": 0, "split_extra": 0}


class BigRobotEmotesPlugin(BasePlugin):
    def __init__(self):
        super().__init__()
        self.library = EmoteLib()
        self.stats: dict[str, int] = dict(DEFAULT_STATS)
        self._state_loaded = False
        self._storage_failed = False
        self._tasks: set = set()

        self.tool_enabled = True
        self.render_enabled = True
        self.prompt_hint_enabled = True
        self.split_enabled = True
        self.split_max_chars = 90
        self.split_max_parts = 3
        self.split_interval_s = 1.2
        self.auto_laugh_enabled = True
        self.auto_laugh_prob = 0.28
        self.emote_dir = ""
        self._last_queries: dict[str, str] = {}
        self.protocol_mode = "auto"
        self.protocol_override = ""
        self._protocol_loaded = False

    # ------------------------------------------------------------------ lifecycle

    async def initialize(self) -> None:
        self.sync_config()

    async def on_installation_revoked(self, binding=None) -> None:
        """插件被停用/卸载/升级时取消尚未发完的分段气泡任务，避免卸载后继续往群里发消息。"""
        tasks = list(self._tasks)
        self._tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def sync_config(self) -> None:
        cfg = load_config(self.get_config())
        self.tool_enabled = cfg.tool_enabled
        self.render_enabled = cfg.render_enabled
        self.prompt_hint_enabled = cfg.prompt_hint_enabled
        self.split_enabled = cfg.split_enabled
        self.split_max_chars = cfg.split_max_chars
        self.split_max_parts = cfg.split_max_parts
        self.split_interval_s = cfg.split_interval_s
        self.auto_laugh_enabled = cfg.auto_laugh_enabled
        self.auto_laugh_prob = cfg.auto_laugh_prob
        self.emote_dir = cfg.emote_dir
        self.library.base_dir = self.emote_dir
        self.library.max_items = cfg.max_emotes
        self.protocol_mode = cfg.protocol
        if len(self.library.items) > cfg.max_emotes:
            self.library.items = self.library.items[-cfg.max_emotes:]

    async def ensure_ready(self) -> None:
        self.sync_config()
        if not self._state_loaded:
            self._state_loaded = True
            await self.load_state()
        if not self._protocol_loaded:
            self._protocol_loaded = True
            await self._load_protocol_override()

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
                return False, f"不认识的协议：{raw}（可用 /emote protocol 查看列表）"
            self.protocol_override = parsed
        try:
            await self.set_plugin_storage(PROTOCOL_KEY, self.protocol_override.encode("utf-8"))
        except Exception as e:
            logger.info("bigrobot-emotes: protocol override not persisted: %s", e)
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

    async def resolve_protocol_for_context(self, event_context=None, event=None) -> ResolvedProtocol:
        """按运行时覆盖→配置→当前事件 bot 的 adapter 解析实际协议。"""
        mode = self.effective_protocol_mode()
        if load_protocol_mode(mode, "auto") != "auto":
            return resolve_protocol(mode, "")
        ev = event if event is not None else getattr(event_context, "event", None)
        bot_uuid = str(getattr(ev, "bot_uuid", "") or "")
        if not bot_uuid and event_context is not None:
            get_bu = getattr(event_context, "get_bot_uuid", None)
            if callable(get_bu):
                try:
                    result = get_bu()
                    if inspect.isawaitable(result):
                        result = await result
                    bot_uuid = str(result or "")
                except Exception:
                    bot_uuid = ""
        adapter = await self._adapter_for_bot(bot_uuid) if bot_uuid else ""
        if not adapter:
            adapter = str(getattr(ev, "adapter_name", "") or "")
        return resolve_protocol("auto", adapter)

    @staticmethod
    def face_mode_for_resolved(resolved: ResolvedProtocol | None) -> str:
        if resolved is None or resolved.is_auto_unknown:
            return "face"  # 兼容旧宿主/拿不到机器人信息时保持原行为
        return "face" if resolved.native_face else "emoji"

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
        except Exception as e:  # 权限未授予 / 无 Host（单测）
            logger.info("bigrobot-emotes: no plugin state loaded (%s)", e)
            return
        if not raw:
            return
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            data = json.loads(text)
        except Exception:
            logger.warning("bigrobot-emotes: plugin state is not valid JSON, ignored")
            return
        if not isinstance(data, dict):
            return
        self.library.load(data.get("library") if isinstance(data.get("library"), dict) else None)
        stats = data.get("stats")
        if isinstance(stats, dict):
            for k in DEFAULT_STATS:
                val = stats.get(k)
                if isinstance(val, int) and not isinstance(val, bool):
                    self.stats[k] = max(0, val)

    async def persist(self) -> None:
        payload = {"library": self.library.export(), "stats": self.stats}
        try:
            await self.set_plugin_storage(
                STATE_KEY, json.dumps(payload, ensure_ascii=False).encode("utf-8")
            )
            self._storage_failed = False
        except Exception as e:
            first_fail = not self._storage_failed
            self._storage_failed = True
            if first_fail:
                logger.warning(
                    "bigrobot-emotes: 保存状态失败（是否未授予 storage.plugin 权限？）: %s", e
                )

    # ------------------------------------------------------------------ reply pipeline

    def build_reply(self, text: str, face_mode: str = "face") -> list:
        """回复文本 → [MessageChain, ...]；render_enabled 关闭时返回单条纯文本链。

        face_mode="face" 发原生 Face 组件；"emoji" 把表情降级成文字 emoji（跨协议）。
        """
        if not self.render_enabled:
            plain = (text or "").strip()
            if not plain:
                return []
            return [platform_message.MessageChain([platform_message.Plain(text=plain)])]
        return build_chains(
            text,
            self.library,
            split=self.split_enabled,
            max_chunk=self.split_max_chars,
            max_parts=self.split_max_parts,
            face_mode=face_mode,
        )

    def record_sent(self, chains: list, original_text: str = "") -> None:
        self.stats["rendered"] = self.stats.get("rendered", 0) + 1
        faces = 0
        images = 0
        for chain in chains:
            for comp in chain or []:
                if isinstance(comp, platform_message.Face):
                    faces += 1
                elif isinstance(comp, platform_message.Image):
                    images += 1
        self.stats["faces"] = self.stats.get("faces", 0) + faces
        self.stats["images"] = self.stats.get("images", 0) + images
        if "[表情包" in (original_text or ""):
            self.stats["emote_rounds"] = self.stats.get("emote_rounds", 0) + 1
        if len(chains) > 1:
            self.stats["split_extra"] = self.stats.get("split_extra", 0) + len(chains) - 1

    def spawn_extra_parts(self, context, chains: list) -> None:
        """把分段后的后续气泡排进后台任务（首条由 LangBot 管线发出，随后按间隔补发）。"""
        if not chains:
            return
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._deliver_parts(context, list(chains)))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except RuntimeError:
            logger.warning("bigrobot-emotes: no running loop, extra parts dropped")

    async def _deliver_parts(self, context, chains: list) -> None:
        try:
            for chain in chains:
                if self.split_interval_s > 0:
                    # 固定 0.9s 一条气泡太像机器，加随机停顿，模拟人打完再发下一条
                    await asyncio.sleep(self.split_interval_s + random.uniform(0.35, 1.6))
                await context.reply(chain)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("bigrobot-emotes: failed to deliver extra reply part")

    # ------------------------------------------------------------------ emote search

    def search_payload(self, keyword: str) -> dict:
        result = self.library.search(keyword)
        kw = (keyword or "").strip()
        labels = result["labels"]
        if result["count"] == 0 and not result["empty"]:
            note = f"库里没有「{kw}」，现有：{'；'.join(labels) if labels else '（没有可发送的图片）'}"
        elif result["empty"]:
            note = "收藏库里还没有可发送的图片（表情包）。"
        elif not kw:
            note = "库里有这些：" + "；".join(labels)
        elif result["matched"]:
            note = f"匹配「{kw}」的有：" + "；".join(labels)
        else:
            note = "库里有这些（按情绪/主体检索更准）：" + "；".join(labels)
        return {
            "count": result["count"],
            "matched": result["matched"],
            "note": note,
            "labels": labels,
            "hint": "要真发出去就在回复里写 [表情包:<关键词>]，插件会从库里挑一张真图发；不要只描述表情，也不要贴本地路径。",
            "total_sendable": result["total"],
        }

    async def run_emote_search(self, keyword: str) -> str:
        """LLM 工具入口：检索表情包收藏库，返回 JSON 字符串。"""
        await self.ensure_ready()
        return self.search_emote_json(keyword)

    def search_emote_json(self, keyword: str) -> str:
        if not self.tool_enabled:
            return json.dumps({"ok": False, "error": "表情包检索工具已在插件配置中关闭"}, ensure_ascii=False)
        payload = self.search_payload(keyword)
        return json.dumps({"ok": True, "keyword": (keyword or "").strip(), **payload}, ensure_ascii=False)

    # 判断是不是技术/正经求助类提问：这类回答不自动塞大笑图，避免显得轻浮。
    _TASK_QUERY_RE = re.compile(
        r"部署|命令|配置|代码|报错|异常|traceback|安装|插件|重启|端口|接口|\bapi\b|sql|数据库|脚本|"
        r"教程|怎么实现|如何解决|原理|文档|手册|翻译|论文|作业|法律|合同|医疗|症状|急救|"
        r"医院|吃药|疼|难受|不舒服|自杀|轻生|抑郁|报警|违法|毒品",
        re.I,
    )
    _SERIOUS_RE = re.compile(
        r"自杀|轻生|抑郁|医院|急救|报警|违法|毒品|去世|病危|绝症|遗书|不想活",
        re.I,
    )

    def remember_query(self, event) -> None:
        """在 PromptPreProcessing 记下当前用户问题，供回复阶段判断是否适合自动配大笑表情包。"""
        session_name = str(getattr(event, "session_name", "") or "")
        if not session_name:
            return
        query = ""
        try:
            msgs = list(getattr(event, "prompt", None) or [])
        except Exception:
            msgs = []
        for msg in reversed(msgs):
            if getattr(msg, "role", "") != "user":
                continue
            content = getattr(msg, "content", "")
            if isinstance(content, str):
                query = content
            elif isinstance(content, list):
                parts = []
                for part in content:
                    if isinstance(part, str):
                        parts.append(part)
                    else:
                        t = getattr(part, "text", None) or getattr(part, "thinking", None)
                        if isinstance(t, str):
                            parts.append(t)
                query = " ".join(parts)
            break
        query = query[:500]
        # PromptPreProcessing 用 session_name，回复阶段通常用 launcher_type_launcher_id；
        # 两个键都记上，避免 session_name 与 launcher key 不一致时拿不到用户问题。
        keys = {session_name}
        lt = str(getattr(event, "launcher_type", "") or "")
        lid = str(getattr(event, "launcher_id", "") or "")
        if lt and lid:
            keys.add(f"{lt}_{lid}")
        for key in keys:
            self._last_queries[key] = query
        if len(self._last_queries) > 200:
            for key in list(self._last_queries)[:100]:
                self._last_queries.pop(key, None)

    def maybe_auto_laugh(self, event, text: str) -> str:
        """高概率给日常闲聊补一张捧腹大笑表情包；技术/正经求助与已有图片的回复不打扰。"""
        if not self.auto_laugh_enabled or not self.library.items:
            return text
        out = text or ""
        if any(m in out for m in ("[表情包", "[CQ:image", "[图片:", "[图片：")):
            return out
        if len(out) > 260 or "```" in out:
            return out
        if self._SERIOUS_RE.search(out):
            return out
        lt = str(getattr(event, "launcher_type", "") or "")
        lid = str(getattr(event, "launcher_id", "") or "")
        query = self._last_queries.get(f"{lt}_{lid}", "") if lt and lid else ""
        if query and self._TASK_QUERY_RE.search(query):
            return out
        prob = self.auto_laugh_prob
        if re.search(r"哈哈|笑死|笑麻|笑出声|就这|绷不住|绷|乐子|离谱|小丑|急|破防|麻|蚌", out):
            prob = min(0.98, prob + 0.13)
        if random.random() >= prob:
            return out
        return out.rstrip() + " [表情包:捧腹大笑]"

    def preprocess_hint(self, resolved: ResolvedProtocol | None = None) -> str:
        """给 PromptPreProcessing 用：告诉模型可用的表情标记语法，并鼓励高频使用大笑表情包。"""
        core_count = sum(
            1 for it in self.library.items
            if "捧腹大笑" in str(self.library.label(it))
            or "捧腹大笑" in str(self.library.tags.get(str(it.get("data") or "")) or "")
        )
        if resolved is not None and not resolved.is_auto_unknown and not resolved.native_face:
            face_note = (
                f"当前协议「{resolved.label}」不支持 QQ 小黄脸组件，系统会自动把表情转成 Unicode emoji（不会发原始标记）；"
            )
        else:
            face_note = "系统会自动换成 QQ 表情；"
        return (
            "\n\n【表情与梗图】回复里可以用 `[表情:名字]` 插入 QQ 原生小黄脸（如 [表情:得意]、[表情:吃瓜]、"
            "[表情:让我想想]），或直接写 emoji，" + face_note +
            f"收藏库里有 {self.library.stats()['total']} 张可发送的梗图（其中大笑/捧腹系列 {core_count} 张），"
            "可用 [表情包:关键词] 让系统挑一张发。"
            "\n【捧腹大笑表情包·招牌反应】群里闲聊、接梗、被逗笑、吐槽、损人、吹牛收尾、看乐子时，"
            "合适再偶尔配一张捧腹大笑表情包图，大约每 3-4 条日常闲聊一次，别每条都发，也别老撞同一张；"
            "对方明确要表情包或接梗特别贴切时再配；"
            "想发时在句尾写 [表情包:捧腹大笑]（系统会随机挑一张捧腹大笑表情包图，不用先查工具）；"
            "也可按收藏库标签使用常见情绪词：狂笑、憋笑、幸灾乐祸、嘲讽、无语、滑稽、流汗黄豆、狗头保命、熊猫头；"
            "以 /emote list 里实际标签为准，没把握的表情名不要用；"
            "注意发的是大笑，别发错图；正常技术/医疗/求助长答不要强行配。"
            "不要输出 markdown 星号/井号、不要写 CQ 码、不要贴图片路径；没把握的表情名不要用。"
        )

    # ------------------------------------------------------------------ ops text

    def status_text(self) -> str:
        st = self.library.stats()
        mode_line = protocol_mode_label(self.protocol_mode)
        if self.protocol_override:
            mode_line += f"；运行时覆盖：{protocol_mode_label(self.protocol_override)}"
        lines = [
            "表情与梗图（BigRobot Emotes）状态",
            f"· 协议：{mode_line}（OneBot v11 发原生表情，其他协议自动转 emoji）",
            f"· 渲染开关：{'开' if self.render_enabled else '关'}"
            f"（[表情:名]/emoji → QQ 表情；markdown 净化）；LLM 表情检索工具：{'开' if self.tool_enabled else '关'}",
            f"· 拟人分段：{'开' if self.split_enabled else '关'}"
            f"（每段 ≤{self.split_max_chars} 字，最多 {self.split_max_parts} 条，间隔 {self.split_interval_s:g}s）",
            f"· 梗图库：共 {st['total']} 条可发送图片"
            f"，容量 {st['max_items']}，标签 {st['tags']} 个"
            + (f"，素材目录 {self.emote_dir}" if self.emote_dir else "，未配置素材目录（相对路径无法读取）"),
            "· 本轮统计：渲染 {rendered} 次 / 表情 {faces} 个 / 图片 {images} 张 / 表情包回合 {emote_rounds} 次 / 分段补发 {split_extra} 条".format(**self.stats),
        ]
        return "\n".join(lines)

    def format_list(self, limit: int = 20) -> str:
        if not self.library.items:
            return "梗图库是空的。用 /emote add <关键词> <图片URL或本地路径> 添加。"
        lines = [f"梗图库（共 {len(self.library.items)} 条，列出前 {min(limit, len(self.library.items))} 条）："]
        for idx, it in enumerate(self.library.items[:limit], start=1):
            lines.append(f"{idx}. {self.library.label(it)} | {str(it['data'])[:80]}")
        return "\n".join(lines)

    def add_from_command(self, keyword: str, target: str) -> str:
        keyword = (keyword or "").strip()
        target = (target or "").strip()
        if not keyword or not target:
            return "用法：/emote add <关键词> <图片URL 或 本地路径>"
        if not target.lower().startswith(("http://", "https://", "base64://")):
            path = self.library.local_path(target)
            if not os.path.isabs(path) and not self.emote_dir:
                return "相对路径需要先在插件配置里填写 emote_dir（素材目录），或改用绝对路径 / 图片 URL。"
            if not os.path.isfile(path):
                return f"找不到本地文件：{path}"
        ok, err = self.library.add(keyword, target)
        if not ok:
            return f"没有添加：{err}"
        self.library.set_tag(target, keyword)
        return f"已添加梗图「{keyword}」到收藏库（当前 {len(self.library.items)} 条，可发送 {self.library.stats()['total']} 张）。"

    def test_pick(self, keyword: str) -> str:
        kw = (keyword or "").strip()
        if not kw:
            return "用法：/emote test <关键词>"
        it = self.library.pick(kw)
        if it is None:
            return f"没有命中「{kw}」（不会随机发图）。可用 /emote search {kw} 看看库里有什么。"
        label = self.library.label(it)
        cq = self.library.to_cq_image(it)
        if not cq:
            return f"命中「{label}」，但素材读不到（本地文件不存在/超过 512KB）或格式不支持，实际发送会被丢弃。"
        if cq.startswith("[CQ:image,file=base64://"):
            return f"命中「{label}」，发送时会以 base64 内嵌图片（不会暴露本地路径）。"
        return f"命中「{label}」，发送时使用图片链接：{cq[len('[CQ:image,file='):-1][:120]}"