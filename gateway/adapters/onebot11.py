"""OneBot v11 适配器：把现有 mapping 纯函数包装成标准接口。

不新写逻辑，只做接口适配——mapping.py 的解析规则保持不变，
这样现有 14 个 mapping 单测继续有效。
"""
from __future__ import annotations

import base64
import re

from gateway.adapters.base import (
    CAP_DELETE_MSG,
    CAP_GROUP_ADMIN,
    CAP_GROUP_MEMBER_LIST,
    CAP_MESSAGE_HISTORY,
    CAP_SEND_FILE,
    CAP_SEND_IMAGE,
    CAP_SEND_TEXT,
    NormalizedMessage,
    SendResult,
)
from gateway.mapping import GatewayEvent, from_onebot_v11, reply_segments



_CQ_TOKEN = re.compile(r"\[CQ:([A-Za-z0-9_\-]+)((?:,[^\]]*)?)\]")
_CQ_UNESC = {"&amp;": "&", "&#91;": "[", "&#93;": "]", "&lt;": "<", "&gt;": ">", "&#44;": ","}


def _unescape(text: str) -> str:
    for k, v in _CQ_UNESC.items():
        text = text.replace(k, v)
    return text


def to_segments(text: str) -> list[dict]:
    """把含 CQ 码的字符串转成消息段数组。

    不再让协议端去解析整串 CQ：base64 图片串太长时，NapCat 解析失败就把
    整段 base64 当纯文本发出去，群里看到的就是一堆乱码。转成数组后文本与
    图片各走各的字段，不存在「解析半截」这种情况。
    """
    out: list[dict] = []
    pos = 0
    for m in _CQ_TOKEN.finditer(text or ""):
        if m.start() > pos:
            chunk = _unescape(text[pos:m.start()])
            if chunk:
                out.append({"type": "text", "data": {"text": chunk}})
        key, raw = m.group(1), m.group(2).lstrip(",")
        data = {}
        for pair in raw.split(",") if raw else []:
            if "=" in pair:
                k, v = pair.split("=", 1)
                data[k] = _unescape(v)
        kind = {"face": "face", "image": "image", "reply": "reply",
                "at": "at", "record": "record", "video": "video",
                "mface": "mface"}.get(key)
        if kind == "image":
            file = data.get("file") or data.get("url") or ""
            if file:
                out.append({"type": "image", "data": {"file": file}})
        elif kind == "reply" and data.get("id"):
            out.append({"type": "reply", "data": {"id": data["id"]}})
        elif kind == "at" and data.get("qq"):
            out.append({"type": "at", "data": {"qq": data["qq"]}})
        elif kind == "face" and data.get("id"):
            out.append({"type": "face", "data": {"id": data["id"]}})
        elif kind in ("record", "video") and data.get("file"):
            out.append({"type": kind, "data": {"file": data["file"]}})
        elif kind == "mface":
            # 商城表情：emoji_id/package_id/key 缺一不可，少字段协议端不认
            need = ("emoji_id", "emoji_package_id", "key")
            if all(data.get(k) for k in need):
                out.append({"type": "mface", "data": data})
        pos = m.end()
    if pos < len(text or ""):
        rest = _unescape(text[pos:])
        if rest:
            out.append({"type": "text", "data": {"text": rest}})
    return out


