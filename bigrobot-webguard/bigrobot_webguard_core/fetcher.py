"""SSRF 安全的网页抓取器：逐跳校验重定向 + 流式限长 + 正文提取。

移植自 BigRobot `core/tools.py::tool_read_webpage` / `_extract_main_text` /
`_html_to_text` 与 `core/extensions.py::install_from_url` 的逐跳校验思路（MIT），
改成不依赖全局配置的纯异步函数，便于测试与在 LangBot 插件里复用。
"""
from __future__ import annotations

import ipaddress
import math
import os
import ssl
import time
from dataclasses import asdict, dataclass
from typing import Callable, Optional
from urllib.parse import urlencode, urljoin, urlparse

import httpx
from defusedxml import ElementTree as DefusedET

from . import url_guard
from .url_guard import MAX_BYTES, MAX_REDIRECTS, UnsafeUrl

MAX_CHARS = 6000
MIN_CHARS = 200
DEFAULT_CHARS = 2000

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; BigRobotWebguard/1.0; +https://github.com/badhope/bigrobot)",
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,application/pdf,q=0.8,application/vnd.openxmlformats-officedocument.wordprocessingml.document;q=0.8,text/plain;q=0.7,*/*;q=0.1",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
}
_REDIRECT_CODES = {301, 302, 303, 307, 308}
_TEXTUAL_TYPES = ("text/", "application/xhtml", "application/xml", "application/json")

UrlChecker = Callable[[str], str]
IpResolver = Callable[[str, int], list[str]]
_MAX_PINNED_IPS = 3


@dataclass
class FetchResult:
    ok: bool = False
    url: str = ""
    final_url: str = ""
    status: int = 0
    title: str = ""
    text: str = ""
    chars: int = 0
    truncated: bool = False
    redirects: int = 0
    content_type: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _ok(url: str, **kw) -> dict:
    return FetchResult(ok=True, url=url, **kw).to_dict()


def _fail(url: str, error: str, **kw) -> dict:
    return FetchResult(ok=False, url=url, error=error, **kw).to_dict()


def _clamp_chars(value) -> int:
    try:
        n = int(str(value))
    except (TypeError, ValueError):
        return DEFAULT_CHARS
    return max(MIN_CHARS, min(MAX_CHARS, n))


def _clamp_int(value, default: int, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, n))


def _clamp_float(value, default: float, lo: float, hi: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(n):
        return default
    return max(lo, min(hi, n))


from .extractors import (
    _decode,
    _doc_kind,
    _html_to_text,
    extract_document_text,
    extract_main_text,
    extract_title,
)


def _verify_option() -> str | bool:
    """用系统 CA 包校验证书。LangBot 插件 worker 会裁掉环境变量（包括
    SSL_CERT_FILE），导致默认 CA 路径不信任本机代理证书；这里优先采用
    标准库 ssl.get_default_verify_paths() 的平台路径，再查常见 Linux 路径，
    不关闭 TLS 校验。"""
    defaults = ssl.get_default_verify_paths()
    for path in (os.environ.get("SSL_CERT_FILE"), defaults.cafile, defaults.openssl_cafile,
                 "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
                 "/etc/ssl/cert.pem"):
        if path and os.path.isfile(path):
            return path
    return True




def _order_ips(ips: list[str]) -> list[str]:
    """IPv4/IPv6 交替排列，最多试前 3 个（避免单一地址族不可达时整站失败）。"""
    if not ips:
        return []
    first_is_v6 = ":" in ips[0]
    preferred = [ip for ip in ips if (":" in ip) == first_is_v6]
    other = [ip for ip in ips if (":" in ip) != first_is_v6]
    ordered: list[str] = []
    for i in range(max(len(preferred), len(other))):
        if i < len(preferred):
            ordered.append(preferred[i])
        if i < len(other):
            ordered.append(other[i])
    return ordered[:_MAX_PINNED_IPS]


def _pin_targets(url_str: str, resolver: IpResolver) -> tuple[httpx.URL, list[str]]:
    """把已经校验过的 URL 解析成待连接的 IP 列表（之后连接只连 IP，不再二次 DNS）。"""
    u = httpx.URL(url_str)
    host = u.host
    if not host:
        raise UnsafeUrl("URL 缺少主机名")
    if url_guard.is_metadata_host(host):
        raise UnsafeUrl("拒绝访问云元数据地址")
    port = u.port or (443 if u.scheme == "https" else 80)
    try:
        raw_ips = resolver(host, port)
    except UnsafeUrl:
        raise
    except Exception as exc:  # noqa: BLE001
        raise UnsafeUrl(f"域名解析失败：{host}") from exc
    good: list[str] = []
    for raw in raw_ips or []:
        text = str(raw).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(text)
        except ValueError:
            continue
        if url_guard.is_public_ip(ip) and text not in good:
            good.append(text)
    if not good:
        raise UnsafeUrl(f"域名没有可用公网地址：{host}")
    return u, _order_ips(good)


def _remaining_attempt_timeout(
    timeout: httpx.Timeout,
    deadline: Optional[float],
    now: Optional[float] = None,
    attempts_left: int = 1,
) -> Optional[httpx.Timeout]:
    """多 IP 重试时让连接超时总预算覆盖全部尝试（学自 safehttpx 的 connect deadline）。

    deadline 为 None 表示只有单个目标，沿用客户端默认超时；剩余预算按剩余 IP 数均分
    （先试的 IP 不会一次耗尽后续机会），预算耗尽直接抛 ConnectTimeout，由外层统一
    转成「超时」错误，不再给后续 IP 重新发一份完整超时。
    """
    if deadline is None:
        return None
    remaining = deadline - (time.monotonic() if now is None else now)
    if remaining <= 0:
        raise httpx.ConnectTimeout("连接超时总预算已用尽")
    share = remaining / max(1, attempts_left)
    base_connect = timeout.connect
    connect = share if base_connect is None else min(base_connect, share)
    return httpx.Timeout(connect=connect, read=timeout.read, write=timeout.write, pool=timeout.pool)


async def _send_pinned_get(
    client: httpx.AsyncClient,
    targets: list[Optional[str]],
    current: str,
    url_obj: Optional[httpx.URL],
    timeout: httpx.Timeout,
) -> httpx.Response:
    """按顺序向 targets 发 GET；连接前失败换下一个 IP，连接超时总预算不随 IP 数放大。"""
    deadline: Optional[float] = None
    if len(targets) > 1 and timeout.connect is not None:
        deadline = time.monotonic() + timeout.connect
    resp = None
    last_connect_exc: Optional[Exception] = None
    req = None
    total_targets = len(targets)
    for index, ip in enumerate(targets):
        req_headers = None
        req_extensions = None
        req_url = current
        if ip is not None and url_obj is not None:
            req_url = str(url_obj.copy_with(host=ip))
            req_headers = {"Host": url_obj.netloc.decode("ascii")}
            req_extensions = {"sni_hostname": url_obj.host}
        attempt_timeout = _remaining_attempt_timeout(timeout, deadline, attempts_left=total_targets - index)
        try:
            if attempt_timeout is None:
                req = client.build_request("GET", req_url, headers=req_headers, extensions=req_extensions)
            else:
                req = client.build_request(
                    "GET", req_url, headers=req_headers, extensions=req_extensions, timeout=attempt_timeout
                )
            resp = await client.send(req, stream=True)
            break
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            last_connect_exc = exc
            resp = None
            continue
    if resp is None:
        if last_connect_exc is not None:
            raise last_connect_exc
        raise httpx.ConnectError("connect failed", request=req)
    return resp


async def safe_fetch(
    url: str,
    *,
    max_chars: int = DEFAULT_CHARS,
    max_bytes: int = MAX_BYTES,
    max_redirects: int = MAX_REDIRECTS,
    timeout_s: float = 15.0,
    url_checker: Optional[UrlChecker] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    markdown: bool = True,
    resolver: Optional[IpResolver] = None,
) -> dict:
    """抓取公网网页并返回正文。任何失败都返回 ok=False 的 dict，不抛网络异常。

    防 DNS rebinding：使用默认校验器（或显式传 resolver）时，每一跳校验完立即把
    主机名解析成公网 IP，之后请求连接的就是这个 IP（Host 头与 TLS SNI 仍用原主机名），
    不会让 httpx 在连接时再解析一次域名而被短 TTL DNS 换成内网地址。
    """
    checker: UrlChecker = url_checker or url_guard.check_url
    pin_resolver: Optional[IpResolver] = resolver
    if pin_resolver is None and url_checker is None:
        pin_resolver = url_guard.resolve_public
    try:
        current = checker(url)
    except UnsafeUrl as exc:
        return _fail(str(url or ""), f"这个链接不能打开：{exc}")
    except Exception as exc:  # noqa: BLE001 —— 参数/校验器异常也返回失败 dict
        return _fail(str(url or ""), f"这个链接不能打开（{type(exc).__name__}）")

    limit_chars = _clamp_chars(max_chars)
    limit_bytes = _clamp_int(max_bytes, MAX_BYTES, 1024, 20_000_000)
    hops_allowed = _clamp_int(max_redirects, MAX_REDIRECTS, 0, 10)
    timeout = httpx.Timeout(_clamp_float(timeout_s, 15.0, 1.0, 60.0))
    redirects = 0

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            verify=_verify_option(),
            follow_redirects=False,
            headers=_HEADERS,
            transport=transport,
        ) as client:
            while True:
                targets: list[Optional[str]] = [None]
                url_obj: Optional[httpx.URL] = None
                if pin_resolver is not None:
                    try:
                        url_obj, ips = _pin_targets(current, pin_resolver)
                    except UnsafeUrl as exc:
                        return _fail(url, f"这个链接不能打开：{exc}", redirects=redirects)
                    targets = list(ips)

                # 依次尝试校验过的公网 IP（只有连接建立前失败才换下一个 IP；连接超时共享总预算）
                resp = await _send_pinned_get(client, targets, current, url_obj, timeout)
                try:
                    status = resp.status_code
                    if status in _REDIRECT_CODES:
                        location = resp.headers.get("location") or resp.headers.get("Location") or ""
                        if not location:
                            return _fail(url, "页面返回重定向但没有 Location 头", status=status, redirects=redirects)
                        redirects += 1
                        if redirects > hops_allowed:
                            return _fail(url, f"重定向次数超过上限（{hops_allowed} 跳），已停止", status=status, redirects=redirects)
                        nxt = urljoin(current, location.strip())
                        try:
                            current = checker(nxt)
                        except UnsafeUrl as exc:
                            return _fail(url, f"重定向目标不能访问：{exc}", status=status, redirects=redirects)
                        continue

                    content_type = (resp.headers.get("content-type") or "").strip()
                    ctype_l = content_type.lower()
                    doc_kind = _doc_kind(content_type, current)
                    if ctype_l and not any(t in ctype_l for t in _TEXTUAL_TYPES) and not doc_kind and "octet-stream" not in ctype_l:
                        return _fail(url, f"不支持的内容类型：{content_type.split(';')[0][:60]}（支持网页/文本/PDF/Word）",
                                     status=status, redirects=redirects, content_type=content_type)

                    if status >= 400:
                        return _fail(url, f"页面返回 HTTP {status}", status=status,
                                     redirects=redirects, content_type=content_type)

                    chunks: list[bytes] = []
                    total = 0
                    truncated = False
                    async for chunk in resp.aiter_bytes():
                        if not chunk:
                            continue
                        if total + len(chunk) > limit_bytes:
                            chunks.append(chunk[: limit_bytes - total])
                            truncated = True
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                    raw = b"".join(chunks)
                    final_url = current
                finally:
                    await resp.aclose()
                break
    except httpx.TimeoutException:
        return _fail(url, "抓取超时", redirects=redirects)
    except httpx.HTTPError as exc:
        return _fail(url, f"打不开这个页面（{type(exc).__name__}）", redirects=redirects)
    except UnsafeUrl as exc:  # 理论上前面已处理，兜底
        return _fail(url, f"这个链接不能打开：{exc}", redirects=redirects)
    except Exception as exc:  # noqa: BLE001 —— 抓取器不向对话管线抛异常
        return _fail(url, f"抓取出错（{type(exc).__name__}: {exc}）"[:200], redirects=redirects)

    final_kind = _doc_kind(content_type, final_url) or _doc_kind(content_type, current)
    if final_kind in ("pdf", "docx", "doc") or raw.startswith(b"%PDF-") or (
        raw[:4] == b"PK\x03\x04" and "word" in ctype_l
    ):
        try:
            text, title = extract_document_text(raw, content_type, final_url)
        except ValueError as exc:
            return _fail(url, str(exc), status=status, final_url=final_url,
                         redirects=redirects, content_type=content_type, truncated=truncated)
    else:
        decoded = _decode(raw, content_type)
        if "html" in ctype_l or "<html" in decoded[:3000].lower() or "<title" in decoded[:3000].lower():
            text = extract_main_text(decoded, markdown=markdown)
            title = extract_title(decoded[:200_000])
        else:
            text = decoded.strip()
            title = ""
    if not text.strip():
        return _fail(url, "页面打开了，但没有可读文字（可能是纯图、扫描件或需要登录）",
                     status=status, final_url=final_url, redirects=redirects,
                     content_type=content_type, truncated=truncated)
    if len(text) > limit_chars:
        text = text[:limit_chars]
        truncated = True
    return _ok(
        url,
        final_url=final_url,
        status=status,
        title=title,
        text=text,
        chars=len(text),
        truncated=truncated,
        redirects=redirects,
        content_type=content_type,
    )

def _search_error(query: str, error: str) -> dict:
    return {"ok": False, "query": query, "engine": "bing-rss", "results": [], "error": error}


def _clean_result_link(link: str) -> str:
    """搜索结果链接只保留合法的 http/https 绝对地址，过滤 javascript:/data: 等危险协议。"""
    link = (link or "").strip()
    if not link or any(ord(ch) < 0x20 for ch in link):
        return ""
    try:
        parsed = urlparse(link)
        host = parsed.hostname
    except ValueError:
        return ""
    if (parsed.scheme or "").lower() not in ("http", "https") or not host:
        return ""
    if parsed.username is not None or parsed.password is not None:
        return ""
    return link


def _local_tag(tag) -> str:
    return str(tag or "").rsplit("}", 1)[-1].lower()


def _child_text(parent, name: str) -> str:
    for child in list(parent):
        if _local_tag(child.tag) == name:
            return "".join(child.itertext()).strip()
    return ""


def _atom_link(entry) -> str:
    fallback = ""
    for child in list(entry):
        if _local_tag(child.tag) != "link":
            continue
        href = str(child.attrib.get("href") or "").strip()
        if not href:
            continue
        rel = str(child.attrib.get("rel") or "alternate").strip().lower()
        if rel == "alternate":
            return href
        if not fallback:
            fallback = href
    return fallback


def _parse_search_feed(content: bytes, limit: int) -> Optional[list[dict]]:
    """解析 Bing 搜索的 RSS 或 Atom 响应；非这两种根元素返回 None（视作解析失败）。"""
    root = DefusedET.fromstring(content)
    root_tag = _local_tag(root.tag)
    items: list[dict] = []
    if root_tag == "rss":
        for channel in list(root):
            if _local_tag(channel.tag) != "channel":
                continue
            for item in list(channel):
                if _local_tag(item.tag) != "item":
                    continue
                title = _child_text(item, "title")
                link = _clean_result_link(_child_text(item, "link"))
                desc = _html_to_text(_child_text(item, "description"))
                items.append({"title": title, "url": link, "snippet": desc})
    elif root_tag == "feed":
        for entry in list(root):
            if _local_tag(entry.tag) != "entry":
                continue
            title = _child_text(entry, "title")
            link = _clean_result_link(_atom_link(entry))
            raw_desc = _child_text(entry, "summary") or _child_text(entry, "content")
            desc = _html_to_text(raw_desc)
            items.append({"title": title, "url": link, "snippet": desc})
    else:
        return None
    out: list[dict] = []
    for it in items:
        if not it["title"] or not it["url"]:
            continue
        desc = it["snippet"]
        if len(desc) > 320:
            desc = desc[:320].rstrip() + "…"
        out.append({"title": it["title"][:180], "url": it["url"], "snippet": desc})
        if len(out) >= limit:
            break
    return out


async def search_web(
    query: str,
    *,
    limit: int = 5,
    timeout_s: float = 15.0,
    url_checker: Optional[UrlChecker] = None,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    resolver: Optional[IpResolver] = None,
) -> dict:
    """用必应 RSS 搜索结果做轻量联网搜索，返回标题/链接/摘要。

    与 safe_fetch 相同：默认使用 url_guard.check_url 逐跳校验，并把域名解析成
    公网 IP 后固定连接（Host 头与 TLS SNI 保留原域名），每个重定向跳都重新校验、
    重新解析并重试多个 IP，防止 DNS rebinding / 本机 hosts 绕过 SSRF 检查。
    """
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "query": "", "engine": "bing-rss", "results": [], "error": "搜索词为空"}
    n = _clamp_int(limit, 5, 3, 8)
    url = "https://www.bing.com/search?" + urlencode(
        {"format": "rss", "q": q[:200], "setlang": "zh-hans", "mkt": "zh-CN"}
    )
    checker: UrlChecker = url_checker or url_guard.check_url
    pin_resolver: Optional[IpResolver] = resolver
    if pin_resolver is None and url_checker is None:
        pin_resolver = url_guard.resolve_public
    try:
        current = checker(url)
    except UnsafeUrl as exc:
        return _search_error(q, str(exc))
    except Exception as exc:  # noqa: BLE001
        return _search_error(q, f"搜索服务地址不能访问（{type(exc).__name__}）")
    timeout = httpx.Timeout(_clamp_float(timeout_s, 15.0, 3.0, 30.0))
    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            verify=_verify_option(),
            follow_redirects=False,
            headers=_HEADERS,
            transport=transport,
        ) as client:
            redirects = 0
            content = b""
            while True:
                targets: list[Optional[str]] = [None]
                url_obj: Optional[httpx.URL] = None
                if pin_resolver is not None:
                    try:
                        url_obj, ips = _pin_targets(current, pin_resolver)
                    except UnsafeUrl as exc:
                        return _search_error(q, f"搜索服务地址不能访问：{exc}")
                    targets = list(ips)

                resp = await _send_pinned_get(client, targets, current, url_obj, timeout)
                try:
                    status = resp.status_code
                    if status in _REDIRECT_CODES:
                        location = resp.headers.get("location") or ""
                        if not location:
                            return _search_error(q, "搜索服务重定向缺少 Location")
                        redirects += 1
                        if redirects > MAX_REDIRECTS:
                            return _search_error(q, "搜索服务重定向过多")
                        nxt = urljoin(current, location.strip())
                        try:
                            current = checker(nxt)
                        except UnsafeUrl as exc:
                            return _search_error(q, f"搜索重定向不能访问：{exc}")
                        continue
                    if status >= 400:
                        return _search_error(q, f"搜索服务返回 HTTP {status}")
                    chunks, total = [], 0
                    async for chunk in resp.aiter_bytes():
                        if not chunk:
                            continue
                        if total + len(chunk) > MAX_BYTES:
                            return _search_error(q, "搜索结果响应过大")
                        chunks.append(chunk)
                        total += len(chunk)
                    content = b"".join(chunks)
                    break
                finally:
                    await resp.aclose()
        out = _parse_search_feed(content, n)
        if out is None:
            return _search_error(q, "搜索结果解析失败（返回的不是 RSS/Atom）")
        return {"ok": True, "query": q, "engine": "bing-rss", "count": len(out), "results": out}
    except httpx.TimeoutException:
        return _search_error(q, "搜索超时")
    except UnsafeUrl as exc:
        return _search_error(q, f"搜索重定向不能访问：{exc}")
    except DefusedET.ParseError:
        return _search_error(q, "搜索结果解析失败")
    except httpx.HTTPError as exc:
        return _search_error(q, f"搜索请求失败（{type(exc).__name__}）")
    except Exception as exc:  # noqa: BLE001
        return _search_error(q, f"搜索出错（{type(exc).__name__}: {exc}）"[:200])
