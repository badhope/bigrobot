"""media 模块单测：图片收集去重、大小/深度限制与 ContentElement 归一化。"""
from __future__ import annotations

from types import SimpleNamespace

from bigrobot_persona_core import media


def _img(raw, kind="Image"):
    return SimpleNamespace(type=kind, base64=raw)


def _quote(*comps):
    return SimpleNamespace(type="Quote", origin=list(comps))


def _forward(*comps):
    return SimpleNamespace(type="Forward", node_list=[SimpleNamespace(message_chain=list(comps))])


def test_collect_images_dedupes_across_message_quote_and_forward():
    raw = "QUJD"
    chain = [
        _img("base64://" + raw),
        _img(raw, kind="image"),
        _quote(_img("data:image/png;base64," + raw)),
        _forward(_img(raw)),
        _quote(_img("REVG")),
    ]
    images = media.collect_images(chain)
    assert [im["data"] for im in images] == [
        "data:image/jpeg;base64,QUJD",
        "data:image/jpeg;base64,REVG",
    ]
    assert [im["origin"] for im in images] == ["message", "quote"]


def test_collect_images_respects_size_cap_and_depth_limit():
    chain = [_img("A" * 16), _img(None), SimpleNamespace(type="image")]
    assert media.collect_images(chain, max_bytes=6) == []
    assert len(media.collect_images(chain, max_bytes=64)) == 1

    deep = _img("REVG")
    for _ in range(9):
        deep = _quote(deep)
    assert media.collect_images([deep]) == []


def test_current_user_elements_handles_alter_content_and_text_fallback():
    alter = SimpleNamespace(user_message_alter=[
        "第一条",
        {"type": "text", "text": "第二条"},
        123,
    ])
    elements = media.current_user_elements(alter)
    assert [el.text for el in elements] == ["第一条", "第二条"]

    query_ev = SimpleNamespace(query=SimpleNamespace(user_message=SimpleNamespace(content=["来自 query"])))
    assert [el.text for el in media.current_user_elements(query_ev)] == ["来自 query"]

    plain_ev = SimpleNamespace(text_message="纯文本消息")
    assert [el.text for el in media.current_user_elements(plain_ev)] == ["纯文本消息"]
    assert media.current_user_elements(SimpleNamespace()) == []
