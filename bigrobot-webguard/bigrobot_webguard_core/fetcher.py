"""SSRF 安全的网页抓取器：逐跳校验重定向 + 流式限长 + 正文提取。

移植自 BigRobot `core/tools.py::tool_read_webpage` / `_extract_main_text` /
`_html_to_text` 与 `core/extensions.py::install_from_url` 的逐跳校验思路（MIT），
改成不依赖全局配置的纯异步函数，便于测试与在 LangBot 插件里复用。
"""
from __future__ import annotations

import html as _html
import io
import ipaddress
import os
import re
import time
from dataclasses import asdict, dataclass
from typing import Callable, Optional
from urllib.parse import urlencode, urljoin, urlparse

import httpx
from defusedxml import ElementTree as DefusedET
from lxml import html as lxml_html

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


def _html_to_text(raw: str) -> str:
    """HTML 片段 → 纯文本（用 lxml 解析，避免正则清洗在畸形 HTML 上丢正文）。"""
    if not raw:
        return ""
    try:
        doc = lxml_html.fromstring(raw)
        for bad in doc.xpath("//script|//style|//noscript|//svg|//template"):
            bad.drop_tree()
        text = " ".join(t.strip() for t in doc.itertext() if t and t.strip())
    except Exception:
        text = _html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    text = re.sub(r"[ \t\xa0\r]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_DOC_SUFFIXES = (".pdf", ".docx", ".doc", ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".xml", ".log", ".yaml", ".yml")


def _doc_kind(content_type: str = "", url: str = "") -> str:
    """识别可解析的文档类型：pdf / docx / doc(旧版不支持) / text。"""
    ct = (content_type or "").lower()
    path = urlparse(url or "").path.lower()
    if "pdf" in ct or path.endswith(".pdf"):
        return "pdf"
    if "wordprocessingml" in ct or path.endswith(".docx"):
        return "docx"
    if "msword" in ct or path.endswith(".doc"):
        return "doc"
    if any(path.endswith(suf) for suf in _DOC_SUFFIXES if suf not in (".pdf", ".docx", ".doc")):
        return "text"
    return ""


def extract_document_text(raw: bytes, content_type: str = "", url: str = "") -> tuple[str, str]:
    """从 PDF / DOCX / 纯文本里抽正文；返回 (text, title)。失败抛 ValueError。"""
    kind = _doc_kind(content_type, url)
    if not kind:
        if raw.startswith(b"%PDF-"):
            kind = "pdf"
        elif raw[:4] == b"PK\x03\x04" and "word" in (content_type or "").lower():
            kind = "docx"
    if kind == "pdf":
        try:
            from pypdf import PdfReader  # type: ignore
        except Exception as exc:
            raise ValueError("服务器缺少 PDF 解析库") from exc
        try:
            reader = PdfReader(io.BytesIO(raw))
        except Exception as exc:
            raise ValueError(f"PDF 打不开（{type(exc).__name__}）") from exc
        pages = list(reader.pages)[:40]
        parts = []
        for page in pages:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            if text.strip():
                parts.append(text.strip())
        title = ""
        try:
            title = str((reader.metadata or {}).get("/Title") or "")[:200]
        except Exception:
            pass
        return "\n".join(parts).strip(), title
    if kind == "docx":
        try:
            from docx import Document  # type: ignore
        except Exception as exc:
            raise ValueError("服务器缺少 Word 解析库") from exc
        try:
            doc = Document(io.BytesIO(raw))
        except Exception as exc:
            raise ValueError(f"Word 文档打不开（{type(exc).__name__}）") from exc
        parts = _docx_to_markdown(doc)
        title = ""
        try:
            title = str(doc.core_properties.title or "")[:200]
        except Exception:
            pass
        if not title and parts:
            title = parts[0][:80]
        return "\n".join(parts).strip(), title
    if kind == "doc":
        raise ValueError("旧版 .doc 暂不支持，请另存为 docx 或 pdf")
    decoded = _decode(raw, content_type)
    if "html" in (content_type or "").lower() or "<html" in decoded[:3000].lower() or "<title" in decoded[:3000].lower():
        return extract_main_text(decoded, markdown=True), extract_title(decoded)
    return decoded.strip(), ""


def extract_main_text(raw: str, *, markdown: bool = False) -> str:
    """HTML → 正文。优先 trafilatura（生态正文抽取器），失败时退回 lxml 文本清洗。

    markdown=True 时保留标题/列表/表格等结构（MarkItDown 式 Markdown 输出思路，
    直接复用 trafilatura 的 markdown 输出，不引入额外重依赖）。
    """
    if not raw:
        return ""
    if "<" in raw:  # 纯 JSON / 纯文本不必过正文抽取
        try:
            import trafilatura  # type: ignore

            out = trafilatura.extract(
                raw,
                include_comments=False,
                include_tables=True,
                include_links=markdown,
                include_formatting=markdown,
                output_format="markdown" if markdown else "txt",
                favor_precision=True,
                deduplicate=True,
            )
            if out and out.strip():
                return out.strip()
        except Exception:  # 解析失败不能阻断读取（HTML 畸形很常见）
            pass
    return _html_to_text(raw)


def _md_cell(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("|", "\\|").strip()


def _docx_to_markdown(doc) -> list[str]:
    """Word → Markdown：保留标题层级、列表与表格（表格输出 Markdown 管道表）。"""
    parts: list[str] = []
    for para in doc.paragraphs:
        text = (para.text or "").strip()
        if not text:
            continue
        style = ""
        try:
            style = str(para.style.name or "") if para.style is not None else ""
        except Exception:
            style = ""
        low = style.lower()
        if low.startswith("heading"):
            m = re.search(r"(\d+)", style)
            level = max(1, min(6, int(m.group(1)) if m else 1))
            parts.append("#" * level + " " + text)
        elif "list bullet" in low:
            parts.append("- " + text)
        elif "list number" in low:
            parts.append("1. " + text)
        else:
            parts.append(text)
    for table in doc.tables:
        rows: list[list[str]] = []
        for row in table.rows:
            cells = [_md_cell(c.text) for c in row.cells]
            if any(cells):
                rows.append(cells)
        if not rows:
            continue
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
        lines.extend("| " + " | ".join(r) + " |" for r in rows[1:])
        parts.append("\n".join(lines))
    return parts

def extract_title(raw: str) -> str:
    if not raw:
        return ""
    try:
        doc = lxml_html.fromstring(raw)
        nodes = doc.xpath("//title")
        title = nodes[0].text_content() if nodes else ""
    except Exception:
        return ""
    return re.sub(r"\s+", " ", title).strip()[:200]

def _charset_of(content_type: str) -> str:
    m = re.search(r"charset=([\w\-]+)", (content_type or "").lower())
    return m.group(1) if m else ""


def _verify_option() -> str | bool:
    """用系统 CA 包校验证书。LangBot 插件 worker 会裁掉环境变量（包括
    SSL_CERT_FILE），导致默认 CA 路径不信任本机代理证书；这里显式回退到
    操作系统信任库，不关闭 TLS 校验。"""
    for path in (os.environ.get("SSL_CERT_FILE"), "/etc/ssl/certs/ca-certificates.crt",
                 "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem"):
        if path and os.path.isfile(path):
            return path
    return True


def _decode(raw: bytes, content_type: str) -> str:
    candidates = []
    cs = _charset_of(content_type)
    if cs:
        candidates.append(cs)
    # 常见中文站声明错误时的兜底：先用 utf-8，失败再试 gb18030
    candidates += ["utf-8", "gb18030"]
    for enc in candidates:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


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

    limit_chars = _clamp_chars(max_chars)
    limit_bytes = max(1024, min(int(max_bytes), 20_000_000))
    hops_allowed = max(0, min(int(max_redirects), 10))
    timeout = httpx.Timeout(max(1.0, min(float(timeout_s), 60.0)))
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
    q = (query or "").strip()
    if not q:
        return {"ok": False, "query": "", "engine": "bing-rss", "results": [], "error": "搜索词为空"}
    try:
        n = max(3, min(8, int(limit)))
    except (TypeError, ValueError):
        n = 5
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
    timeout = httpx.Timeout(max(3.0, min(float(timeout_s), 30.0)))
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
