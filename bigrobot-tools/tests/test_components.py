"""tools 插件集成：4 个 LLM 工具包装、/tools 命令与配置开关。"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import main as tools_main
from components.commands.tools import ToolsCommand
from components.tools.calculate import Calculate
from components.tools.convert import ConvertUnits
from components.tools.time import GetTime
from components.tools.weather import GetWeather

DEFAULT_CFG = {"weather_enabled": True, "default_timezone": "Asia/Shanghai", "timeout_s": 12}


def _make(cfg=None):
    plugin = tools_main.BigRobotToolsPlugin()
    plugin._legacy_config = {**DEFAULT_CFG, **(cfg or {})}
    return plugin


def _call(tool_cls, plugin, params):
    tool = tool_cls()
    tool.plugin = plugin
    return json.loads(asyncio.run(tool.call(params, SimpleNamespace(), "q")))


def test_four_tool_components_wrap_plugin(monkeypatch):
    plugin = _make({"default_timezone": "UTC", "timeout_s": 9})
    r = _call(Calculate, plugin, {"expression": "sqrt(9)+1"})
    assert r["ok"] is True and r["result"] == 4.0
    assert "缺少 expression" in _call(Calculate, plugin, {})["error"]
    assert "缺少 expression" in _call(Calculate, plugin, "not-a-dict")["error"]

    r = _call(ConvertUnits, plugin, {"value": 2, "from_unit": "kg", "to_unit": "斤"})
    assert r["ok"] is True and r["result"] == 4.0
    assert "缺少 value" in _call(ConvertUnits, plugin, {"from_unit": "kg", "to_unit": "斤"})["error"]
    assert _call(ConvertUnits, plugin, {"value": True, "from_unit": "kg", "to_unit": "斤"})["ok"] is False

    r = _call(GetTime, plugin, {})
    assert r["ok"] is True and r["timezone"] == "UTC"
    r2 = _call(GetTime, plugin, {"timezone": "   "})
    assert r2["ok"] is True and r2["timezone"] == "UTC"
    assert _call(GetTime, plugin, {"timezone": "Bad/Zone"})["ok"] is False

    captured = {}

    async def fake_fetch(city, days=1, timeout_s=12.0):
        captured.update(city=city, days=days, timeout_s=timeout_s)
        return {"ok": True, "city": city}

    monkeypatch.setattr(tools_main, "fetch_weather", fake_fetch)
    r = _call(GetWeather, plugin, {"city": " 杭州 ", "days": 2})
    assert r["ok"] is True and r["city"] == "杭州"
    assert captured == {"city": "杭州", "days": 2, "timeout_s": 9.0}
    assert "缺少 city" in _call(GetWeather, plugin, {"city": "  "})["error"]

    disabled = _make({"weather_enabled": False, "timeout_s": 9})
    assert "关闭" in _call(GetWeather, disabled, {"city": "杭州"})["error"]
    assert captured == {"city": "杭州", "days": 2, "timeout_s": 9.0}


def test_tools_command_status_and_config_sync():
    plugin = _make({"weather_enabled": False, "default_timezone": "Asia/Tokyo", "timeout_s": 20})
    cmd = ToolsCommand()
    cmd.plugin = plugin

    async def collect():
        out = []
        async for ret in cmd.registered_subcommands[""].subcommand(cmd, SimpleNamespace()):
            out.append(ret.text)
        return "".join(out)

    text = asyncio.run(collect())
    assert "日常工具箱" in text and "天气查询：关" in text
    assert "Asia/Tokyo" in text and "20s" in text
