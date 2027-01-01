"""第 19 轮加固回归：CQ 注入防护、非法图片数据过滤与状态统计清洗。"""
from __future__ import annotations

import asyncio
import json

from bigrobot_emotes_core.emote_lib import EmoteLib, MAX_DATA_LEN
from main import STATE_KEY

from tests.test_plugin import _make


def test_add_and_to_cq_reject_cq_injection_payloads(tmp_path):
    lib = EmoteLib([], {}, rng=lambda: 0.0)
    bad_values = [
        "https://a/x][CQ:at,qq=all]",
        "https://a/x[CQ:face,id=1]",
        'https://a/x"y.png',
        "https://a/x'y.png",
        "https://a/x y.png",
        "https://a/x\ny.png",
        "https://a/x\\y.png",
        "https://a/x<y>.png",
        "base64://QUJD][CQ:face,id=1",
        "base64://QUJD]",
        "base64://",
        "base64://   ",
        "base64://data:image/png;base64,",
        "base64://data:image/png;base64,QUJD]",
        "base64://QUJ D",
        "data:image/svg+xml,<svg/>",
        "[CQ:at,qq=all]",
        "local]path.png",
    ]
    for value in bad_values:
        ok, err = lib.add("坏", value)
        assert ok is False, value
        assert err, value
        assert lib.to_cq_image({"kind": "image", "data": value}) == ""
    p = tmp_path / "ok.png"
    p.write_bytes(b"PNG")
    for good in ("https://a/x.png?a=1&b=2", "http://127.0.0.1:5300/a.png", "base64://QUJD",
                 "base64://data:image/png;base64,QUJD", str(p)):
        assert lib.add("好", good)[0] is True, good
        assert lib.to_cq_image({"kind": "image", "data": good}).startswith("[CQ:image,file=")
    # 已有非法条目的库经初始化/load 也会被过滤
    lib2 = EmoteLib([{"kind": "image", "summary": "坏", "data": "https://a/x][CQ:at,qq=all]"}])
    assert len(lib2) == 0


def test_init_truncates_tags_and_filters_invalid_items():
    lib = EmoteLib(
        [{"kind": "image", "summary": "猫", "data": "https://a/1.png"}],
        {"https://a/1.png": "标" * 100, "x" * (MAX_DATA_LEN + 50): "v"},
    )
    assert lib.tags["https://a/1.png"] == "标" * 40
    long_key = [k for k in lib.tags if k.startswith("xxx")]
    assert long_key and len(long_key[0]) == MAX_DATA_LEN


def test_load_state_sanitizes_stats_and_library_entries():
    async def main():
        plugin, host = _make()
        host.storage[STATE_KEY] = json.dumps({
            "library": {
                "items": [
                    {"kind": "image", "summary": "坏", "data": "https://a/x][CQ:at,qq=all]"},
                    {"kind": "image", "summary": "坏2", "data": "base64://QUJD][CQ:face,id=1"},
                    {"kind": "image", "summary": "好", "data": "https://a/ok.png"},
                ],
                "tags": {"https://a/x][CQ:at,qq=all]": "坏"},
            },
            "stats": {"faces": True, "images": 5, "rendered": "3", "split_extra": -2, "emote_rounds": 2},
        }).encode("utf-8")
        await plugin.ensure_ready()
        assert [it["summary"] for it in plugin.library.items] == ["好"]
        assert plugin.stats["faces"] == 0 and plugin.stats["images"] == 5
        assert plugin.stats["rendered"] == 0 and plugin.stats["split_extra"] == 0
        assert plugin.stats["emote_rounds"] == 2

    asyncio.run(main())
