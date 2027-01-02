"""群名片同步：通过 OneBot v11（aiocqhttp / onebot-v11）适配器批量设置机器人群名片。

不重启 NapCat、不修改 onebot11 配置；只调用适配器已声明的 get_login_info /
get_group_list / set_group_card。默认 auto 自动识别 OneBot v11 机器人；其他协议
不支持群名片同步时返回 skipped 结果，不反复重试也不抛错。供插件启动时自动同步一次，
也可由管理员 `/actions sync-cards [名字]` 手动重跑（例如新加群后）。
"""
from __future__ import annotations

import typing

from .protocols import load_protocol_mode, protocol_from_adapter, resolve_protocol, spec_for


def is_onebot_adapter(adapter: typing.Any) -> bool:
    """LangBot 适配器名是否属于 OneBot v11（兼容 aiocqhttp / onebot-v11 / *-eba / *-omni）。"""
    return protocol_from_adapter(adapter) == "onebot11"


def pick_qq_bot(bots: list[dict] | None, preferred: str = "") -> str:
    """从 get_bots() 的字典列表里挑出 OneBot v11 适配器的机器人 UUID。"""
    items = [b for b in (bots or []) if isinstance(b, dict)]
    if preferred:
        for b in items:
            if str(b.get("uuid", "")) == str(preferred) and is_onebot_adapter(b.get("adapter")):
                return str(preferred)
    for b in items:
        if is_onebot_adapter(b.get("adapter")) and b.get("enable", True):
            return str(b.get("uuid", ""))
    for b in items:
        if is_onebot_adapter(b.get("adapter")):
            return str(b.get("uuid", ""))
    return ""


def pick_onebot_bot(bots: list[dict] | None, preferred: str = "", protocol_mode: str = "auto") -> str:
    """按协议模式挑群名片同步用的机器人。

    - auto：只挑 LangBot 明确声明为 OneBot v11 的机器人；
    - onebot11：强制 OneBot 模式，优先匹配 OneBot 适配器，没有时退化到指定/第一个启用机器人
      （兼容 adapter 名不在 LangBot 内置列表里的自定义 OneBot 桥接）。
    - 其他显式协议：返回空串（由调用方给出 skipped 结果）。
    """
    mode = load_protocol_mode(protocol_mode, "auto")
    items = [b for b in (bots or []) if isinstance(b, dict)]
    if mode not in ("auto", "onebot11"):
        return ""
    if mode == "auto":
        return pick_qq_bot(items, preferred)
    picked = pick_qq_bot(items, preferred)
    if picked:
        return picked
    if preferred:
        for b in items:
            if str(b.get("uuid", "")) == str(preferred):
                return str(preferred)
    for b in items:
        if b.get("enable", True) and str(b.get("uuid", "") or ""):
            return str(b.get("uuid", ""))
    for b in items:
        if str(b.get("uuid", "") or ""):
            return str(b.get("uuid", ""))
    return ""


def _skipped_result(card: str, mode: str, label: str, reason: str) -> dict:
    return {
        "card": card,
        "protocol": mode,
        "protocol_label": label,
        "skipped": True,
        "reason": reason,
        "total": 0,
        "ok": 0,
        "failed": 0,
        "failures": [],
    }


def normalize_group_ids(raw: typing.Any) -> list[str]:
    """兼容 list / {"groups":[...]} / {"data":[...]} / UserGroup 对象三种返回形态，返回去重后的群号列表。"""
    if isinstance(raw, dict):
        items = raw.get("groups") or raw.get("data") or []
    elif isinstance(raw, (list, tuple)):
        items = raw
    elif callable(getattr(raw, "model_dump", None)):
        return normalize_group_ids(raw.model_dump())
    else:
        obj_items = getattr(raw, "groups", None) or getattr(raw, "data", None) or []
        items = obj_items if isinstance(obj_items, (list, tuple)) else []
    out: list[str] = []
    for item in items:
        if isinstance(item, dict):
            gid = item.get("id") or item.get("group_id") or item.get("group") or ""
        else:
            gid = getattr(item, "id", None) or getattr(item, "group_id", "") or ""
        gid = str(gid).strip()
        if gid and gid not in out:
            out.append(gid)
    return out


def extract_login_user_id(raw: typing.Any) -> str:
    """从 get_login_info 返回里取 user_id，兼容包在 data 里的 OneBot 响应。"""
    cur = raw
    for _ in range(3):
        if isinstance(cur, dict):
            if "user_id" in cur and cur.get("user_id") not in (None, ""):
                return str(cur.get("user_id"))
            cur = cur.get("data")
        else:
            break
    return ""


def response_ok(raw: typing.Any) -> tuple[bool, str]:
    """判断 OneBot/适配器返回是否成功；retcode 非 0、status=failed 或 error 非空视为失败。"""
    if raw is None:
        return True, ""
    if isinstance(raw, dict):
        if raw.get("error"):
            return False, str(raw.get("error"))[:160]
        if "retcode" in raw and raw.get("retcode") not in (0, "0", None):
            return False, f"retcode={raw.get('retcode')}"
        if str(raw.get("status", "")).lower() in ("failed", "fail", "error"):
            return False, str(raw.get("message") or raw.get("wording") or "status=failed")[:160]
    return True, ""


