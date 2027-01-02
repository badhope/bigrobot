"""表情插件多协议测试：QQ 表情 → emoji 降级、按机器人协议自动切换与手动覆盖。"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from langbot_plugin.api.entities import events

from bigrobot_emotes_core.chain import build_chains, chain_summary, parse_cq_to_chain, render_to_cq
from bigrobot_emotes_core.faces import FACES, FACE_EMOJI, face_emoji
from bigrobot_emotes_core.protocols import (
    PROTOCOL_SPECS,
    face_mode_for,
    protocol_from_adapter,
    resolve_protocol,
)
from components.commands.emote import Emote
from components.event_listener.default import DefaultEventListener
from main import BigRobotEmotesPlugin, PROTOCOL_KEY


def test_every_qq_face_has_emoji_fallback():
    assert len(PROTOCOL_SPECS) == 18
    assert set(FACES) <= set(FACE_EMOJI)
    for name in FACES:
        assert face_emoji(name), name
    assert face_emoji("不存在的表情") == "🙂"
    assert face_emoji("得意") == "😏"


def test_parse_cq_to_chain_emoji_mode_converts_faces_to_text():
    cq_text = render_to_cq("好耶[表情:得意][表情:吃瓜] **搞定**")
    chain = parse_cq_to_chain(cq_text, face_mode="emoji")
    summary = chain_summary(chain)
    assert summary == [("Plain", "好耶😏🍉搞定")]
    # 默认模式仍是原生 Face 组件
    default_summary = chain_summary(parse_cq_to_chain(render_to_cq("好耶[表情:得意]")))
    assert default_summary == [("Plain", "好耶"), ("Face", 4, "得意")]


def test_build_chains_accepts_face_mode():
    parts = build_chains("[表情:微笑]收到", None, face_mode="emoji")
    assert len(parts) == 1 and chain_summary(parts[0]) == [("Plain", "🙂收到")]
    parts_face = build_chains("[表情:微笑]收到", None)
    assert chain_summary(parts_face[0])[0] == ("Face", 14, "微笑")


class _Host:
    def __init__(self, bots):
        self.storage = {}
        self.bots = bots

    def attach(self, plugin):
        host = self

        async def get_plugin_storage(key):
            return host.storage.get(key)

        async def set_plugin_storage(key, value):
            host.storage[key] = value

        async def get_bots():
            return list(host.bots)

        plugin.get_plugin_storage = get_plugin_storage
        plugin.set_plugin_storage = set_plugin_storage
        plugin.get_bots = get_bots


class _Ctx:
    def __init__(self, event, bot_uuid=""):
        self.event = event
        self.replies = []
        self._bot_uuid = bot_uuid

    async def get_bot_uuid(self):
        return self._bot_uuid

    async def reply(self, chain):
        self.replies.append(chain)


def _handler(listener, event_type):
    listener_registered = listener.registered_handlers[event_type][0]
    return listener_registered


def _make(bots, cfg=None):
    host = _Host(bots)
    plugin = BigRobotEmotesPlugin()
    plugin._legacy_config = {"split_interval_s": 0.0, **(cfg or {})}
    host.attach(plugin)
    return plugin, host


def test_listener_auto_detects_telegram_and_degrades_faces():
    async def main():
        plugin, _ = _make([{"uuid": "tg-1", "adapter": "telegram-omni"}])
        # 首次 ensure_ready 会读取协议覆盖与配置（配置里默认 auto）
        listener = DefaultEventListener()
        listener.plugin = plugin
        await listener.initialize()
        on_pre = _handler(listener, events.PromptPreProcessing)
        sys_msg = SimpleNamespace(role="system", content="你是零。")
        await on_pre(_Ctx(SimpleNamespace(default_prompt=[sys_msg], prompt=[]), bot_uuid="tg-1"))
        assert "Telegram" in sys_msg.content and "Unicode emoji" in sys_msg.content

        on_resp = _handler(listener, events.NormalMessageResponded)
        ev = SimpleNamespace(response_text="好耶[表情:得意] **搞定**", launcher_type="group", launcher_id="C1")
        await on_resp(_Ctx(ev, bot_uuid="tg-1"))
        assert chain_summary(ev.reply_message_chain) == [("Plain", "好耶😏搞定")]
        assert plugin.stats["faces"] == 0

    asyncio.run(main())


def test_listener_keeps_native_faces_for_onebot_v11():
    async def main():
        plugin, _ = _make([{"uuid": "qq-1", "adapter": "onebot-v11-eba"}])
        listener = DefaultEventListener()
        listener.plugin = plugin
        await listener.initialize()
        on_resp = _handler(listener, events.NormalMessageResponded)
        ev = SimpleNamespace(response_text="好耶[表情:得意]", launcher_type="group", launcher_id="100")
        await on_resp(_Ctx(ev, bot_uuid="qq-1"))
        assert chain_summary(ev.reply_message_chain) == [("Plain", "好耶"), ("Face", 4, "得意")]
        assert plugin.stats["faces"] == 1

    asyncio.run(main())


def test_protocol_override_command_and_status():
    plugin, host = _make([{"uuid": "qq-1", "adapter": "onebot-v11"}])
    cmd = Emote()
    cmd.plugin = plugin

    def run(args, privilege=2):
        ctx = SimpleNamespace(
            privilege=privilege, crt_params=args,
            session=SimpleNamespace(bot_uuid="qq-1"),
        )

        async def collect():
            out = []
            async for ret in cmd.registered_subcommands["protocol"].subcommand(cmd, ctx):
                out.append(ret.text)
            return "".join(out)

        return asyncio.run(collect())

    assert "管理员" in run(["telegram"], privilege=1)
    status = run([])
    assert "auto" in status and "telegram" in status and "discord" in status
    switched = run(["telegram"])
    assert "已切换" in switched and "Telegram" in switched
    assert plugin.effective_protocol_mode() == "telegram"
    assert host.storage[PROTOCOL_KEY].decode() == "telegram"
    # 即使当前机器人是 OneBot，显式覆盖也按 Telegram 走 emoji
    resolved = resolve_protocol(plugin.effective_protocol_mode(), "onebot-v11")
    chains = plugin.build_reply("好[表情:得意]", face_mode=plugin.face_mode_for_resolved(resolved))
    assert chain_summary(chains[0]) == [("Plain", "好😏")]
    assert "不认识的协议" in run(["nope"])
    assert "已清除" in run(["reset"])
    assert plugin.effective_protocol_mode() == "auto"
    # 状态文本包含协议
    assert "协议：" in plugin.status_text()


def test_face_mode_matrix():
    assert protocol_from_adapter("onebot-v11-omni") == "onebot11"
    assert face_mode_for("auto", "aiocqhttp") == "face"
    assert face_mode_for("auto", "discord-eba") == "emoji"
    assert face_mode_for("auto", "lark") == "emoji"
    assert face_mode_for("auto", "") == "face"
    assert face_mode_for("telegram", "aiocqhttp") == "emoji"