class OneBot11Adapter:
    """OneBot v11 适配器。

    bot 由外部注入（NoneBot 的 Bot 实例），便于单测时替换为假对象。
    """

    name = "onebot_v11"

    def __init__(self, bot=None, max_chars: int = 4500):
        self._bot = bot
        self._bots: dict[str, object] = {}
        self._max_chars = max_chars

    def bind(self, bot) -> None:
        """绑定/更换底层 bot（网关启动或重连后调用）。

        多账号时按 self_id 记一份，发送回复按消息来源账号取 bot；
        只留一个 _bot 会让 A 号收到的消息被 B 号发出去。
        """
        self._bot = bot
        if bot is not None:
            self._bots[str(getattr(bot, "self_id", "") or "")] = bot

    def _bot_for(self, msg: NormalizedMessage):
        account = str(getattr(msg, "account_id", "") or "")
        if account:
            uid = account.split(":")[-1]
            # 指定账号找不到时宁可报错，也不回落到「最后绑定的 bot」——
            # 那正是 A 号消息被 B 号发出去的事故来源。
            return self._bots.get(uid) or self._bots.get(account)
        return self._bot

    # ---------- 能力 ----------

    def capabilities(self) -> set[str]:
        caps = {CAP_SEND_TEXT, CAP_SEND_IMAGE, CAP_DELETE_MSG, CAP_GROUP_MEMBER_LIST, CAP_MESSAGE_HISTORY}
        if self._bot is not None:
            caps |= {CAP_SEND_FILE, CAP_GROUP_ADMIN}
        return caps

    # ---------- 收 ----------

    def parse(self, raw: dict) -> NormalizedMessage | None:
        """OneBot 事件 → 统一消息。复用 mapping.from_onebot_v11。"""
        ev: GatewayEvent | None = from_onebot_v11(raw)
        if ev is None:
            return None
        images = [ev.image_url] if ev.image_url else []
        return NormalizedMessage(
            channel=ev.channel_type,
            chat_id=ev.chat_id,
            sender_id=ev.user_id,
            text=ev.text,
            images=images,
            audio_url=getattr(ev, "record_url", "") or "",
            display_name=ev.display_name,
            message_id=ev.message_id,
            account_id=str(raw.get("self_id") or ""),
            raw=raw,
        )

    # ---------- 发 ----------

    def _resolve_api(self, msg: NormalizedMessage) -> tuple[str, dict]:
        if msg.is_group:
            return "send_group_msg", {"group_id": self._coerce_id(msg.chat_id)}
        return "send_private_msg", {"user_id": self._coerce_id(msg.chat_id)}

    @staticmethod
    def _coerce_id(value: str):
        """OneBot 要求数字 id 时给 int，其他保持字符串。"""
        s = str(value)
        return int(s) if s.isdigit() else s

    async def send(self, msg: NormalizedMessage, content: str,
                   quote: str | None = None) -> SendResult:
        bot = self._bot_for(msg)
        if bot is None:
            return SendResult(ok=False, error="协议端未连接")
        api, params = self._resolve_api(msg)
        last_id = None
        segments = reply_segments(content or "", self._max_chars)
        if quote and segments:
            # 只给第一段加引用：每段都引用会在群里刷出一排引用块
            segments[0] = f"[CQ:reply,id={quote}]" + segments[0]
        try:
            for seg in segments:
                if not seg:
                    continue
                data = await bot.call_api(api, message=to_segments(seg), **params)
                if isinstance(data, dict) and data.get("message_id") is not None:
                    last_id = str(data["message_id"])
        except Exception as e:  # 发送失败要能上报，不能吞
            return SendResult(ok=False, error=f"{type(e).__name__}: {str(e)[:160]}")
        return SendResult(ok=True, message_id=last_id)

    async def send_image(self, msg: NormalizedMessage, image_b64: str) -> SendResult:
        bot = self._bot_for(msg)
        if bot is None:
            return SendResult(ok=False, error="协议端未连接")
        api, params = self._resolve_api(msg)
        try:
            data = await self._bot.call_api(
                api, message=[{"type": "image", "data": {"file": f"base64://{image_b64}"}}], **params
            )
            mid = data.get("message_id") if isinstance(data, dict) else None
            return SendResult(ok=True, message_id=str(mid) if mid else None)
        except Exception as e:
            return SendResult(ok=False, error=f"{type(e).__name__}: {str(e)[:160]}")

    # ---------- 动作 ----------

    async def execute(self, action: str, params: dict) -> dict:
        """动作执行（异步）：直接用已绑定 bot 的 call_api。

        之前是同步方法里新建事件循环去跑绑定主循环的 bot.call_api，任何真实调用
        都会 RuntimeError: attached to a different loop，loop.close() 还会破坏
        协议端连接。异步签名与 ChannelAdapter 其余方法保持一致。
        """
        if self._bot is None:
            raise RuntimeError("协议端未连接")
        return await self._bot.call_api(action, **(params or {}))

    # ---------- 校验 ----------

    def verify(self, headers: dict) -> bool:
        """网关内部调用不做来源校验；协议端连接由 OneBot access_token 保证。"""
        return True


def image_from_bytes(data: bytes) -> str:
    """图片字节 → base64（供网关拉取 QQ 图片后转交）。"""
    return base64.b64encode(data).decode()