def _onebot_id(value: str) -> int | str:
    """把纯 ASCII 数字 ID 转成 int 交给 OneBot；超长/非 ASCII 数字保持字符串，避免 int() 溢出或误转。"""
    raw = str(value or "").strip()
    if raw and raw.isascii() and raw.isdigit() and len(raw) <= 20:
        return int(raw)
    return raw


async def sync_group_cards(call_platform_api, bots: list[dict] | None, card_name: str,
                           preferred_bot: str = "", protocol_mode: str = "auto") -> dict:
    """给所有群设置机器人群名片。

    call_platform_api 签名：async (bot_uuid, action, params) -> Any。
    返回 {"card","total","ok","failed","failures":[...]}；协议不支持时带 skipped=True。
    不打印 token 或配置。
    """
    card = str(card_name or "").strip() or "BigRobot"
    mode = load_protocol_mode(protocol_mode, "auto")
    if mode not in ("auto", "onebot11"):
        spec = spec_for(mode)
        label = spec.label if spec else mode
        return _skipped_result(
            card, mode, label,
            f"当前协议「{label}」不支持群名片同步（仅 OneBot v11 支持）",
        )
    qq_uuid = pick_onebot_bot(bots, preferred_bot, mode)
    if not qq_uuid:
        if mode == "onebot11":
            raise RuntimeError("没有找到可用于群名片同步的机器人")
        adapters = sorted({str(b.get("adapter") or "未知") for b in (bots or []) if isinstance(b, dict)})
        labels: list[str] = []
        for adapter in adapters:
            resolved = resolve_protocol("auto", adapter)
            label = resolved.label if resolved.detected else adapter
            if label not in labels:
                labels.append(label)
        seen = "、".join(labels) if labels else "无"
        return _skipped_result(
            card, "auto", "未检测到 OneBot v11",
            f"没有找到启用中的 OneBot v11 机器人（检测到：{seen}）；仅 OneBot v11 支持群名片同步",
        )

    login_raw = await call_platform_api(
        qq_uuid, "call_platform_api", {"action": "get_login_info", "params": {}}
    )
    user_id = extract_login_user_id(login_raw)
    if not user_id:
        raise RuntimeError("get_login_info 未返回 user_id")

    groups_raw = await call_platform_api(qq_uuid, "get_group_list", {})
    group_ids = normalize_group_ids(groups_raw)
    result: dict[str, typing.Any] = {
        "card": card,
        "protocol": "onebot11",
        "protocol_label": resolve_protocol("onebot11").label,
        "total": len(group_ids),
        "ok": 0,
        "failed": 0,
        "failures": [],
    }
    uid_value = _onebot_id(user_id)
    for gid in group_ids:
        gid_value = _onebot_id(gid)
        try:
            raw = await call_platform_api(
                qq_uuid,
                "call_platform_api",
                {
                    "action": "set_group_card",
                    "params": {"group_id": gid_value, "user_id": uid_value, "card": card},
                },
            )
            ok, err = response_ok(raw)
        except Exception as e:  # 单个群失败不影响其他群
            ok, err = False, str(e)[:160]
        if ok:
            result["ok"] += 1
        else:
            result["failed"] += 1
            failure: dict[str, typing.Any] = {"group_id": gid, "error": err}
            # 附带机器人在该群的身份/现名片，便于区分“群主不能改名片”“管理员限制”等原因。
            try:
                probe = await call_platform_api(
                    qq_uuid,
                    "call_platform_api",
                    {
                        "action": "get_group_member_info",
                        "params": {"group_id": gid_value, "user_id": uid_value, "no_cache": True},
                    },
                )
                info = None
                if isinstance(probe, dict):
                    # 不同适配器可能直接返回成员字段，也可能包在 data 里。
                    for cand in (probe, probe.get("data")):
                        if isinstance(cand, dict) and any(k in cand for k in ("role", "card", "nickname")):
                            info = cand
                            break
                if isinstance(info, dict):
                    for key in ("role", "card", "nickname"):
                        if info.get(key) not in (None, ""):
                            failure[key] = str(info.get(key))[:80]
            except Exception:
                pass
            result["failures"].append(failure)
    return result


def format_sync_result(res: dict) -> str:
    if not isinstance(res, dict):
        res = {}
    if res.get("skipped"):
        reason = str(res.get("reason") or "当前协议不支持群名片同步").strip()
        return f"群名片同步：{res.get('card') or 'BigRobot'}，已跳过：{reason}。"
    text = (
        f"群名片同步：{res.get('card', 'BigRobot')}，"
        f"共 {res.get('total', 0)} 个群，成功 {res.get('ok', 0)}，失败 {res.get('failed', 0)}。"
    )
    raw_failures = res.get("failures")
    failures = [f for f in raw_failures if isinstance(f, dict)] if isinstance(raw_failures, list) else []
    if failures:
        def _one(f: dict) -> str:
            detail = str(f.get("error", "失败"))
            extras = []
            if f.get("role"):
                extras.append(f"身份 {f.get('role')}")
            if f.get("card"):
                extras.append(f"现名片 {f.get('card')}")
            if extras:
                detail += "；" + "，".join(extras)
            return f"{f.get('group_id')}（{detail}）"

        preview = "；".join(_one(f) for f in failures[:5])
        text += f"\n失败明细：{preview}"
        if len(failures) > 5:
            text += f" 等 {len(failures)} 个"
    return text