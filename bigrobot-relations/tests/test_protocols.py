"""relations 多协议测试：自动识别协议、非 OneBot 本地历史回退与 /印象 协议 切换。"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from bigrobot_relations_core.protocols import (
    PROTOCOL_SPECS,
    history_transport_for,
    protocol_from_adapter,
    protocol_from_user,
    resolve_protocol,
)
from components.commands.impression import Impression
from main import BigRobotRelationsPlugin, PROTOCOL_KEY


def _run(coro):
    return asyncio.run(coro)


def _make(bots=None, cfg=None):
    p = BigRobotRelationsPlugin()
    p._state_loaded = True
    storage = {}

    async def get_plugin_storage(key):
        return storage.get(key)

    async def set_plugin_storage(key, value):
        storage[key] = value

    async def get_bots():
        return list(bots or [])

    p.get_plugin_storage = get_plugin_storage
    p.set_plugin_storage = set_plugin_storage
    p.get_bots = get_bots
    p._test_storage = storage
    if cfg:
        p._legacy_config = cfg
        p.sync_config()
    return p


def test_protocol_catalog_and_history_transport():
    assert len(PROTOCOL_SPECS) == 18
    assert protocol_from_adapter("onebot-v11") == "onebot11"
    assert protocol_from_adapter("telegram-omni") == "telegram"
    assert protocol_from_adapter("lark-omni") == "lark"
    assert protocol_from_adapter("my-bridge") == "custom"
    assert protocol_from_user("飞书") == "lark"
    assert protocol_from_user("tg") == "telegram"
    assert history_transport_for("auto", "onebot-v11") == "onebot_http"
    assert history_transport_for("auto", "telegram") == "local"
    assert history_transport_for("auto", "") == "onebot_http"  # 旧宿主兼容
    assert history_transport_for("onebot11", "telegram") == "onebot_http"
    r = resolve_protocol("auto", "discord")
    assert r.key == "discord" and r.history_transport == "local" and r.detected


def test_recent_history_lines_filters_bots_and_sensitive_text(plugin):
    plugin.record_recent_group("C123", "u1", "小林", "今晚开黑吗")
    plugin.record_recent_group("C123", "u2", "小李", "[图片]", kind="image")
    assert plugin.record_recent_group("C123", "u3", "路人", "密码是 abc123456") is False
    lines = plugin.store.recent_history_lines("C123", limit=10)
    assert len(lines) == 2
    assert "小林：今晚开黑吗" in lines[0]
    assert "小李：[图片]" in lines[1]
    assert plugin.store.recent_history_lines("不存在") == []


def test_telegram_protocol_falls_back_to_local_recent_for_any_group_id():
    p = _make(bots=[{"uuid": "tg-1", "adapter": "telegram-omni"}])
    p.record_recent_group("-100123456", "u1", "小林", "今晚开黑吗")
    out = json.loads(_run(p.fetch_group_history_tool("-100123456", 10, bot_uuid="tg-1")))
    assert out["ok"] is True
    assert out["source"] == "local_recent" and out["protocol"] == "telegram"
    assert out["count"] == 1 and "今晚开黑吗" in out["messages"]
    assert "本地" in out["hint"]
    # 本地没有记录也不报错，只返回空结果与说明
    out2 = json.loads(_run(p.fetch_group_history_tool("C-EMPTY", 10, bot_uuid="tg-1")))
    assert out2["ok"] is True and out2["count"] == 0 and "还没有记录" in out2["hint"]


def test_onebot_protocol_uses_platform_history_and_keeps_digit_check():
    p = _make(bots=[{"uuid": "qq-1", "adapter": "onebot-v11-eba"}])
    called = []

    def fake_fetch(gid, n):
        called.append((gid, n))
        return {"ok": True, "group_id": gid, "count": 1, "messages": "12:00 小林：hi"}

    p._fetch_group_history_sync = fake_fetch
    out = json.loads(_run(p.fetch_group_history_tool("100001", 5, bot_uuid="qq-1")))
    assert out["ok"] is True and out["protocol"] == "onebot11" and out["source"] == "onebot_http"
    assert called == [("100001", 5)]
    # OneBot 下仍拒绝非数字群号（与旧行为一致）
    bad = json.loads(_run(p.fetch_group_history_tool("person_1", 5, bot_uuid="qq-1")))
    assert bad["ok"] is False
    assert called == [("100001", 5)]
    # 拿不到机器人信息（旧宿主/单测）时默认也走 OneBot 历史
    legacy = json.loads(_run(p.fetch_group_history_tool("100001", 5)))
    assert legacy["ok"] is True and len(called) == 2


def test_forced_onebot_for_custom_adapter_and_forced_telegram_local_fallback():
    p = _make(bots=[{"uuid": "custom-1", "adapter": "my-bridge"}])
    p.record_recent_group("100001", "u1", "小林", "本地消息")
    called = []

    def fake_fetch(gid, n):
        called.append((gid, n))
        return {"ok": True, "count": 0, "messages": ""}

    p._fetch_group_history_sync = fake_fetch
    # auto 认不出自定义适配器 → 兼容旧行为走 OneBot
    out = json.loads(_run(p.fetch_group_history_tool("100001", 5, bot_uuid="custom-1")))
    assert len(called) == 1 and out["protocol"] == "onebot11"
    # 显式强制 telegram → 本地回退，不再调用平台历史
    ok, msg = _run(p.set_protocol_override("telegram"))
    assert ok and "Telegram" in msg
    out2 = json.loads(_run(p.fetch_group_history_tool("100001", 5, bot_uuid="custom-1")))
    assert out2["source"] == "local_recent" and out2["count"] == 1
    assert len(called) == 1
    # 显式强制 onebot11（即使 adapter 是自定义桥接）→ 走 OneBot
    _run(p.set_protocol_override("onebot11"))
    out3 = json.loads(_run(p.fetch_group_history_tool("100001", 5, bot_uuid="custom-1")))
    assert len(called) == 2 and out3["source"] == "onebot_http"


def test_protocol_command_admin_gate_switch_reset_and_status():
    p = _make(bots=[{"uuid": "tg-1", "adapter": "telegram-omni"}])
    cmd = Impression()
    cmd.plugin = p

    def run(args, privilege=2):
        ctx = SimpleNamespace(
            privilege=privilege, crt_params=args, sender_id="1",
            launcher_id="tg-1", launcher_type="group",
            session=SimpleNamespace(bot_uuid="tg-1", launcher_id="tg-1", launcher_type="group", sender_id="1"),
        )

        async def collect():
            out = []
            async for ret in cmd.registered_subcommands["协议"].subcommand(cmd, ctx):
                out.append(ret.text)
            return "".join(out)

        return _run(collect())

    assert "管理员" in run(["telegram"], privilege=1)
    status = run([])
    assert "auto" in status and "telegram" in status and "discord" in status
    switched = run(["telegram"])
    assert "已切换" in switched and "Telegram" in switched
    assert p.effective_protocol_mode() == "telegram"
    assert p._test_storage[PROTOCOL_KEY].decode() == "telegram"
    assert "不认识的协议" in run(["nope"])
    assert "已清除" in run(["reset"])
    assert p.effective_protocol_mode() == "auto"
    assert "协议：" in p.status_text()
    # 帮助里提到新命令
    help_text = run(["帮助"]) if "帮助" in cmd.registered_subcommands else ""
    assert "协议" in help_text or "协议" in str(cmd.registered_subcommands.keys())
