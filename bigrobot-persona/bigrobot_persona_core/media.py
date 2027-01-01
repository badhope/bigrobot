"""当前消息的图片提取与多模态内容归一化。

从插件主类抽出的纯逻辑：把 `user_message_alter` / `query.user_message` 的多种
历史形态归一成宿主 `ContentElement`，并递归收集当前消息与引用/合并转发中的
原图（去重、限长），供 persona 注入直接附给主模型。
"""
from __future__ import annotations

import hashlib

from langbot_plugin.api.entities.builtin.provider import message as provider_message


def _normalize_element(item) -> object | None:
    ce = provider_message.ContentElement
    if isinstance(item, ce):
        return item
    if isinstance(item, dict):
        try:
            return ce.model_validate(item)
        except Exception:
            return None
    if isinstance(item, str):
        return ce.from_text(item)
    if hasattr(item, "model_dump"):
        try:
            return ce.model_validate(item.model_dump())
        except Exception:
            pass
    t = getattr(item, "type", None)
    if t == "text":
        return ce.from_text(str(getattr(item, "text", "") or ""))
    if t == "image_base64" and getattr(item, "image_base64", None):
        return ce.from_image_base64(str(item.image_base64))
    if t == "image_url":
        url = getattr(item, "image_url", None)
        url = getattr(url, "url", url)
        if url:
            return ce.from_image_url(str(url))
    return None


def current_user_elements(ev) -> list:
    """取当前用户消息内容；优先保留其它插件/user_message_alter 已写入的部分。"""
    ce = provider_message.ContentElement
    raw = getattr(ev, "user_message_alter", None)
    if isinstance(raw, list):
        return [x for x in (_normalize_element(i) for i in raw) if x is not None]
    if isinstance(raw, str):
        return [ce.from_text(raw)]
    if raw is not None:
        n = _normalize_element(raw)
        return [n] if n is not None else []
    qmsg = getattr(getattr(ev, "query", None), "user_message", None)
    content = getattr(qmsg, "content", None)
    if isinstance(content, list):
        return [x for x in (_normalize_element(i) for i in content) if x is not None]
    if isinstance(content, str):
        return [ce.from_text(content)]
    txt = str(getattr(ev, "text_message", "") or "")
    return [ce.from_text(txt)] if txt else []


def collect_images(chain, *, max_bytes: int = 4 * 1024 * 1024) -> list[dict]:
    """递归收集当前消息与引用/合并转发里的图片（含 data URL），按内容去重。"""
    out: list[dict] = []
    seen: set[str] = set()

    def add(comp, origin: str):
        raw = getattr(comp, "base64", None) or getattr(comp, "base64_data", None)
        if not isinstance(raw, str) or not raw.strip():
            return
        b64 = raw.strip()
        if b64.startswith("base64://"):
            b64 = "data:image/jpeg;base64," + b64[len("base64://"):]
        elif b64.startswith("data:image/"):
            if ";base64," not in b64:
                return
            b64 = b64.split(";base64,", 1)[0] + ";base64," + b64.split(";base64,", 1)[1].strip()
        else:
            b64 = "data:image/jpeg;base64," + b64
        payload = b64.split(";base64,", 1)[-1] if ";base64," in b64 else ""
        if not payload:
            return
        if len(payload) > 4 * ((max_bytes + 2) // 3):
            return
        h = hashlib.sha256(payload.encode("ascii", "ignore")).hexdigest()
        if h in seen:
            return
        seen.add(h)
        out.append({"data": b64, "origin": origin})

    def walk(comps, origin: str, depth: int = 0):
        if depth > 8:
            return
        for comp in comps or []:
            t = str(getattr(comp, "type", "") or comp.__class__.__name__)
            if t in ("Image", "image"):
                add(comp, origin)
            elif t in ("Quote", "quote"):
                walk(getattr(comp, "origin", None) or [], "quote", depth + 1)
            elif t in ("Forward", "forward"):
                for node in getattr(comp, "node_list", None) or []:
                    walk(getattr(node, "message_chain", None) or [], origin, depth + 1)

    walk(chain, "message")
    return out
