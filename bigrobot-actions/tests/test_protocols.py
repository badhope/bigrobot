"""多协议适配测试：协议目录、群名片同步降级、OneBot 专有动作拦截与运行时切换。"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from bigrobot_actions_core.executor import ActionExecutionError, PlatformExecutor
from bigrobot_actions_core.group_card import format_sync_result, pick_qq_bot, sync_group_cards
from bigrobot_actions_core.protocols import (
    PROTOCOL_SPECS,
    face_mode_for,
    history_transport_for,
    protocol_from_adapter,
    protocol_from_user,
    resolve_protocol,
)
from bigrobot_actions_core.registry import get_spec
from components.commands.actions import Actions
from main import BigRobotActionsPlugin, PROTOCOL_KEY


def test_protocol_catalog_aliases_and_capabilities():
    assert len(PROTOCOL_SPECS) == 18
    keys = {s.key for s in PROTOCOL_SPECS}
    for key in ("onebot11", "qqofficial", "telegram", "discord", "lark", "dingtalk", "slack",
                "kook", "wecom", "wecombot", "wecomcs", "officialaccount", "line",
                "whatsapp", "zalo", "http_bot", "websocket", "web_page_bot"):
        assert key in keys
    # LangBot 新旧适配器名都能识别
    assert protocol_from_adapter("aiocqhttp") == "onebot11"
    assert protocol_from_adapter("onebot-v11") == "onebot11"
    assert protocol_from_adapter("aiocqhttp-eba") == "onebot11"
    assert protocol_from_adapter("telegram-omni") == "telegram"
    assert protocol_from_adapter("http-bot-omni") == "http_bot"
    assert protocol_from_adapter("lark-eba") == "lark"
    assert protocol_from_adapter("third-party-bridge") == "custom"
    # 用户输入别名
    assert protocol_from_user("auto") == "auto"
    assert protocol_from_user("feishu") == "lark"
    assert protocol_from_user("飞书") == "lark"
    assert protocol_from_user("tg") == "telegram"
    assert protocol_from_user("napcat") == "onebot11"
    assert protocol_from_user("不存在的协议") is None
    # auto 跟随 adapter；显式模式强制覆盖
    r = resolve_protocol("auto", "telegram")
    assert (r.key, r.mode, r.detected, r.native_face, r.group_card_sync, r.raw_onebot) == (
        "telegram", "auto", True, False, False, False,
    )
    forced = resolve_protocol("onebot11", "telegram")
    assert forced.override is True and forced.raw_onebot is True and forced.group_card_sync is True
    unknown = resolve_protocol("auto", "")
    assert unknown.key == "custom" and unknown.is_auto_unknown is True
    assert resolve_protocol("auto", "my-bot").is_auto_unknown is True


def test_face_mode_and_history_transport_compat():
    assert face_mode_for("auto", "onebot-v11") == "face"
    assert face_mode_for("auto", "aiocqhttp") == "face"
    assert face_mode_for("auto", "telegram") == "emoji"
    assert face_mode_for("auto", "discord") == "emoji"
    assert face_mode_for("auto", "") == "face"  # 旧宿主拿不到机器人信息：保留原行为
    assert face_mode_for("telegram", "aiocqhttp") == "emoji"  # 显式覆盖优先
    assert history_transport_for("auto", "onebot-v11") == "onebot_http"
    assert history_transport_for("auto", "telegram") == "local"
    assert history_transport_for("auto", "") == "onebot_http"
    assert history_transport_for("onebot11", "telegram") == "onebot_http"


def test_pick_qq_bot_recognizes_onebot_aliases():
    bots = [
        {"uuid": "tg", "adapter": "telegram-omni", "enable": True},
        {"uuid": "new", "adapter": "onebot-v11-eba", "enable": True},
        {"uuid": "old", "adapter": "aiocqhttp", "enable": True},
    ]
    assert pick_qq_bot(bots) == "new"
    assert pick_qq_bot(bots, preferred="old") == "old"
    assert pick_qq_bot(bots, preferred="tg") == "new"
    assert pick_qq_bot([{"uuid": "tg", "adapter": "telegram"}]) == ""


def test_sync_group_cards_skips_non_onebot_protocols_without_calls():
    calls = []

    async def api(bot_uuid, action, params):
        calls.append((bot_uuid, action, params))
        return {"retcode": 0}

    bots = [{"uuid": "tg", "adapter": "telegram-omni", "enable": True}]
    res = asyncio.run(sync_group_cards(api, bots, "BigRobot"))
    assert res["skipped"] is True and res["total"] == 0
    assert "Telegram" in res["reason"] and "OneBot v11" in res["reason"]
    assert calls == []
    text = format_sync_result(res)
    assert "已跳过" in text and "Telegram" in text

    explicit = asyncio.run(sync_group_cards(api, bots, "BigRobot", protocol_mode="telegram"))
    assert explicit["skipped"] is True and explicit["protocol"] == "telegram"
    assert calls == []


def test_sync_group_cards_forced_onebot_supports_custom_adapter_name():
    calls = []

    async def api(bot_uuid, action, params):
        calls.append((bot_uuid, action, params))
        if action == "call_platform_api" and params["action"] == "get_login_info":
            return {"data": {"user_id": 42}}
        if action == "get_group_list":
            return [{"id": 100}]
        return {"retcode": 0}

    bots = [{"uuid": "bridge-1", "adapter": "my-custom-bridge", "enable": True}]
    # auto 不认自定义适配器 → 跳过
    assert asyncio.run(sync_group_cards(api, bots, "BigRobot"))["skipped"] is True
    assert calls == []
    # 显式 onebot11 强制把自定义桥接当作 OneBot 使用
    res = asyncio.run(sync_group_cards(api, bots, "BigRobot", protocol_mode="onebot11"))
    assert res["ok"] == 1 and res["protocol"] == "onebot11"
    assert calls[0][0] == "bridge-1" and calls[0][1] == "call_platform_api"


def test_raw_action_is_blocked_for_non_onebot_but_allowed_legacy():
    calls = []

    async def api(bot_uuid, action, params):
        calls.append((bot_uuid, action, params))
        return {"ok": True}

    async def resolve_tg(_bot_uuid):
        return resolve_protocol("auto", "telegram-omni")

    async def resolve_qq(_bot_uuid):
        return resolve_protocol("auto", "onebot-v11")

    async def resolve_unknown(_bot_uuid):
        return resolve_protocol("auto", "")

    spec = get_spec("get_login_info")

    async def run(resolver):
        executor = PlatformExecutor(api, protocol_resolver=resolver)
        return await executor(spec, {}, "bot-1")

    with pytest.raises(ActionExecutionError) as exc:
        asyncio.run(run(resolve_tg))
    assert "Telegram" in str(exc.value) and "get_login_info" in str(exc.value)
    assert calls == []

    assert asyncio.run(run(resolve_qq)) == {"ok": True}
    assert calls[-1] == ("bot-1", "call_platform_api", {"action": "get_login_info", "params": {}})

    # 拿不到机器人信息（旧宿主/单测）时沿用旧行为，不拦截
    assert asyncio.run(run(resolve_unknown)) == {"ok": True}
    assert len(calls) == 2


class _Host:
    def __init__(self, bots):
        self.storage = {}
        self.bots = bots
        self.sync_calls = []

    def attach(self, plugin):
        host = self

        async def get_plugin_storage(key):
            return host.storage.get(key)

        async def set_plugin_storage(key, value):
            host.storage[key] = value

        async def get_bots():
            return list(host.bots)

        async def call_platform_api(bot_uuid, action, params):
            host.sync_calls.append((bot_uuid, action, params))
            return {"retcode": 0}

        async def send_message(*args, **kwargs):
            return {}

        plugin.get_plugin_storage = get_plugin_storage
        plugin.set_plugin_storage = set_plugin_storage
        plugin.get_bots = get_bots
        plugin.call_platform_api = call_platform_api
        plugin.send_message = send_message


def test_plugin_auto_sync_skips_telegram_once_and_protocol_command_switches():
    plugin = BigRobotActionsPlugin()
    host = _Host([{"uuid": "tg-1", "adapter": "telegram-omni", "enable": True}])
    plugin._legacy_config = {"auto_sync_group_card": True, "group_card_name": "BigRobot"}
    host.attach(plugin)

    res = asyncio.run(plugin.sync_group_cards())
    assert res["skipped"] is True
    assert host.sync_calls == []
    assert plugin._card_sync_done() is True
    # 已记为跳过，后续消息不再反复尝试
    assert asyncio.run(plugin.maybe_auto_sync_group_cards()) is None
    assert host.sync_calls == []

    status = asyncio.run(plugin.protocol_status_text("tg-1"))
    assert "auto" in status and "Telegram" in status and "onebot11" in status and "telegram" in status

    cmd = Actions()
    cmd.plugin = plugin

    def run(args, privilege=2):
        ctx = SimpleNamespace(
            privilege=privilege, crt_params=args, sender_id="1",
            session=SimpleNamespace(bot_uuid="tg-1"),
        )

        async def collect():
            out = []
            async for item in cmd.registered_subcommands["protocol"].subcommand(cmd, ctx):
                out.append(item.text)
            return "".join(out)

        return asyncio.run(collect())

    assert "管理员" in run(["telegram"], privilege=1)
    switched = run(["telegram"])
    assert "已切换" in switched and "Telegram" in switched
    assert plugin.effective_protocol_mode() == "telegram"
    assert host.storage[PROTOCOL_KEY].decode() == "telegram"
    # 之前 skipped 的同步状态被清掉，切回 OneBot 后下一条消息可以重新尝试
    assert plugin._card_sync_done() is False and plugin._card_sync_state == {}
    assert "不认识的协议" in run(["nope"])
    assert "已清除" in run(["reset"])
    assert plugin.effective_protocol_mode() == "auto"


def test_protocols_module_is_identical_across_plugins():
    """三个插件各自独立打包，但 protocols.py 必须来自同一份实现，避免行为漂移。"""
    repo = Path(__file__).resolve().parents[2]
    canonical = (repo / "bigrobot-actions/bigrobot_actions_core/protocols.py").read_text(encoding="utf-8")
    for rel in (
        "bigrobot-emotes/bigrobot_emotes_core/protocols.py",
        "bigrobot-relations/bigrobot_relations_core/protocols.py",
    ):
        assert (repo / rel).read_text(encoding="utf-8") == canonical, rel
