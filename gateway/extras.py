"""群管增强：关键词自动回复、入群欢迎、违禁词、戳一戳回应。

设计原则：全部本地 JSON 持久化，不依赖 core，不进入模型链路；
管理指令只允许主人 QQ 使用，普通群友只能触发、不能改配置。
"""
from __future__ import annotations

import json
import os
import random
import threading
from pathlib import Path

_DATA_DIR = Path(os.environ.get("GATEWAY_DATA_DIR", "/home/bigrobot/data"))
_FILE = _DATA_DIR / "extras.json"
_LOCK = threading.Lock()

_DEFAULTS = {
    "keywords": {},          # 触发词 -> 回复
    "welcome_enabled": True,
    "welcome": "欢迎新朋友 {at}，有问题直接问。",
    "banned": [],            # 命中就闭嘴，不回复
}

_POKE_LINES = [
    "别戳，戳一下掉一层漆。",
    "戳什么戳，手不想要了？",
    "再戳我可要收钱了。",
    "有事说事，别动手动脚。",
]


def _load() -> dict:
    try:
        data = json.loads(_FILE.read_text("utf-8"))
    except Exception:
        data = {}
    merged = dict(_DEFAULTS)
    if isinstance(data, dict):
        merged.update({k: v for k, v in data.items() if k in _DEFAULTS})
    return merged


def _save(data: dict) -> None:
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(_FILE)


def _update(fn):
    with _LOCK:
        data = _load()
        result = fn(data)
        _save(data)
        return result


def keyword_reply(text: str) -> str:
    """命中关键词返回配置的回复；精确包含匹配，长词优先。"""
    q = (text or "").strip()
    if not q:
        return ""
    data = _load()
    for k in sorted((data.get("keywords") or {}), key=len, reverse=True):
        if k and k in q:
            return str((data.get("keywords") or {})[k])
    return ""


def banned_hit(text: str) -> str:
    q = (text or "").lower()
    for w in _load().get("banned") or []:
        if w and str(w).lower() in q:
            return str(w)
    return ""


def welcome_text(at: str) -> str:
    data = _load()
    if not data.get("welcome_enabled", True):
        return ""
    return str(data.get("welcome") or "").replace("{at}", at)


def poke_line() -> str:
    return random.choice(_POKE_LINES)


def cmd_keyword(args: str) -> str:
    """ /关键词 [添加 词=回复 | 删除 词 | 列表] """
    args = (args or "").strip()
    if not args or args in ("列表", "list"):
        data = _load()
        items = data.get("keywords") or {}
        if not items:
            return "还没有关键词。用法：/关键词 添加 触发词=回复内容"
        return "关键词：\n" + "\n".join(f"· {k} → {v}" for k, v in list(items.items())[:20])
    if args.startswith("添加"):
        body = args[2:].strip()
        if "=" not in body:
            return "格式不对，应该是：/关键词 添加 触发词=回复内容"
        k, v = body.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k or not v:
            return "触发词和回复都不能为空。"
        _update(lambda d: (d.setdefault("keywords", {}).__setitem__(k, v)))
        return f"记下了：{k} → {v}"
    if args.startswith("删除"):
        k = args[2:].strip()
        def _del(d):
            d.setdefault("keywords", {}).pop(k, None)
        _update(_del)
        return f"删了：{k}"
    return "用法：/关键词 添加 触发词=回复内容；/关键词 删除 触发词；/关键词 列表"


def cmd_welcome(args: str) -> str:
    args = (args or "").strip()
    if args.startswith("关闭"):
        _update(lambda d: d.__setitem__("welcome_enabled", False))
        return "入群欢迎已关闭。"
    if args.startswith("开启"):
        _update(lambda d: d.__setitem__("welcome_enabled", True))
        return "入群欢迎已开启。"
    if args.startswith("设置"):
        body = args[2:].strip()
        if not body:
            return "用法：/欢迎 设置 欢迎语（用 {at} 表示新人）"
        _update(lambda d: d.__setitem__("welcome", body))
        return "欢迎语已更新。"
    data = _load()
    state = "开" if data.get("welcome_enabled", True) else "关"
    return f"入群欢迎：{state}\n当前：{data.get('welcome')}"


def cmd_banned(args: str) -> str:
    args = (args or "").strip()
    if args.startswith("添加"):
        w = args[2:].strip()
        if not w:
            return "用法：/违禁词 添加 词"
        def _add(d):
            lst = d.setdefault("banned", [])
            if w not in lst:
                lst.append(w)
        _update(_add)
        return f"已加入违禁词：{w}"
    if args.startswith("删除"):
        w = args[2:].strip()
        def _del(d):
            d["banned"] = [x for x in d.get("banned") or [] if x != w]
        _update(_del)
        return f"已移除：{w}"
    data = _load()
    return "违禁词：" + ("、".join(data.get("banned") or []) or "（空）")
