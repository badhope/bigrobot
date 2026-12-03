"""输出质量闸门：空转回复（只喊口号/复读/半截/复述问题）的判据与重答标记。"""
from core import quality


def _codes(text, query=""):
    return {i["code"] for i in quality.critique(text, query, persona="你是「测试角色」，一条鱼。")}


def test_catchphrase_only_flagged():
    codes = _codes("这次，稳了。", "这手机值不值得买")
    assert "catchphrase_only" in codes
    assert quality.needs_rewrite(quality.critique("这次，稳了。", "这手机值不值得买"))


def test_catchphrase_inside_real_answer_is_fine():
    text = "稳了。影像和续航都是第一，价格也没对手，要买就现在。"
    assert "catchphrase_only" not in _codes(text, "这手机值不值得买")


def test_loop_symbols_flagged():
    assert "loop_text" in _codes("啊？？？？？？？", "在吗")


def test_truncated_flagged():
    assert "truncated" in _codes("这个嘛，", "怎么样")


def test_echo_question_flagged():
    assert "echo_question" in _codes("37*24等于多少", "37*24等于多少")


def test_normal_answer_passes():
    text = "37*24 是 888，这题小学就会，别拿来考我。"
    codes = _codes(text, "37*24等于多少")
    assert not (codes & quality.REGEN_CODES)
