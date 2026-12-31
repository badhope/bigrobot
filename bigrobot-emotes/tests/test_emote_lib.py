"""EmoteLib 单测：增删去重、同义词打分、随机避开最近、CQ 图片生成、检索、状态往返。"""
from __future__ import annotations

import base64

from bigrobot_emotes_core.emote_lib import EmoteLib, expand_keywords, keyword_tokens


def _lib(items=None, tags=None, **kw):
    kw.setdefault("rng", lambda: 0.0)
    return EmoteLib(items or [], tags or {}, **kw)


def test_expand_keywords_and_tokens():
    assert expand_keywords("猫") == ["猫", "猫娘"]
    assert expand_keywords("") == []
    assert expand_keywords("没收录的词") == ["没收录的词"]
    toks = keyword_tokens("开心 猫，猫，")
    assert toks[0] == "开心" and "猫娘" in toks and toks.count("猫") == 1


def test_init_filters_garbage_and_keeps_order():
    lib = _lib([
        {"kind": "image", "summary": "猫", "data": "https://a/1.png"},
        {"kind": "bad", "summary": "x", "data": "y"},
        {"kind": "mface", "summary": "商城", "data": "[CQ:mface,emoji_id=1]"},
        {"kind": "image", "summary": "空", "data": ""},
        "not-a-dict",
        None,
    ])
    assert len(lib) == 1
    assert [it["summary"] for it in lib.items] == ["猫"]


def test_add_validation_dedup_and_lru():
    lib = _lib(max_items=2)
    ok, _ = lib.add("猫", "https://a/1.png")
    assert ok
    ok, err = lib.add("猫", "https://a/1.png")
    assert not ok and "去重" in err
    assert not lib.add("x", "")[0]
    assert not lib.add("x", "h" * 3000)[0]
    assert lib.add("狗", "https://a/2.png")[0]
    assert lib.add("熊猫", "https://a/3.png")[0]
    assert len(lib) == 2
    assert [it["summary"] for it in lib.items] == ["狗", "熊猫"]  # 最旧的「猫」被淘汰


def test_labels_prefer_tags_then_summary():
    lib = _lib([{"kind": "image", "summary": "群友原话", "data": "https://a/1.png"}])
    assert lib.label(lib.items[0]) == "群友原话"
    lib.set_tag("https://a/1.png", "猫猫")
    assert lib.label(lib.items[0]) == "猫猫"
    lib.set_tag("", "x")
    lib.set_tag("https://a/1.png", "")


def test_pick_exact_word_beats_synonym_and_substring():
    data = {
        "catgirl": "https://a/catgirl.png",
        "cat": "https://a/cat.png",
        "panda": "https://a/panda.png",
    }
    lib = _lib(
        [
            {"kind": "image", "summary": "猫娘", "data": data["catgirl"]},
            {"kind": "image", "summary": "猫", "data": data["cat"]},
            {"kind": "image", "summary": "熊猫头", "data": data["panda"]},
        ],
        tags={data["catgirl"]: "猫娘"},
    )
    got = lib.pick("猫")
    assert got["data"] == data["cat"]  # 原词精确 > 同义词精确 / 子串


def test_pick_synonym_fallback_and_no_match_returns_none():
    lib = _lib(
        [{"kind": "image", "summary": "得意", "data": "https://a/de.png"}],
    )
    assert lib.pick("开心")["data"] == "https://a/de.png"  # 同义词命中
    assert lib.pick("机甲") is None  # 无命中不随机甩图
    empty = _lib([])
    assert empty.pick("猫") is None




def test_pick_random_avoids_recent():
    lib = _lib([
        {"kind": "image", "summary": "A", "data": "https://a/a.png"},
        {"kind": "image", "summary": "B", "data": "https://a/b.png"},
    ])
    first = lib.pick("")
    second = lib.pick("随便")
    third = lib.pick("随机")
    assert first["data"] != second["data"]
    assert {first["data"], second["data"]} == {"https://a/a.png", "https://a/b.png"}
    assert third["data"] == first["data"]  # 最近 8 张只剩另一张可选时回退到全集里最新鲜的


def test_to_cq_image_variants(tmp_path):
    lib = _lib()
    assert lib.to_cq_image({"data": "https://a/1.png"}) == "[CQ:image,file=https://a/1.png]"
    assert lib.to_cq_image({"data": "base64://QUJD"}) == "[CQ:image,file=base64://QUJD]"
    # 本地文件 → base64
    p = tmp_path / "cat.png"
    p.write_bytes(b"\x89PNG-hello")
    cq = lib.to_cq_image({"kind": "image", "data": str(p)})
    assert cq.startswith("[CQ:image,file=base64://")
    b64 = cq[len("[CQ:image,file=base64://"):-1]
    assert base64.b64decode(b64) == b"\x89PNG-hello"
    # 相对路径 + base_dir
    lib2 = _lib(base_dir=str(tmp_path))
    assert lib2.to_cq_image({"kind": "image", "data": "cat.png"}).startswith("[CQ:image,file=base64://")
    assert lib2.to_cq_image({"kind": "image", "data": "missing.png"}) == ""
    # 超大文件拒发
    big = tmp_path / "big.png"
    big.write_bytes(b"x" * (512 * 1024 + 1))
    assert lib.to_cq_image({"kind": "image", "data": str(big)}) == ""


