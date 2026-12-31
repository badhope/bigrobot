"""webguard 插件集成测试：配置解析、工具组件、/webguard 命令。"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import main as webguard_main
from components.commands.webguard import Webguard
from components.tools.fetch import SafeFetchUrl
from main import BigRobotWebguardPlugin

DEFAULT_CFG = {
    "tool_enabled": True,
    "max_chars": 2000,
    "max_bytes": 2_000_000,
    "max_redirects": 3,
    "timeout_s": 15.0,
}


def _make(cfg=None):
    plugin = BigRobotWebguardPlugin()
    plugin._legacy_config = {**DEFAULT_CFG, **(cfg or {})}
    return plugin


def _tool(plugin, params):
    tool = SafeFetchUrl()
    tool.plugin = plugin
    return json.loads(asyncio.run(tool.call(params, SimpleNamespace(), "q")))


def _cmd(plugin):
    cmd = Webguard()
    cmd.plugin = plugin
    return cmd


def _cmd_run(cmd, name, args=None, privilege=2):
    ctx = SimpleNamespace(privilege=privilege, crt_params=args or [])

    async def collect():
        out = []
        async for ret in cmd.registered_subcommands[name].subcommand(cmd, ctx):
            out.append(ret.text)
        return "".join(out)

    return asyncio.run(collect())


def test_markdown_output_config_switch(monkeypatch):
    captured = {}

    async def fake_safe_fetch(url, **kw):
        captured.update(kw)
        return {"ok": True, "url": url, "text": "x"}

    monkeypatch.setattr(webguard_main, "safe_fetch", fake_safe_fetch)
    plugin = _make({"markdown_output": False})
    _tool(plugin, {"url": "https://example.com/a"})
    assert captured["markdown"] is False
    assert "Markdown 结构输出：关" in plugin.status_text()


def test_sync_config_clamps_bad_values():
    plugin = _make({"max_chars": 999999, "max_bytes": 1, "max_redirects": 99, "timeout_s": "abc"})
    plugin.sync_config()
    assert plugin.max_chars == 6000
    assert plugin.max_bytes == 10_000
    assert plugin.max_redirects == 5
    assert plugin.timeout_s == 15.0

    plugin2 = _make({"max_chars": 10, "timeout_s": 999})
    plugin2.sync_config()
    assert plugin2.max_chars == 200 and plugin2.timeout_s == 30.0


def test_tool_rejects_empty_missing_and_internal_urls_without_network():
    plugin = _make()
    r = _tool(plugin, {})
    assert r["ok"] is False and "url" in r["error"]

    r2 = _tool(plugin, {"url": "http://127.0.0.1:8000/api/config"})
    assert r2["ok"] is False and "内网地址" in r2["error"]

    r3 = _tool(plugin, {"url": "http://169.254.169.254/latest/meta-data/"})
    assert r3["ok"] is False and "元数据" in r3["error"]

    r4 = _tool(plugin, {"url": "file:///etc/passwd"})
    assert r4["ok"] is False and "http/https" in r4["error"]

    tool = SafeFetchUrl()
    tool.plugin = plugin
    assert json.loads(asyncio.run(tool.call({"url": 123}, SimpleNamespace(), "q")))["ok"] is False


def test_tool_disabled_returns_error():
    plugin = _make({"tool_enabled": False})
    r = _tool(plugin, {"url": "https://example.com"})
    assert r["ok"] is False and "关闭" in r["error"]


def test_tool_success_path_uses_plugin_limits(monkeypatch):
    captured = {}

    async def fake_safe_fetch(url, **kw):
        captured["url"] = url
        captured.update(kw)
        return {"ok": True, "url": url, "text": "正文", "chars": 2, "truncated": False, "redirects": 0}

    monkeypatch.setattr(webguard_main, "safe_fetch", fake_safe_fetch)
    plugin = _make({"max_chars": 1500, "max_bytes": 500000, "max_redirects": 2, "timeout_s": 9})
    r = _tool(plugin, {"url": "https://example.com/a"})
    assert r["ok"] is True and r["text"] == "正文"
    assert captured == {
        "url": "https://example.com/a", "max_chars": 1500, "max_bytes": 500000,
        "max_redirects": 2, "timeout_s": 9.0, "markdown": True,
    }

    # 工具自带 max_chars 不得超过插件配置上限
    _tool(plugin, {"url": "https://example.com/a", "max_chars": 99999})
    assert captured["max_chars"] == 1500

    # 工具内部异常也返回 JSON，不向管线抛出
    async def boom(*a, **kw):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(webguard_main, "safe_fetch", boom)
    r2 = _tool(plugin, {"url": "https://example.com/a"})
    assert r2["ok"] is False and "kaboom" in r2["error"]


def test_status_and_who_can_use_command():
    plugin = _make()
    cmd = _cmd(plugin)
    assert set(cmd.registered_subcommands) == {"", "fetch"}
    for priv in (0, 1):
        assert "管理员" in _cmd_run(cmd, "", privilege=priv)
        assert "管理员" in _cmd_run(cmd, "fetch", ["https://example.com"], privilege=priv)
    text = _cmd_run(cmd, "")
    assert "网页安全抓取" in text and "2000 字" in text and "3 跳" in text


def test_command_fetch_success_failure_and_usage(monkeypatch):
    async def fake_safe_fetch(url, **kw):
        if "good" in url:
            return {"ok": True, "url": url, "final_url": "https://example.com/good", "status": 200,
                    "title": "好页面", "text": "正" * 1000, "chars": 1000, "redirects": 1, "truncated": True}
        return {"ok": False, "url": url, "error": "页面返回 HTTP 404"}

    monkeypatch.setattr(webguard_main, "safe_fetch", fake_safe_fetch)
    plugin = _make()
    cmd = _cmd(plugin)
    out = _cmd_run(cmd, "fetch", ["https://example.com/good"])
    assert "抓取成功" in out and "好页面" in out and "1 跳" in out and "已截断" in out
    assert "…" in out  # 超过 800 字被截断
    bad = _cmd_run(cmd, "fetch", ["https://example.com/missing"])
    assert "抓取失败" in bad and "404" in bad
    assert "用法" in _cmd_run(cmd, "fetch", [])
    assert "抓取失败" in _cmd_run(cmd, "fetch", ["http://127.0.0.1/"])


def test_command_fetch_returns_non_dict_safely(monkeypatch):
    async def weird(url, **kw):
        return "not-a-dict"

    plugin = _make()
    monkeypatch.setattr(webguard_main, "safe_fetch", weird)
    cmd = _cmd(plugin)
    out = _cmd_run(cmd, "fetch", ["https://example.com"])
    assert "抓取返回异常" in out

def test_config_module_and_manifest_defaults_match():
    from pathlib import Path

    import yaml

    from bigrobot_webguard_core.config import as_bool, as_float, as_int, load_config

    cfg = load_config({"max_bytes": 99999999, "search_results": 99, "timeout_s": "nan", "tool_enabled": "no"})
    assert cfg.max_bytes == 5_000_000 and cfg.search_results == 8
    assert cfg.timeout_s == 15.0 and cfg.tool_enabled is False
    assert load_config({"timeout_s": True}).timeout_s == 15.0
    assert as_bool(0, True) is False and as_int(True, 7) == 7 and as_float("4", 0.0, 1.0, 2.0) == 2.0

    root = Path(__file__).resolve().parents[1]
    manifest = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    defaults = {c["name"]: c.get("default") for c in manifest["spec"]["config"]}
    base = load_config({})
    assert defaults == {
        "tool_enabled": base.tool_enabled,
        "search_enabled": base.search_enabled,
        "search_results": base.search_results,
        "max_chars": base.max_chars,
        "max_bytes": base.max_bytes,
        "max_redirects": base.max_redirects,
        "timeout_s": base.timeout_s,
        "markdown_output": base.markdown_output,
    }


def test_search_tool_and_plugin_switch(monkeypatch):
    from components.tools.search import WebSearch

    captured = {}

    async def fake_search_web(query, **kw):
        captured.clear()
        captured.update(query=query, **kw)
        if "boom" in query:
            raise RuntimeError("kaboom")
        return {"ok": True, "query": query, "engine": "bing-rss", "count": 0, "results": []}

    monkeypatch.setattr(webguard_main, "search_web", fake_search_web)

    disabled = _make({"search_enabled": False})
    r0 = json.loads(asyncio.run(disabled.run_search("测试")))
    assert r0["ok"] is False and "关闭" in r0["error"]
    assert captured == {}

    plugin = _make({"search_enabled": True, "search_results": 4, "timeout_s": 12})
    tool = WebSearch()
    tool.plugin = plugin

    # 缺少 query 与非 dict 参数
    r1 = json.loads(asyncio.run(tool.call({}, SimpleNamespace(), "q")))
    assert r1["ok"] is False and "缺少 query 参数" in r1["error"]
    r2 = json.loads(asyncio.run(tool.call("not-a-dict", SimpleNamespace(), "q")))
    assert r2["ok"] is False and "缺少 query 参数" in r2["error"]

    # 默认条数取插件配置，limit 钳制在 3~8，query 去空白
    r3 = json.loads(asyncio.run(tool.call({"query": "  测试  "}, SimpleNamespace(), "q")))
    assert r3["ok"] is True
    assert captured == {"query": "测试", "limit": 4, "timeout_s": 12.0}
    asyncio.run(tool.call({"query": "a", "limit": 99}, SimpleNamespace(), "q"))
    assert captured["limit"] == 8
    asyncio.run(tool.call({"query": "a", "limit": 1}, SimpleNamespace(), "q"))
    assert captured["limit"] == 3
    asyncio.run(tool.call({"query": "a", "limit": "bad"}, SimpleNamespace(), "q"))
    assert captured["limit"] == 4

    # 插件入口异常由工具层兜底成 JSON
    r4 = json.loads(asyncio.run(tool.call({"query": "boom"}, SimpleNamespace(), "q")))
    assert r4["ok"] is False and "RuntimeError" in r4["error"] and "kaboom" in r4["error"]
