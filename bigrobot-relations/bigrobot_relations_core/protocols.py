"""LangBot 多协议适配目录：协议识别、切换模式与能力矩阵。

纯逻辑、不依赖 LangBot 宿主。actions / emotes / relations 三个插件各带一份相同实现，
保证插件可以独立打包安装。默认 auto 模式按当前机器人的 LangBot adapter 自动识别协议；
也可以在插件配置里选 protocol，或用管理员命令在运行时临时切换。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

DEFAULT_MODE = "auto"
CUSTOM_KEY = "custom"


@dataclass(frozen=True)
class ProtocolSpec:
    key: str
    label: str
    adapters: tuple[str, ...]
    native_face: bool = False
    group_card_sync: bool = False
    raw_onebot: bool = False
    history_transport: str = "local"  # onebot_http | local
    image_component: bool = True


PROTOCOL_SPECS: tuple[ProtocolSpec, ...] = (
    ProtocolSpec(
        "onebot11", "OneBot v11 / QQ",
        ("onebot-v11", "onebot-v11-eba", "onebot-v11-omni",
         "aiocqhttp", "aiocqhttp-eba", "aiocqhttp-omni"),
        native_face=True, group_card_sync=True, raw_onebot=True,
        history_transport="onebot_http",
    ),
    ProtocolSpec(
        "qqofficial", "QQ 官方机器人",
        ("qqofficial", "qqofficial-eba", "qqofficial-omni"),
    ),
    ProtocolSpec(
        "telegram", "Telegram",
        ("telegram", "telegram-eba", "telegram-omni"),
    ),
    ProtocolSpec(
        "discord", "Discord",
        ("discord", "discord-eba", "discord-omni"),
    ),
    ProtocolSpec(
        "lark", "飞书 / Lark",
        ("lark", "lark-eba", "lark-omni"),
    ),
    ProtocolSpec(
        "dingtalk", "钉钉",
        ("dingtalk", "dingtalk-eba", "dingtalk-omni"),
    ),
    ProtocolSpec(
        "slack", "Slack",
        ("slack", "slack-eba", "slack-omni"),
    ),
    ProtocolSpec(
        "kook", "KOOK",
        ("kook", "kook-eba", "kook-omni"),
    ),
    ProtocolSpec(
        "wecom", "企业微信",
        ("wecom", "wecom-eba", "wecom-omni"),
    ),
    ProtocolSpec(
        "wecombot", "企业微信机器人",
        ("wecombot", "wecombot-eba", "wecombot-omni"),
    ),
    ProtocolSpec(
        "wecomcs", "企业微信客服",
        ("wecomcs", "wecomcs-eba", "wecomcs-omni"),
    ),
    ProtocolSpec(
        "officialaccount", "微信公众号",
        ("officialaccount", "officialaccount-eba", "officialaccount-omni"),
    ),
    ProtocolSpec(
        "line", "LINE",
        ("line", "line-eba", "line-omni"),
    ),
    ProtocolSpec(
        "whatsapp", "WhatsApp",
        ("whatsapp", "whatsapp-eba", "whatsapp-omni"),
    ),
    ProtocolSpec(
        "zalo", "Zalo",
        ("zalo", "zalo-eba", "zalo-omni"),
    ),
    ProtocolSpec(
        "http_bot", "HTTP 通用接入",
        ("http_bot", "http-bot-omni", "http-bot"),
    ),
    ProtocolSpec(
        "websocket", "WebSocket 聊天",
        ("websocket", "websocket-omni", "ws"),
    ),
    ProtocolSpec(
        "web_page_bot", "网页嵌入机器人",
        ("web_page_bot", "web-page-bot-omni", "webpage"),
    ),
)

PROTOCOL_BY_KEY: dict[str, ProtocolSpec] = {s.key: s for s in PROTOCOL_SPECS}

# 用户/配置里常见的别名（含中文），统一映射到 canonical key
_USER_ALIASES: dict[str, str] = {
    "自动": DEFAULT_MODE,
    "onebot": "onebot11",
    "onebot11": "onebot11",
    "onebot-v11": "onebot11",
    "napcat": "onebot11",
    "llonebot": "onebot11",
    "lagrange": "onebot11",
    "qq": "onebot11",
    "qq官方": "qqofficial",
    "qq-official": "qqofficial",
    "qqbot": "qqofficial",
    "qq-bot": "qqofficial",
    "tg": "telegram",
    "feishu": "lark",
    "飞书": "lark",
    "钉钉": "dingtalk",
    "ding": "dingtalk",
    "企微": "wecom",
    "企业微信": "wecom",
    "wechat": "officialaccount",
    "微信公众号": "officialaccount",
    "wechat-oa": "officialaccount",
    "wxoa": "officialaccount",
    "http": "http_bot",
    "http-bot": "http_bot",
    "ws": "websocket",
    "web": "web_page_bot",
    "webpage": "web_page_bot",
    "网页": "web_page_bot",
}

_ADAPTER_TO_KEY: dict[str, str] = {}
for _spec in PROTOCOL_SPECS:
    _ADAPTER_TO_KEY[_spec.key] = _spec.key
    for _adapter in _spec.adapters:
        _ADAPTER_TO_KEY[_adapter.lower()] = _spec.key
_ADAPTER_TO_KEY.update({
    "aiocqhttp-eba": "onebot11",
    "aiocqhttp-omni": "onebot11",
    "http-bot-omni": "http_bot",
    "web-page-bot": "web_page_bot",
})


@dataclass(frozen=True)
class ResolvedProtocol:
    mode: str
    override: bool
    key: str
    label: str
    adapter: str
    detected: bool
    native_face: bool
    group_card_sync: bool
    raw_onebot: bool
    history_transport: str
    image_component: bool

    @property
    def is_auto_unknown(self) -> bool:
        return self.mode == DEFAULT_MODE and not self.detected


def protocol_from_user(value) -> str | None:
    """用户输入 → canonical key / auto；不认识返回 None。"""
    raw = str(value or "").strip().lower()
    if raw in ("", DEFAULT_MODE):
        return DEFAULT_MODE
    if raw in PROTOCOL_BY_KEY:
        return raw
    if raw in _USER_ALIASES:
        return _USER_ALIASES[raw]
    if raw in _ADAPTER_TO_KEY:
        return _ADAPTER_TO_KEY[raw]
    return None


def load_protocol_mode(value, default: str = DEFAULT_MODE) -> str:
    parsed = protocol_from_user(value)
    return parsed if parsed is not None else default


def protocol_from_adapter(adapter) -> str:
    """LangBot 机器人 dict 的 adapter 字段 → canonical key；未知返回 custom。"""
    raw = str(adapter or "").strip().lower()
    if not raw:
        return CUSTOM_KEY
    if raw in _ADAPTER_TO_KEY:
        return _ADAPTER_TO_KEY[raw]
    base = raw
    for suffix in ("-eba", "-omni"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return _ADAPTER_TO_KEY.get(base, CUSTOM_KEY)


def spec_for(key: str) -> ProtocolSpec | None:
    return PROTOCOL_BY_KEY.get(str(key or "").strip().lower())


def resolve_protocol(mode="auto", adapter="") -> ResolvedProtocol:
    """把配置模式与当前机器人 adapter 合成实际协议能力。"""
    resolved_mode = load_protocol_mode(mode, DEFAULT_MODE)
    adapter_raw = str(adapter or "").strip()
    if resolved_mode != DEFAULT_MODE:
        spec = PROTOCOL_BY_KEY[resolved_mode]
        return ResolvedProtocol(
            mode=resolved_mode, override=True, key=spec.key, label=spec.label,
            adapter=adapter_raw, detected=True, native_face=spec.native_face,
            group_card_sync=spec.group_card_sync, raw_onebot=spec.raw_onebot,
            history_transport=spec.history_transport,
            image_component=spec.image_component,
        )
    key = protocol_from_adapter(adapter_raw) if adapter_raw else CUSTOM_KEY
    spec = PROTOCOL_BY_KEY.get(key)
    if spec is not None:
        return ResolvedProtocol(
            mode=DEFAULT_MODE, override=False, key=spec.key, label=spec.label,
            adapter=adapter_raw, detected=True, native_face=spec.native_face,
            group_card_sync=spec.group_card_sync, raw_onebot=spec.raw_onebot,
            history_transport=spec.history_transport,
            image_component=spec.image_component,
        )
    label = "未识别协议" if adapter_raw else "未识别协议（未拿到机器人）"
    return ResolvedProtocol(
        mode=DEFAULT_MODE, override=False, key=CUSTOM_KEY, label=label,
        adapter=adapter_raw, detected=False, native_face=False,
        group_card_sync=False, raw_onebot=False, history_transport="local",
        image_component=True,
    )


def face_mode_for(mode="auto", adapter="") -> str:
    """emotes 表情渲染模式：face（原生 Face 组件）或 emoji（跨协议文字回退）。

    auto 且完全拿不到机器人信息时保留旧行为（face），避免测试/旧宿主退化。
    """
    resolved = resolve_protocol(mode, adapter)
    if resolved.is_auto_unknown:
        return "face"
    return "face" if resolved.native_face else "emoji"


def history_transport_for(mode="auto", adapter="") -> str:
    """relations 历史拉取通道：onebot_http 或 local（本插件已记录的最近群聊）。"""
    resolved = resolve_protocol(mode, adapter)
    if resolved.is_auto_unknown:
        return "onebot_http"
    return resolved.history_transport


def protocol_mode_label(value) -> str:
    mode = load_protocol_mode(value, DEFAULT_MODE)
    if mode == DEFAULT_MODE:
        return "auto（自动跟随当前机器人协议）"
    spec = PROTOCOL_BY_KEY[mode]
    return f"{mode}（{spec.label}）"


def protocol_catalog_text(
    mode="auto",
    override: str = "",
    current: ResolvedProtocol | None = None,
    detected: Iterable[tuple[str, str]] | None = None,
) -> str:
    """给管理员命令/状态页看的协议清单与当前生效情况。"""
    lines: list[str] = []
    configured = load_protocol_mode(mode, DEFAULT_MODE)
    if override:
        lines.append(
            f"当前协议模式：{protocol_mode_label(override)}（运行时覆盖；插件配置为 {configured}）"
        )
    else:
        lines.append(f"当前协议模式：{protocol_mode_label(configured)}")
    if current is not None:
        adapter_note = f"，adapter={current.adapter}" if current.adapter else ""
        lines.append(f"生效协议：{current.label}{adapter_note}")
    found = [(str(u), str(a)) for u, a in (detected or []) if str(a or "").strip()]
    if found:
        lines.append("检测到机器人：" + "；".join(
            f"{u or '默认'}→{resolve_protocol(DEFAULT_MODE, a).label}({a})" for u, a in found
        ))
    lines.append("可选协议：auto（自动跟随当前机器人，推荐）")
    for spec in PROTOCOL_SPECS:
        caps: list[str] = []
        if spec.native_face:
            caps.append("原生表情")
        if spec.group_card_sync:
            caps.append("群名片")
        if spec.raw_onebot:
            caps.append("OneBot 透传")
        if spec.history_transport == "onebot_http":
            caps.append("平台历史")
        lines.append(f"· {spec.key} — {spec.label}（{' / '.join(caps) or '通用消息与图片'}）")
    return "\n".join(lines)
