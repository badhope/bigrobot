"""safe_fetch 单测：用 httpx.MockTransport 模拟网页、重定向、超限、错误。"""
from __future__ import annotations

import asyncio
import os
from urllib.parse import urlparse

import httpx

from bigrobot_webguard_core import fetcher
from bigrobot_webguard_core.fetcher import extract_main_text, extract_title, safe_fetch
from bigrobot_webguard_core.url_guard import UnsafeUrl

PUBLIC_HOST = "public.test"
CDN_HOST = "cdn.test"
EVIL_HOST = "internal.test"


def fake_checker(url: str) -> str:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeUrl("只支持 http/https")
    host = (p.hostname or "").lower()
    if host in (EVIL_HOST, "169.254.169.254"):
        raise UnsafeUrl("拒绝访问内网地址")
    if host not in (PUBLIC_HOST, CDN_HOST):
        raise UnsafeUrl("未知主机")
    return url


def run(url, handler, **kw):
    kw.setdefault("url_checker", fake_checker)
    return asyncio.run(safe_fetch(url, transport=httpx.MockTransport(handler), **kw))


def test_fetch_html_extracts_text_title_and_drops_scripts():
    html = (
        "<html><head><title> 测试 &amp; 标题 </title><style>.x{color:red}</style></head>"
        "<body><nav>导航 首页 关于</nav><article><h1>主标题</h1>"
        "<p>第一段正文，讲的是某个有趣的事情。</p><script>alert('xss')</script>"
        "<p>第二段正文，补充更多细节。</p></article><footer>版权所有</footer></body></html>"
    )
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["ua"] = request.headers.get("user-agent", "")
        return httpx.Response(200, text=html, headers={"content-type": "text/html; charset=utf-8"})

    r = run(f"https://{PUBLIC_HOST}/article", handler)
    assert r["ok"] is True
    assert r["status"] == 200 and r["redirects"] == 0 and r["truncated"] is False
    assert r["final_url"] == f"https://{PUBLIC_HOST}/article"
    assert "第一段正文" in r["text"] and "第二段正文" in r["text"]
    assert "alert('xss')" not in r["text"] and "color:red" not in r["text"]
    assert r["title"] == "测试 & 标题"
    assert seen["url"] == f"https://{PUBLIC_HOST}/article"
    assert "Mozilla" in seen["ua"]
    assert r["chars"] == len(r["text"])


def test_fetch_follows_safe_redirects_and_reports_final_url():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.path == "/a":
            return httpx.Response(302, headers={"location": "/b"})
        if request.url.path == "/b":
            return httpx.Response(301, headers={"location": f"https://{CDN_HOST}/final"})
        return httpx.Response(200, text="<html><body><p>到站了</p></body></html>", headers={"content-type": "text/html"})

    r = run(f"https://{PUBLIC_HOST}/a", handler)
    assert r["ok"] is True and r["redirects"] == 2
    assert r["final_url"] == f"https://{CDN_HOST}/final"
    assert "到站了" in r["text"]
    assert calls == [f"https://{PUBLIC_HOST}/a", f"https://{PUBLIC_HOST}/b", f"https://{CDN_HOST}/final"]