def test_render_replaces_markers_and_strips_when_no_match(tmp_path):
    p = tmp_path / "c.png"
    p.write_bytes(b"img")
    lib = _lib([
        {"kind": "image", "summary": "猫", "data": "https://a/cat.png"},
        {"kind": "image", "summary": "狗", "data": str(p)},
    ])
    assert lib.render("你好[表情包:猫]") == "你好[CQ:image,file=https://a/cat.png]"
    out = lib.render("看狗[表情包:狗]！")
    assert out.startswith("看狗[CQ:image,file=base64://")
    assert "机甲" not in lib.render("没有[表情包:机甲]了") and "了" in lib.render("没有[表情包:机甲]了")


def test_search_scores_and_reports():
    lib = _lib([
        {"kind": "image", "summary": "猫", "data": "https://a/cat.png"},
        {"kind": "image", "summary": "猫娘撒娇", "data": "https://a/cg.png"},
    ])
    res = lib.search("猫")
    assert res["count"] == 2
    assert "unsendable" not in res
    assert res["labels"][0] == "猫"  # 原词精确命中排在含同义词的「猫娘撒娇」前面
    assert res["matched"] is True

    # 标签命中 + 精确命中优先
    lib2 = _lib([
        {"kind": "image", "summary": "猫咪图", "data": "https://a/1.png"},
        {"kind": "image", "summary": "猫", "data": "https://a/2.png"},
    ])
    res2 = lib2.search("猫")
    assert res2["count"] == 2
    assert res2["labels"][0] == "猫"

    res3 = lib2.search("机甲")
    assert res3["count"] == 0 and res3["matched"] is False
    assert set(res3["labels"]) == {"猫咪图", "猫"}

    res4 = lib2.search("")
    assert res4["matched"] is False and res4["count"] == 2

    empty = _lib([]).search("猫")
    assert empty["empty"] is True and empty["count"] == 0


def test_remove_export_load_roundtrip():
    lib = _lib([
        {"kind": "image", "summary": "A", "data": "https://a/a.png"},
        {"kind": "image", "summary": "B", "data": "https://a/b.png"},
    ], tags={"https://a/a.png": "标签A"})
    assert lib.remove_at(1)["summary"] == "A"   # 序号从 1 开始
    assert lib.remove_at(99) is None
    assert lib.remove_at(1)["summary"] == "B"  # 删掉 A 后 B 变成第 1 条
    assert lib.remove_at(1) is None
    assert lib.remove_at(0) is None
    lib2 = _lib()
    lib2.load(lib.export())
    assert lib2.tags == lib.tags
    lib2.load({"items": "bad", "tags": []})
    assert lib2.items == []
    lib2.load(None)


def test_stats():
    lib = _lib([
        {"kind": "image", "summary": "A", "data": "https://a/a.png"},
        {"kind": "image", "summary": "B", "data": "https://a/b.png"},
    ], tags={"https://a/a.png": "猫"})
    st = lib.stats()
    assert st == {"total": 2, "tags": 1, "max_items": 120}

def test_pick_cooldown_expansion_uses_near_best_fresh():
    """最高分池全在冷却时，放宽到近分数候选（MaiBot 冷却扩张思路），而不是重复最近那张。"""
    lib = _lib(
        [
            {"kind": "image", "summary": "猫娘", "data": "https://a/catgirl.png"},
            {"kind": "image", "summary": "猫", "data": "https://a/cat.png"},
        ],
        tags={"https://a/catgirl.png": "猫娘"},
    )
    assert lib.pick("猫")["data"] == "https://a/cat.png"
    # 连续挑：精确命中进入冷却后，近分数未冷却的「猫娘」顶上
    got = [lib.pick("猫")["data"] for _ in range(3)]
    assert got.count("https://a/cat.png") >= 1 and "https://a/catgirl.png" in got


def test_malformed_persisted_items_do_not_crash_and_respect_max_items():
    lib = _lib(
        [
            {"kind": "image", "summary": "旧", "data": "https://a/1.png", "ts": "昨天"},
            {"kind": "image", "summary": "坏", "data": "https://a/2.png", "ts": {"bad": 1}},
            {"kind": "image", "summary": "无穷", "data": "https://a/3.png", "ts": float("inf")},
            {"kind": "image", "summary": "好", "data": "https://a/4.png", "ts": 12.5},
            "不是字典",
        ],
        max_items=2,
    )
    assert [it["summary"] for it in lib.items] == ["无穷", "好"]
    assert all(it["ts"] == 0.0 for it in lib.items if it["summary"] != "好")
    assert [it["ts"] for it in lib.items if it["summary"] == "好"] == [12.5]
    assert len(lib.export()["items"]) == 2
