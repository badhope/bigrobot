"""第 19 轮加固回归：抓取/搜索参数钳制、校验器异常与网络异常不向调用方抛出。"""
from __future__ import annotations

import asyncio

import httpx

from bigrobot_webguard_core.fetcher import safe_fetch, search_web
from tests.test_fetcher import PIN_A, PUBLIC_HOST, _rss, fake_checker

BING_HOST = "www.bing.com"


def test_safe_fetch_bad_limits_and_exception_checker_return_failure_dict():
    def handler(request):
        return httpx.Response(200, text="<html><body><p>正文内容</p></body></html>",
                              headers={"content-type": "text/html; charset=utf-8"})

    r = asyncio.run(safe_fetch(
        f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
        transport=httpx.MockTransport(handler),
        max_bytes="oops", max_redirects=None, timeout_s=float("nan"), max_chars="?",
    ))
    assert r["ok"] is True and "正文内容" in r["text"]

    r2 = asyncio.run(safe_fetch(
        f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
        transport=httpx.MockTransport(handler),
        max_bytes=True, max_redirects=-5, timeout_s=True,
    ))
    assert r2["ok"] is True

    def broken_checker(url):
        raise RuntimeError("checker bug")

    r3 = asyncio.run(safe_fetch(f"https://{PUBLIC_HOST}/a", url_checker=broken_checker,
                                transport=httpx.MockTransport(handler)))
    assert r3["ok"] is False and "这个链接不能打开" in r3["error"] and "RuntimeError" in r3["error"]

    def boom_transport(request):
        raise RuntimeError("transport bug")

    r4 = asyncio.run(safe_fetch(f"https://{PUBLIC_HOST}/a", url_checker=fake_checker,
                                transport=httpx.MockTransport(boom_transport)))
    assert r4["ok"] is False and "抓取出错" in r4["error"] and "RuntimeError" in r4["error"]


def _checker(url: str) -> str:
    if "bing.com" not in url and "cdn.test" not in url:
        raise ValueError("not allowed")
    return url


def _run_search(query="测试", **kw):
    kw.setdefault("url_checker", _checker)
    kw.setdefault("resolver", lambda host, port: [PIN_A])
    return asyncio.run(search_web(query, **kw))


def test_search_web_clamps_bad_limit_and_timeout():
    xml = _rss([(f"结果{i}", f"https://ok.test/{i}", f"摘要{i}") for i in range(12)])

    def handler(request):
        return httpx.Response(200, text=xml, headers={"content-type": "application/rss+xml"})

    for limit, expected in (("3", 3), (100, 8), (True, 5), ("bad", 5), (None, 5)):
        r = _run_search(limit=limit, timeout_s=float("nan"), transport=httpx.MockTransport(handler))
        assert r["ok"] is True, r
        assert r["count"] == expected, (limit, r["count"])


def test_search_web_checker_and_transport_errors_return_dict():
    r = _run_search(url_checker=lambda url: (_ for _ in ()).throw(RuntimeError("bad checker")))
    assert r["ok"] is False and "搜索服务地址不能访问" in r["error"] and "RuntimeError" in r["error"]

    def boom(request):
        raise RuntimeError("search transport crashed")

    r2 = _run_search(transport=httpx.MockTransport(boom))
    assert r2["ok"] is False and "搜索出错" in r2["error"] and "RuntimeError" in r2["error"]

    r3 = _run_search(transport=httpx.MockTransport(lambda req: httpx.Response(200, text="not xml")))
    assert r3["ok"] is False and "解析失败" in r3["error"]

    empty = _run_search(query=None)
    assert empty["ok"] is False and empty["error"] == "搜索词为空"
    num = _run_search(query=123, limit=3, transport=httpx.MockTransport(
        lambda req: httpx.Response(200, text=_rss([("a", "https://ok.test/a", "b")]),
                                   headers={"content-type": "application/rss+xml"})))
    assert num["ok"] is True and num["query"] == "123" and num["count"] == 1
