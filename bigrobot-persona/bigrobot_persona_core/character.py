"""角色卡：把「设定」从一段提示词拆成可长期维护的资料（移植自 BigRobot core/character.py）。

- 设定资料（canon）存在 ``data/characters/<id>.json``，是唯一事实源；
- ``render()`` 按固定顺序拼成系统提示词，保证每次给模型的「世界观」一致；
- ``unknown_policy`` 明确划出「资料没有」的边界，比笼统的「别编」有效。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

CHARACTER_DIR = Path(__file__).resolve().parent / "data" / "characters"
_SLOT_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")

# 渲染顺序固定：先"你是谁"，再"你的世界"，最后"你怎么说话"。
_RENDER_ORDER = (
    ("identity", "【身份】"),
    ("background", "【来历】"),
    ("world", "【所处的世界】"),
    ("appearance", "【外形】"),
    ("personality", "【性格】"),
    ("habits", "【习惯与癖好】"),
    ("relationships", "【关系】"),
    ("speech", "【说话方式】"),
    ("quirks", "【小动作与口癖】"),
    ("boundaries", "【分寸与红线】"),
)


@dataclass(frozen=True)
class CharacterCard:
    """一个角色的完整设定资料。"""

    id: str
    name: str
    tagline: str = ""
    fields: dict = field(default_factory=dict)
    narrative: dict = field(default_factory=dict)
    lore: tuple[dict, ...] = ()
    knowledge: tuple[dict, ...] = ()
    playbook: tuple[dict, ...] = ()
    avatar: str = ""
    unknown_policy: str = ""
    taboos: tuple[str, ...] = ()
    voice_samples: tuple[str, ...] = ()
    catchphrases: tuple[str, ...] = ()
    catchphrase_period: int = 0
    slots: dict = field(default_factory=dict)
    temperature: float = 0.8
    version: int = 1

    def fact(self, key: str, default: str = "") -> str:
        v = self.fields.get(key, default)
        return str(v) if v is not None else default

    @cached_property
    def _rendered_text(self) -> str:
        """渲染成系统提示词片段（缓存，保留 {{slot}} 占位符）：同一条回复里
        audit/rewrite/filter_retry 会多次取人设文本，缓存后避免重复拼 4 万字，
        也保证同一张卡每次渲染逐字节一致。
        """
        parts: list[str] = []

        head = f"你是「{self.name}」。"
        if self.tagline:
            head += self.tagline
        parts.append(head)

        if self.fields:
            lines = [f"- {k}：{v}" for k, v in self.fields.items() if str(v).strip()]
            if lines:
                parts.append("【设定事实】\n以下是你确定知道的事，被问到就照此回答，不要改口：\n"
                             + "\n".join(lines))

        for key, title in _RENDER_ORDER:
            body = str(self.narrative.get(key) or "").strip()
            if body:
                parts.append(f"{title}\n{body}")

        if self.lore:
            rows = []
            for item in self.lore:
                when = str(item.get("when") or "").strip()
                what = str(item.get("what") or "").strip()
                if when and what:
                    rows.append(f"- {when}：{what}")
            if rows:
                parts.append("【经历年表】\n下面是你真实经历过的事，按时间排。被问到过去就照这里说，"
                             "不要新增没写过的事件：\n" + "\n".join(rows))

        if self.knowledge:
            rows = []
            for item in self.knowledge:
                topic = str(item.get("topic") or "").strip()
                fact = str(item.get("fact") or "").strip()
                if topic and fact:
                    rows.append(f"- {topic}：{fact}")
            if rows:
                parts.append("【专业底稿】\n这些是你真正懂的东西。回答对应领域的问题时优先用这里的口径；"
                             "底稿没写到的细节，说需要核实，不要凭印象补：\n" + "\n".join(rows))

        if self.playbook:
            rows = []
            for item in self.playbook:
                when = str(item.get("when") or "").strip()
                reply = str(item.get("reply") or "").strip()
                if when and reply:
                    rows.append(f"- {when} → {reply}")
            if rows:
                parts.append("【场景反应手册】\n碰到下面这些场景，只按反应方向临场接话。例句只是举例，不是固定台词；先看对方具体说了什么、语境和关系，再像活人一样现组织一句，别套模板、别复用同一句：\n"
                             + "\n".join(rows))

        if self.voice_samples:
            samples = "\n".join(f"· {s}" for s in self.voice_samples)
            parts.append("【参考语气】\n下面只是参考语气和节奏，不是台词本；别照抄，也别反复用里面同一句：\n" + samples)

        if self.taboos:
            parts.append("【不许做的事】\n" + "\n".join(f"- {t}" for t in self.taboos))

        if self.unknown_policy:
            parts.append("【资料没有的事】\n" + self.unknown_policy)

        return "\n\n".join(parts)

    @staticmethod
    def _fill_slots(text: str, slots: dict) -> str:
        """把 {{name}} 替换成槽位值；未定义的占位符原样保留，方便私有卡排查。"""
        if not slots:
            return text
        return _SLOT_RE.sub(lambda m: str(slots.get(m.group(1), m.group(0))), text)

    @cached_property
    def _rendered_default(self) -> str:
        return self._fill_slots(self._rendered_text, self.slots)

    def render(self, slot_overrides: dict | None = None) -> str:
        """返回渲染稿；默认渲染带实例级缓存，传入 slot_overrides 时按卡级槽位覆盖。

        slot_overrides 形如 {"preferred_symbol": "品牌甲"}，只覆盖当前卡；未传时使用
        角色卡 JSON 里的 slots 默认值。模板仓库自带中性默认值，真实品牌/对象由
        部署侧通过插件配置或私有 overlay 注入，不写回公开角色卡。
        """
        if not slot_overrides:
            return self._rendered_default
        merged = {**self.slots, **{str(k): str(v) for k, v in slot_overrides.items()}}
        return self._fill_slots(self._rendered_text, merged)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "tagline": self.tagline,
            "fields": dict(self.fields),
            "narrative": dict(self.narrative),
            "lore": [dict(x) for x in self.lore],
            "knowledge": [dict(x) for x in self.knowledge],
            "playbook": [dict(x) for x in self.playbook],
            "avatar": self.avatar,
            "unknown_policy": self.unknown_policy,
            "taboos": list(self.taboos),
            "voice_samples": list(self.voice_samples),
            "catchphrases": list(self.catchphrases),
            "catchphrase_period": self.catchphrase_period,
            "slots": dict(self.slots),
            "temperature": self.temperature,
            "version": self.version,
        }


def load_card(path: Path) -> CharacterCard:
    """从 JSON 读一张角色卡。字段缺失时用默认值，不因单个角色写坏而崩。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    return CharacterCard(
        id=str(data.get("id") or path.stem),
        name=str(data.get("name") or path.stem),
        tagline=str(data.get("tagline") or ""),
        fields=dict(data.get("fields") or {}),
        narrative=dict(data.get("narrative") or {}),
        lore=tuple(data.get("lore") or ()),
        knowledge=tuple(data.get("knowledge") or ()),
        playbook=tuple(data.get("playbook") or ()),
        avatar=str(data.get("avatar") or ""),
        unknown_policy=str(data.get("unknown_policy") or ""),
        taboos=tuple(data.get("taboos") or ()),
        voice_samples=tuple(data.get("voice_samples") or ()),
        catchphrases=tuple(data.get("catchphrases") or ()),
        catchphrase_period=int(data.get("catchphrase_period") or 0),
        slots={str(k): str(v) for k, v in (data.get("slots") or {}).items()}
        if isinstance(data.get("slots"), dict) else {},
        temperature=float(data.get("temperature") or 0.8),
        version=int(data.get("version") or 1),
    )


def load_all(directory: Path | None = None) -> dict[str, CharacterCard]:
    """读全部角色卡。坏文件跳过，不影响其它角色可用。

    只认真正像角色卡的文件：必须能解析成 JSON 对象，且带有 id 或 name 字段。
    """
    root = directory or CHARACTER_DIR
    out: dict[str, CharacterCard] = {}
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if not isinstance(raw, dict) or not ("id" in raw or "name" in raw):
            continue
        try:
            card = load_card(path)
        except (OSError, ValueError, TypeError):
            continue
        out[card.id] = card
    return out


def render_for(preset_id: str, directory: Path | None = None) -> str:
    """取某角色的渲染结果；没有资料卡时返回空串，调用方回退。"""
    card = load_all(directory).get(preset_id)
    return card.render() if card else ""


def card_for_persona(persona_text: str, directory: Path | None = None) -> CharacterCard | None:
    """反查：这段提示词是哪张角色卡渲染出来的？按渲染结果逐字比对，查不到返回 None。"""
    if not persona_text:
        return None
    for card in load_all(directory).values():
        if card.render() == persona_text:
            return card
    return None