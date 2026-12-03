"""受限命令工具：白名单与注入拦截必须在本地就挡住，不等执行器。"""
import asyncio

from core.tools import tool_run_command


def _run(cmd):
    return asyncio.run(tool_run_command(cmd))


def test_whitelist_blocks_dangerous_binary():
    r = _run("rm -rf /")
    assert r["found"] is False and "只允许" in r["note"]


def test_shell_metacharacters_are_refused():
    r = _run("df -h; rm -rf /")
    assert r["found"] is False and "管道" in r["note"]


def test_whitelisted_command_shapes_pass_local_checks(monkeypatch):
    calls = {}

    async def fake_invoke(cap, payload):
        calls.update({"cap": cap, "argv": payload["argv"]})
        return {"stdout": "Filesystem  Use%", "exit_code": 0}

    from core import executor_client

    monkeypatch.setattr(executor_client, "invoke", fake_invoke)
    r = _run("df -h")
    assert r["found"] is True and calls["argv"] == ["df", "-h"]
