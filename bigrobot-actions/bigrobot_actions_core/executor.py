"""执行器：把清洗过的动作参数送到 LangBot 平台 API。

纯逻辑与 LangBot 运行时解耦：构造时注入 `call_platform_api` / `send_message` 两个协程，
测试里传假的即可。
"""
from __future__ import annotations

from datetime import datetime
from typing import Awaitable, Callable, Optional

from .protocols import ResolvedProtocol
from .redact import to_jsonable
from .registry import KIND_LOCAL, KIND_RAW, KIND_SEND, ActionSpec


class ActionExecutionError(RuntimeError):
    pass


CallPlatformApi = Callable[[str, str, dict], Awaitable[object]]
SendMessage = Callable[[str, str, str, object], Awaitable[object]]
ProtocolResolver = Callable[[str], Awaitable[ResolvedProtocol]]


class PlatformExecutor:
    def __init__(
        self,
        call_platform_api: CallPlatformApi,
        send_message: Optional[SendMessage] = None,
        protocol_resolver: Optional[ProtocolResolver] = None,
    ):
        self._call = call_platform_api
        self._send = send_message
        self._resolve_protocol = protocol_resolver

    async def __call__(self, spec: ActionSpec, params: dict, bot_uuid: str):
        if spec.kind == KIND_LOCAL:
            if spec.name == "now":
                now = datetime.now().astimezone()
                return {
                    "iso": now.isoformat(timespec="seconds"),
                    "local": now.strftime("%Y-%m-%d %H:%M:%S %A"),
                    "weekday": now.isoweekday(),
                }
            raise ActionExecutionError(f"未知的本地动作：{spec.name}")

        if not bot_uuid:
            raise ActionExecutionError("缺少 bot_uuid，无法定位要调用的机器人")

        if spec.kind == KIND_SEND:
            if self._send is None:
                raise ActionExecutionError("宿主未提供 send_message")
            from langbot_plugin.api.entities.builtin.platform.message import MessageChain, Plain

            target_type = str(params.get("target_type") or "")
            if target_type not in ("group", "person"):
                raise ActionExecutionError("target_type 只能是 group 或 person")
            target_id = str(params.get("target_id") or "")
            if not target_id:
                raise ActionExecutionError("target_id 不能为空")
            chain = MessageChain([Plain(text=str(params.get("message") or ""))])
            result = await self._send(bot_uuid, target_type, target_id, chain)
            return to_jsonable(result)

        if spec.kind == KIND_RAW:
            # OneBot v11（aiocqhttp）适配器的 call_platform_api 才认这些专有动作；
            # 其他协议直接给出可读错误，而不是把 OneBot 动作名丢给适配器报不支持。
            if self._resolve_protocol is not None:
                try:
                    resolved = await self._resolve_protocol(bot_uuid)
                except Exception:
                    resolved = None
                if resolved is not None and resolved.detected and not resolved.raw_onebot:
                    raise ActionExecutionError(
                        f"当前协议「{resolved.label}」不支持 OneBot 专有动作 {spec.name}（仅 OneBot v11 支持）；"
                        "自定义 OneBot 适配器可在插件配置把 protocol 设为 onebot11，或由管理员执行 /actions protocol onebot11"
                    )
            result = await self._call(
                bot_uuid, "call_platform_api", {"action": spec.api, "params": dict(params)}
            )
            return to_jsonable(result)

        result = await self._call(bot_uuid, spec.api, dict(params))
        return to_jsonable(result)