"""extractors 模块单测：文档类型识别、字符集解码与纯文本提取。"""
from __future__ import annotations

from bigrobot_webguard_core import extractors


def test_doc_kind_recognizes_common_document_types():
    assert extractors._doc_kind("application/pdf", "https://x.test/a") == "pdf"
    assert extractors._doc_kind("", "https://x.test/a.PDF?download=1") == "pdf"
    assert extractors._doc_kind("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "") == "docx"
    assert extractors._doc_kind("", "https://x.test/a.md") == "text"
    assert extractors._doc_kind("", "https://x.test/a.doc") == "doc"
    assert extractors._doc_kind("image/png", "https://x.test/a.png") == ""


def test_decode_and_plain_document_extraction_fall_back_to_gb18030():
    raw = "标题\n正文".encode("gb18030")
    assert extractors._decode(raw, "text/plain") == "标题\n正文"
    assert extractors._decode(raw, "text/plain; charset=no-such-charset") == "标题\n正文"
    text, title = extractors.extract_document_text(raw, "text/plain", "https://x.test/a.txt")
    assert text == "标题\n正文"
    assert title == ""


def test_decode_strips_bom_and_honors_meta_charset_without_header():
    html = "<html><head><meta charset=\"gbk\"></head><body>中文正文测试</body></html>".encode("gbk")
    assert "中文正文测试" in extractors._decode(html, "text/html")
    assert extractors._decode(b"\xef\xbb\xbfhello", "text/plain") == "hello"
    assert extractors._decode("中文".encode("utf-16"), "text/plain") == "中文"


def test_decode_detects_big5_without_charset_header():
    raw = "這是繁體中文測試內容".encode("big5")
    assert extractors._decode(raw, "text/html") == "這是繁體中文測試內容"
