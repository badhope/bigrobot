"""文档与网页正文提取器（纯转换逻辑，不依赖网络与插件宿主）。

包含 HTML 纯文本/Markdown 正文提取、标题与字符集识别、PDF/DOCX/纯文本文档解码；
从 fetcher.py 拆出，便于单测与复用。网络访问与 SSRF 防护仍留在 fetcher.py。
"""
from __future__ import annotations

import codecs
import html as _html
import io
import re
from urllib.parse import urlparse

from lxml import html as lxml_html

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


_BOM_ENCODINGS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def _decode(raw: bytes, content_type: str) -> str:
    """按 BOM → HTTP 头声明 → charset-normalizer（候选 utf-8/gb18030/big5）解码。"""
    for bom, enc in _BOM_ENCODINGS:
        if raw.startswith(bom):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                break
    cs = _charset_of(content_type)
    if cs:
        try:
            return raw.decode(cs)
        except (LookupError, UnicodeDecodeError):
            pass
    try:
        from charset_normalizer import from_bytes  # type: ignore

        best = from_bytes(raw, cp_isolation=["utf_8", "gb18030", "big5"]).best()
        if best is not None:
            return str(best)
    except Exception:  # 检测库异常时回退到严格 utf-8/替换解码
        pass
    return raw.decode("utf-8", errors="replace")