def test_redirect_to_internal_host_is_blocked_before_request():
    hit_evil = {"n": 0}

    def handler(request):
        if request.url.host == EVIL_HOST:
            hit_evil["n"] += 1
            return httpx.Response(200, text="secret")
        if request.url.path == "/to-evil":
            return httpx.Response(302, headers={"location": f"http://{EVIL_HOST}/admin"})
        if request.url.path == "/to-meta":
            return httpx.Response(307, headers={"location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, text="ok")

    r = run(f"https://{PUBLIC_HOST}/to-evil", handler)
    assert r["ok"] is False and "重定向目标不能访问" in r["error"] and r["redirects"] == 1
    assert hit_evil["n"] == 0  # 从未真正发出对内网地址的请求

    r2 = run(f"https://{PUBLIC_HOST}/to-meta", handler)
    assert r2["ok"] is False and "重定向目标不能访问" in r2["error"]
    assert hit_evil["n"] == 0


def test_relative_redirect_and_redirect_without_location():
    def handler(request):
        if request.url.path == "/rel":
            return httpx.Response(302, headers={"location": "../other?x=1"})
        if request.url.path == "/noloc":
            return httpx.Response(302)
        return httpx.Response(200, text="rel ok", headers={"content-type": "text/plain"})

    ok = run(f"https://{PUBLIC_HOST}/dir/rel", handler)
    assert ok["ok"] is True and "rel ok" in ok["text"]

    bad = run(f"https://{PUBLIC_HOST}/noloc", handler)
    assert bad["ok"] is False and "Location" in bad["error"]


def test_too_many_redirects_aborts():
    def handler(request):
        return httpx.Response(302, headers={"location": f"https://{PUBLIC_HOST}/loop{request.url.path}"})

    r = run(f"https://{PUBLIC_HOST}/start", handler, max_redirects=3)
    assert r["ok"] is False and "重定向次数超过上限" in r["error"]
    assert r["redirects"] == 4

    r0 = run(f"https://{PUBLIC_HOST}/start", handler, max_redirects=0)
    assert r0["ok"] is False and r0["redirects"] == 1


def test_response_size_cap_marks_truncated_and_stops_reading():
    body = ("<p>" + "字" * 5000 + "</p>").encode("utf-8")

    def handler(request):
        return httpx.Response(200, content=body, headers={"content-type": "text/html; charset=utf-8"})

    r = run(f"https://{PUBLIC_HOST}/big", handler, max_bytes=2048, max_chars=6000)
    assert r["ok"] is True and r["truncated"] is True
    assert len(r["text"].encode("utf-8")) <= 2048 + 16  # 原始字节被截断


def test_max_chars_truncates_text():
    html = "<html><body><p>" + ("句子。" * 2000) + "</p></body></html>"

    def handler(request):
        return httpx.Response(200, text=html, headers={"content-type": "text/html; charset=utf-8"})

    r = run(f"https://{PUBLIC_HOST}/long", handler, max_chars=300)
    assert r["ok"] is True and r["truncated"] is True
    assert r["chars"] == 300 == len(r["text"])


def test_http_errors_timeout_and_connect_errors_are_reported():
    def handler_404(request):
        return httpx.Response(404, text="not found")

    r = run(f"https://{PUBLIC_HOST}/missing", handler_404)
    assert r["ok"] is False and "HTTP 404" in r["error"] and r["status"] == 404

    def handler_500(request):
        return httpx.Response(500, text="oops")

    assert "HTTP 500" in run(f"https://{PUBLIC_HOST}/err", handler_500)["error"]

    def handler_timeout(request):
        raise httpx.ReadTimeout("too slow", request=request)

    r2 = run(f"https://{PUBLIC_HOST}/slow", handler_timeout)
    assert r2["ok"] is False and "超时" in r2["error"]

    def handler_connect(request):
        raise httpx.ConnectError("refused", request=request)

    r3 = run(f"https://{PUBLIC_HOST}/down", handler_connect)
    assert r3["ok"] is False and "ConnectError" in r3["error"]


def test_non_textual_content_type_rejected_without_reading_body():
    def handler(request):
        return httpx.Response(200, content=b"\x89PNG....", headers={"content-type": "image/png"})

    r = run(f"https://{PUBLIC_HOST}/pic.png", handler)
    assert r["ok"] is False and "不支持的内容类型" in r["error"] and "image/png" in r["error"]


def test_json_and_plain_text_pass_through():
    def handler_json(request):
        return httpx.Response(200, text='{"hello": "世界"}', headers={"content-type": "application/json; charset=utf-8"})

    r = run(f"https://{PUBLIC_HOST}/api", handler_json)
    assert r["ok"] is True and '"hello"' in r["text"] and "世界" in r["text"]

    def handler_plain(request):
        return httpx.Response(200, text="纯文本内容 plain", headers={"content-type": "text/plain; charset=utf-8"})

    r2 = run(f"https://{PUBLIC_HOST}/note.txt", handler_plain)
    assert r2["ok"] is True and r2["text"] == "纯文本内容 plain"
    assert r2["title"] == ""


def test_gbk_page_is_decoded():
    html = "<html><head><title>中文标题</title></head><body><p>这是国标编码的正文。</p></body></html>"

    def handler(request):
        return httpx.Response(200, content=html.encode("gbk"), headers={"content-type": "text/html; charset=gbk"})

    r = run(f"https://{PUBLIC_HOST}/gbk", handler)
    assert r["ok"] is True
    assert "这是国标编码的正文" in r["text"] and "中文标题" in r["title"]


def test_empty_or_unreadable_page():
    def handler(request):
        return httpx.Response(200, text="<html><body><script>only()</script></body></html>",
                              headers={"content-type": "text/html"})

    r = run(f"https://{PUBLIC_HOST}/empty", handler)
    assert r["ok"] is False and "没有可读文字" in r["error"]


def test_initial_url_is_checked_before_any_request():
    called = {"n": 0}

    def handler(request):
        called["n"] += 1
        return httpx.Response(200, text="x")

    r = run(f"http://{EVIL_HOST}/admin", handler)
    assert r["ok"] is False and "不能打开" in r["error"]
    assert called["n"] == 0

    # 不传 url_checker 时走真实 url_guard：回环地址直接被拒
    r2 = asyncio.run(safe_fetch("http://127.0.0.1:8000/api/config", transport=httpx.MockTransport(handler)))
    assert r2["ok"] is False and "内网地址" in r2["error"]
    assert called["n"] == 0


def test_extract_helpers():
    assert extract_title("<html><title>A &lt;b&gt; C</title></html>") == "A <b> C"
    assert extract_title("no title") == ""
    text = fetcher._html_to_text("<div>甲<br>乙</div><p>丙&nbsp;&amp;&nbsp;丁</p><style>x{}</style>")
    assert "甲" in text and "乙" in text and "丙" in text and "丁" in text and "x{}" not in text
    assert extract_main_text("<p>hello</p>").strip() != ""

def test_verify_option_uses_existing_ca_file():
    """插件 worker 会裁掉 SSL_CERT_FILE，仍要回退到系统 CA 包而不是关闭校验。"""
    opt = fetcher._verify_option()
    assert opt is True or (isinstance(opt, str) and os.path.isfile(opt))


def test_verify_option_prefers_ssl_default_ca_path(tmp_path, monkeypatch):
    ca = tmp_path / "custom-ca.pem"
    ca.write_text("dummy", encoding="utf-8")
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    from types import SimpleNamespace
    monkeypatch.setattr(fetcher.ssl, "get_default_verify_paths",
                        lambda: SimpleNamespace(cafile=str(ca), openssl_cafile=""))
    assert fetcher._verify_option() == str(ca)


def test_fetch_docx_extracts_paragraphs_and_tables():
    import io
    from docx import Document
    doc = Document()
    doc.add_paragraph("这是 Word 正文第一段")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "内容"
    buf = io.BytesIO(); doc.save(buf); raw = buf.getvalue()

    def handler(request):
        return httpx.Response(200, content=raw, headers={
            "content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        })

    r = run(f"https://{PUBLIC_HOST}/report.docx", handler)
    assert r["ok"] is True
    assert "这是 Word 正文第一段" in r["text"]
    assert "项目 | 内容" in r["text"]


def test_fetch_pdf_detected_by_suffix_or_magic():
    from bigrobot_webguard_core.fetcher import extract_document_text
    # minimal bytes not real PDF should fail gracefully as ValueError, not crash
    try:
        extract_document_text(b"not a pdf", "application/pdf", "https://x.test/a.pdf")
    except ValueError as exc:
        assert "PDF" in str(exc) or "解析" in str(exc)
    # text file still works
    text, title = extract_document_text("第一行\n第二行".encode(), "text/plain", "https://x.test/a.txt")
    assert "第一行" in text and title == ""


# ---------------- 第 7 站：DNS 固定连接（防 rebinding）/ Markdown 结构输出 ----------------

def test_dns_pinning_connects_to_verified_ip_with_host_and_sni():
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers.get("host"), request.extensions.get("sni_hostname")))
        return httpx.Response(200, text="<html><body><p>固定 IP 成功</p></body></html>",
                              headers={"content-type": "text/html"})

    resolve_calls = []

    def resolver(host, port):
        resolve_calls.append((host, port))
        return ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"]

    r = asyncio.run(safe_fetch(
        f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
        transport=httpx.MockTransport(handler), resolver=resolver,
    ))
    assert r["ok"] is True and "固定 IP 成功" in r["text"]
    assert r["final_url"] == f"https://{PUBLIC_HOST}/a"
    assert resolve_calls == [(PUBLIC_HOST, 443)]
    # HTTP 层连接的是公网 IP，Host 头与 TLS SNI 仍是原域名
    assert seen[0][0] == "93.184.216.34"
    assert seen[0][1] == PUBLIC_HOST
    assert seen[0][2] == PUBLIC_HOST


def test_dns_pinning_rejects_private_resolution_and_tries_next_ip_on_connect_error():
    called = []

    def handler(request):
        called.append(request.url.host)
        if request.url.host == "93.184.216.34":
            raise httpx.ConnectError("first ip down", request=request)
        return httpx.Response(200, text="<p>第二个 IP 可用</p>", headers={"content-type": "text/html"})

    r = asyncio.run(safe_fetch(
        f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
        transport=httpx.MockTransport(handler),
        resolver=lambda host, port: ["93.184.216.34", "93.184.216.35"],
    ))
    assert r["ok"] is True and "第二个 IP" in r["text"]
    assert called == ["93.184.216.34", "93.184.216.35"]

    # 解析器返回内网地址时整体拒绝，不发出任何请求
    r2 = asyncio.run(safe_fetch(
        f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
        transport=httpx.MockTransport(handler),
        resolver=lambda host, port: ["10.0.0.5", "127.0.0.1"],
    ))
    assert r2["ok"] is False and "不能打开" in r2["error"]
    assert called == ["93.184.216.34", "93.184.216.35"]


def test_dns_pinning_re_resolves_each_redirect_hop():
    calls = []

    def handler(request):
        calls.append((request.url.host, request.url.path))
        if request.url.path == "/a":
            return httpx.Response(302, headers={"location": "/b"})
        return httpx.Response(200, text="<p>跳转后仍固定</p>", headers={"content-type": "text/html"})

    resolver_calls = []

    def resolver(host, port):
        resolver_calls.append(host)
        return ["93.184.216.34"]

    r = asyncio.run(safe_fetch(
        f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
        transport=httpx.MockTransport(handler), resolver=resolver,
    ))
    assert r["ok"] is True and r["redirects"] == 1 and r["final_url"] == f"https://{PUBLIC_HOST}/b"
    assert resolver_calls == [PUBLIC_HOST, PUBLIC_HOST]
    assert calls == [("93.184.216.34", "/a"), ("93.184.216.34", "/b")]


def test_html_and_docx_markdown_structure_output():
    html = (
        "<html><head><title>结构</title></head><body><article><h1>总标题</h1>"
        "<p>正文含<strong>重点</strong>。</p><ul><li>第一条</li><li>第二条</li></ul>"
        "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
        "</article></body></html>"
    )

    def handler(request):
        return httpx.Response(200, text=html, headers={"content-type": "text/html; charset=utf-8"})

    md = run(f"https://{PUBLIC_HOST}/md", handler, markdown=True)
    assert md["ok"] is True
    assert "# 总标题" in md["text"] and "**重点**" in md["text"]
    assert "- 第一条" in md["text"] and "| A | B |" in md["text"]
    plain = run(f"https://{PUBLIC_HOST}/plain", handler, markdown=False)
    assert "# 总标题" not in plain["text"] and "总标题" in plain["text"]

    import io
    from docx import Document
    doc = Document()
    doc.add_heading("一级标题", level=1)
    doc.add_paragraph("普通段落")
    doc.add_paragraph("列表项", style="List Bullet")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"; table.cell(0, 1).text = "内容"
    table.cell(1, 0).text = "a"; table.cell(1, 1).text = "b|b"
    buf = io.BytesIO(); doc.save(buf); raw = buf.getvalue()

    def docx_handler(request):
        return httpx.Response(200, content=raw, headers={
            "content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        })

    r = run(f"https://{PUBLIC_HOST}/report.docx", docx_handler)
    assert r["ok"] is True
    assert "# 一级标题" in r["text"] and "- 列表项" in r["text"]
    assert "| 项目 | 内容 |" in r["text"] and "| --- | --- |" in r["text"]
    assert "b\\|b" in r["text"]


# ---------------- 第 13 站：搜索也要固定公网 IP（防 DNS rebinding）+ 搜索单测 ----------------

BING_HOST = "www.bing.com"
PIN_A = "93.184.216.34"
PIN_B = "93.184.216.35"


def _search_checker(url: str) -> str:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeUrl("只支持 http/https")
    host = (p.hostname or "").lower()
    if host in (EVIL_HOST, "169.254.169.254", "127.0.0.1"):
        raise UnsafeUrl("拒绝访问内网地址")
    if host not in (BING_HOST, CDN_HOST):
        raise UnsafeUrl("未知主机")
    return url


def _rss(items):
    body = "".join(
        f"<item><title>{t}</title><link>{u}</link><description>{d}</description></item>"
        for t, u, d in items
    )
    return f'<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel>{body}</channel></rss>'


def test_search_web_pins_public_ip_sends_host_and_sni_and_parses_rss():
    seen = []
    xml = _rss([
        ("结果一", "https://ok.test/1", "&lt;b&gt;摘要一&lt;/b&gt; 内容"),
        ("结果二", "https://ok.test/2", "摘要二"),
        ("危险脚本", "javascript:alert(1)", "应被过滤"),
        ("带账号", "https://user:pass@ok.test/3", "应被过滤"),
        ("结果三", "https://ok.test/3?q=1", "很长的摘要" * 120),
        ("结果四", "https://ok.test/4", "超出条数上限"),
    ])

    def handler(request):
        seen.append((request.url.host, request.url.path, request.headers.get("host"),
                     request.extensions.get("sni_hostname"), dict(request.url.params)))
        return httpx.Response(200, text=xml, headers={"content-type": "application/rss+xml"})

    resolve_calls = []

    def resolver(host, port):
        resolve_calls.append((host, port))
        return [PIN_A, "2606:2800:220:1:248:1893:25c8:1946"]

    r = asyncio.run(fetcher.search_web(
        "  中文 测试  ", limit=3, url_checker=_search_checker,
        transport=httpx.MockTransport(handler), resolver=resolver,
    ))
    assert r["ok"] is True and r["count"] == 3 and r["engine"] == "bing-rss"
    assert r["query"] == "中文 测试"
    assert [x["title"] for x in r["results"]] == ["结果一", "结果二", "结果三"]
    assert r["results"][0]["snippet"] == "摘要一 内容"
    assert r["results"][2]["snippet"].endswith("…") and len(r["results"][2]["snippet"]) <= 321
    assert resolve_calls == [(BING_HOST, 443)]
    assert seen[0][0] == PIN_A and seen[0][1] == "/search"
    assert seen[0][2] == BING_HOST and seen[0][3] == BING_HOST
    assert seen[0][4]["format"] == "rss" and seen[0][4]["q"] == "中文 测试"


def test_search_web_redirect_is_rechecked_and_re_pinned_each_hop():
    calls = []
    resolver_calls = []
    xml = _rss([("跳转结果", "https://ok.test/after", "摘要")])

    def resolver(host, port):
        resolver_calls.append(host)
        return [PIN_A] if host == BING_HOST else [PIN_B]

    def handler(request):
        calls.append((request.url.host, request.url.path, request.headers.get("host")))
        if request.url.path == "/search":
            return httpx.Response(302, headers={"location": f"https://{CDN_HOST}/rss"})
        return httpx.Response(200, text=xml, headers={"content-type": "application/rss+xml"})

    r = asyncio.run(fetcher.search_web(
        "redirect ok", url_checker=_search_checker,
        transport=httpx.MockTransport(handler), resolver=resolver,
    ))
    assert r["ok"] is True and r["count"] == 1
    assert resolver_calls == [BING_HOST, CDN_HOST]
    assert calls == [(PIN_A, "/search", BING_HOST), (PIN_B, "/rss", CDN_HOST)]


def test_search_web_blocks_unsafe_redirect_private_resolution_and_errors(monkeypatch):
    # 重定向到内网：在请求前就被拦下
    called = []

    def redirect_internal(request):
        called.append(request.url.host)
        return httpx.Response(302, headers={"location": f"http://{EVIL_HOST}/secret"})

    r = asyncio.run(fetcher.search_web(
        "to internal", url_checker=_search_checker,
        transport=httpx.MockTransport(redirect_internal),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r["ok"] is False and "搜索重定向不能访问" in r["error"]
    assert called == [PIN_A]

    # 解析到内网地址：整体拒绝、零请求
    def must_not_call(request):
        raise AssertionError("不应发出请求")

    r2 = asyncio.run(fetcher.search_web(
        "private dns", url_checker=_search_checker,
        transport=httpx.MockTransport(must_not_call),
        resolver=lambda host, port: ["10.0.0.5", "127.0.0.1"],
    ))
    assert r2["ok"] is False and "搜索服务地址不能访问" in r2["error"]

    # 第一个公网 IP 连接失败时切换下一个 IP
    tried = []

    def flaky(request):
        tried.append(request.url.host)
        if request.url.host == PIN_A:
            raise httpx.ConnectError("first down", request=request)
        return httpx.Response(200, text=_rss([("备用 IP", "https://ok.test/2", "ok")]),
                              headers={"content-type": "application/rss+xml"})

    r3 = asyncio.run(fetcher.search_web(
        "flaky", url_checker=_search_checker, transport=httpx.MockTransport(flaky),
        resolver=lambda host, port: [PIN_A, PIN_B],
    ))
    assert r3["ok"] is True and tried == [PIN_A, PIN_B]

    # 全部 IP 连接失败 -> 搜索请求失败
    def down(request):
        raise httpx.ConnectError("all down", request=request)

    r4 = asyncio.run(fetcher.search_web(
        "down", url_checker=_search_checker, transport=httpx.MockTransport(down),
        resolver=lambda host, port: [PIN_A, PIN_B],
    ))
    assert r4["ok"] is False and "搜索请求失败" in r4["error"]

    # 超时 / 非法 XML / HTTP 错误 / 响应过大 / 重定向缺少或过多 Location
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    r5 = asyncio.run(fetcher.search_web(
        "timeout", url_checker=_search_checker, transport=httpx.MockTransport(timeout),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r5["ok"] is False and "搜索超时" in r5["error"]

    r6 = asyncio.run(fetcher.search_web(
        "bad xml", url_checker=_search_checker,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text="<html>not rss</html>")),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r6["ok"] is False and "搜索结果解析失败" in r6["error"]

    r7 = asyncio.run(fetcher.search_web(
        "http 503", url_checker=_search_checker,
        transport=httpx.MockTransport(lambda req: httpx.Response(503)),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r7["ok"] is False and "HTTP 503" in r7["error"]

    calls = {"n": 0}

    def no_redirects(request):
        calls["n"] += 1
        return httpx.Response(302)

    r8 = asyncio.run(fetcher.search_web(
        "no loc", url_checker=_search_checker, transport=httpx.MockTransport(no_redirects),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r8["ok"] is False and "缺少 Location" in r8["error"]

    def loop(request):
        calls["n"] += 1
        return httpx.Response(302, headers={"location": "/again"})

    calls["n"] = 0
    r9 = asyncio.run(fetcher.search_web(
        "loop", url_checker=_search_checker, transport=httpx.MockTransport(loop),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r9["ok"] is False and "重定向过多" in r9["error"] and calls["n"] == 4

    monkeypatch.setattr(fetcher, "MAX_BYTES", 64)
    r10 = asyncio.run(fetcher.search_web(
        "big", url_checker=_search_checker,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text="x" * 500)),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r10["ok"] is False and "响应过大" in r10["error"]

    # 空 query 直接报错；非法初始 URL 在请求前被 checker 拒绝
    r11 = asyncio.run(fetcher.search_web("   ", transport=httpx.MockTransport(must_not_call)))
    assert r11["ok"] is False and "搜索词为空" in r11["error"]

    def deny_all(url):
        raise UnsafeUrl("拒绝访问内网地址")

    r12 = asyncio.run(fetcher.search_web(
        "bad url", url_checker=deny_all, transport=httpx.MockTransport(must_not_call),
    ))
    assert r12["ok"] is False and "拒绝访问内网地址" in r12["error"]


# ---------------- 第 14 站：多 IP 连接超时总预算 + 搜索 Atom 兼容 ----------------

def test_remaining_attempt_timeout_shares_connect_budget():
    import pytest

    base = httpx.Timeout(5.0)
    t1 = fetcher._remaining_attempt_timeout(base, 105.0, now=100.0, attempts_left=1)
    assert t1.as_dict() == {"connect": 5.0, "read": 5.0, "write": 5.0, "pool": 5.0}
    t2 = fetcher._remaining_attempt_timeout(base, 105.0, now=103.0, attempts_left=1)
    assert t2.connect == 2.0 and t2.read == 5.0 and t2.write == 5.0 and t2.pool == 5.0
    # 剩余预算按剩余 IP 数均分：两个 IP 时每个先拿一半，第一个失败后第二个可拿回剩余全部
    t3 = fetcher._remaining_attempt_timeout(base, 105.0, now=100.0, attempts_left=2)
    assert t3.connect == 2.5 and t3.read == 5.0
    t4 = fetcher._remaining_attempt_timeout(base, 105.0, now=102.5, attempts_left=2)
    assert t4.connect == 1.25
    with pytest.raises(httpx.ConnectTimeout):
        fetcher._remaining_attempt_timeout(base, 105.0, now=105.0)
    with pytest.raises(httpx.ConnectTimeout):
        fetcher._remaining_attempt_timeout(base, 105.0, now=106.0)
    assert fetcher._remaining_attempt_timeout(base, None) is None


def test_multi_ip_connect_timeout_budget_is_shared_between_attempts():
    seen = []

    async def handler(request):
        seen.append(dict(request.extensions.get("timeout") or {}))
        if request.url.host == PIN_A:
            await asyncio.sleep(0.05)
            raise httpx.ConnectError("slow first ip", request=request)
        return httpx.Response(200, text="<html><body><p>第二个 IP 成功</p></body></html>",
                              headers={"content-type": "text/html"})

    r = asyncio.run(safe_fetch(
        f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
        transport=httpx.MockTransport(handler),
        resolver=lambda host, port: [PIN_A, PIN_B], timeout_s=1,
    ))
    assert r["ok"] is True and "第二个 IP 成功" in r["text"]
    assert len(seen) == 2
    # 两个 IP 均分 1s 连接预算：第一个约 0.5s；它 0.05s 就失败后，第二个拿回剩余约 0.95s
    assert 0.4 < seen[0]["connect"] <= 0.5
    assert 0.9 < seen[1]["connect"] <= 1.0
    assert seen[0]["connect"] + seen[1]["connect"] <= 1.5
    # 其它超时维度不受影响
    assert seen[0]["read"] == 1.0 and seen[1]["read"] == 1.0


def test_search_web_parses_atom_feed_and_skips_bad_links():
    feed = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>搜索</title>
  <entry>
    <title>Atom 一</title>
    <link rel="self" href="https://ok.test/self"/>
    <link rel="alternate" href="https://ok.test/a1"/>
    <summary type="html">&lt;b&gt;摘要&lt;/b&gt;一</summary>
  </entry>
  <entry>
    <title>危险协议</title>
    <link href="javascript:alert(1)"/>
    <summary>应跳过</summary>
  </entry>
  <entry>
    <title>Atom 二</title>
    <link href="https://ok.test/a2"/>
    <content>正文摘要</content>
  </entry>
</feed>"""

    def handler(request):
        return httpx.Response(200, text=feed, headers={"content-type": "application/atom+xml"})

    r = asyncio.run(fetcher.search_web(
        "atom", limit=5, url_checker=_search_checker,
        transport=httpx.MockTransport(handler),
        resolver=lambda host, port: [PIN_A],
    ))
    assert r["ok"] is True and r["count"] == 2
    assert [x["url"] for x in r["results"]] == ["https://ok.test/a1", "https://ok.test/a2"]
    assert r["results"][0]["title"] == "Atom 一"
    assert r["results"][0]["snippet"] == "摘要 一"
    assert r["results"][1]["snippet"] == "正文摘要"
