import os
import tempfile

os.environ.setdefault("GATEWAY_DATA_DIR", tempfile.mkdtemp())
import importlib
import gateway.extras as extras
importlib.reload(extras)


def test_keyword_add_match_delete():
    extras.cmd_keyword("添加 测试角色=这还用问？甲公司")
    assert extras.keyword_reply("今天又是测试角色") == "这还用问？甲公司"
    extras.cmd_keyword("删除 测试角色")
    assert extras.keyword_reply("今天又是测试角色") == ""


def test_banned():
    extras.cmd_banned("添加 加群")
    assert extras.banned_hit("快加群领福利") == "加群"
    extras.cmd_banned("删除 加群")
    assert extras.banned_hit("快加群领福利") == ""


def test_welcome_switch():
    extras.cmd_welcome("设置 来了 {at}")
    assert extras.welcome_text("@某人") == "来了 @某人"
    extras.cmd_welcome("关闭")
    assert extras.welcome_text("@某人") == ""
    extras.cmd_welcome("开启")
    assert extras.welcome_text("@某人")
