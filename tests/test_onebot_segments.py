"""网关发送：CQ 串必须转成消息段，图片不再走协议端解析。"""
from gateway.adapters.onebot11 import to_segments


def test_long_base64_image_is_one_segment_not_text():
    b64 = "A" * 3000
    segs = to_segments(f"看这个[CQ:image,file=base64://{b64}]好看吧")
    assert [s["type"] for s in segs] == ["text", "image", "text"]
    assert segs[1]["data"]["file"] == f"base64://{b64}"
    assert "A" * 100 not in segs[0]["data"]["text"]


def test_quote_reply_goes_first_and_faces_keep_id():
    segs = to_segments("[CQ:reply,id=123]收到[CQ:face,id=14]")
    assert segs[0] == {"type": "reply", "data": {"id": "123"}}
    assert segs[-1] == {"type": "face", "data": {"id": "14"}}
    assert segs[1]["data"]["text"] == "收到"


def test_brackets_in_text_are_not_treated_as_cq():
    segs = to_segments("数组是 a[0] 这种写法")
    assert segs == [{"type": "text", "data": {"text": "数组是 a[0] 这种写法"}}]


def test_reply_segments_keeps_cq_atomic():
    from gateway.mapping import reply_segments

    cq = "[CQ:image,file=base64://" + "A" * 20000 + "]"
    out = reply_segments(cq, limit=4500)
    assert out == [cq]


def test_reply_segments_still_splits_plain_text():
    from gateway.mapping import reply_segments

    out = reply_segments("还" * 5000, limit=4500)
    assert len(out) == 2 and all(len(x) <= 4500 for x in out)


def test_adapter_send_sends_cq_as_single_message():
    import asyncio
    from gateway.adapters.base import NormalizedMessage
    from gateway.adapters.onebot11 import OneBot11Adapter

    class FakeBot:
        self_id = 3876137118

        def __init__(self):
            self.calls = []

        async def call_api(self, api, **params):
            self.calls.append((api, params))
            return {"message_id": 1}

    cq = "[CQ:image,file=base64://" + "A" * 20000 + "]"
    bot = FakeBot()
    ad = OneBot11Adapter(bot)
    msg = NormalizedMessage(channel="qq_private", chat_id="1", sender_id="1", text="")
    asyncio.run(ad.send(msg, "看这个" + cq))
    assert len(bot.calls) == 1
    segs = bot.calls[0][1]["message"]
    assert [s["type"] for s in segs] == ["text", "image"]
    assert all("base64://" not in s["data"].get("text", "") for s in segs)
