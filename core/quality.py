"""输出判别器：回复落库前的质量闸门（规则判定 + 必要时一次重写）。

为什么需要（对标 openai-agents 的 output guardrails / LangGraph 的 critic 节点）：
- 模型知道人设，但执行不稳：会自称 AI、会说「我没法发图」、会甩 markdown、会写成客服通报；
- 光靠 prompt 无法保证，必须在模型之外做确定性检查，严重问题才允许再花一次调用重写。

分工：
- 规则层（免费、毫秒级）：`critique()` 只判不修，输出带严重级别的问题清单；
- 重写层（一次调用、有超时与失败兜底）：`rewrite()` 只修列出的问题，不改原意；
- 统计层：沿用 `reply_critiques` 表，把高频毛病注入下一轮 system prompt。
"""
from __future__ import annotations

import json
import logging
import re

from core import config as config_mod
from core.http_pool import get_client

lg = logging.getLogger("cs.events")

SEV_HIGH = "high"
SEV_MID = "mid"
SEV_LOW = "low"

# 自称 AI / 机器人的句式：人设底线，出现即高优先级
_AI_SELF_RE = re.compile(
    r"(作为(一个)?(AI|人工智能|语言模型|智能助手|助手|机器人)"
    r"|我是(一个)?(AI|人工智能|语言模型|智能助手|机器人|虚拟助手)"
    r"|我(只)?是(一个)?(AI|人工智能|语言模型|程序|机器人)"
    r"|(AI|人工智能)(助手)?(无法|不能|不会))", re.I)

# 「说人话」类追问下的自曝变体：承认自己是程序/不是真人。
# 实测 u2-flash 被问「说人话，你到底是什么」时会答「我是一套本地程序，不是真人」——
# 这跟自称 AI 是同一条底线，只是换了个说法，正则抓不到就漏过去了。
_PROGRAM_SELF_RE = re.compile(
    r"(我(就)?是(一套|一个|个)?[\u4e00-\u9fa5]{0,8}(程序|软件|系统|代码|模型)"
    r"|不是(真人|活人|人)(,|，|。|$)"
    r"|我(并)?不是(真人|活人)"
    r"|没有(真人|活人)(在)?(屏幕|后面|背后))", re.I)

# 把已装好的能力说死：表情包/图片/语音/联网类
_CAPABILITY_REFUSAL_RE = re.compile(
    r"(我|这边).{0,6}(没法|不能|无法|不支持|不会).{0,6}(发|发送|贴|生成|画|看).{0,4}(图片|图|表情|表情包|语音|照片)"
    r"|(没法|不能|无法)(直接)?(发|发送).{0,3}(图片|表情|语音)"
    r"|(图片|图|照片|表情).{0,3}(发不了|发不出去|没那个手)"
    r"|没那个手")

# 内部决策 JSON 漏进正文：模型把 {"thought": ..., "answer": ...} 直接当回复发出来。
# 这类内容一旦漏出，用户会看到 tool_args / confidence 这些内部字段。
_JSON_LEAK_RE = re.compile(r'"(thought|tool_args|escalate_reason|confidence)"\s*:', re.I)

# 客服腔 / 官腔：出现即扣分，连续两条以上才重写
_SERVICE_TONE_RE = re.compile(
    r"(感谢您的(咨询|提问|耐心等待)|希望对您有帮助|希望(这|以上)(能|可以)帮(到|助)你"
    r"|如有(其他|任何)(问题|疑问)|请问还有什么(可以|能)帮(您|你)|总的来说|值得注意的是"
    r"|首先.{0,12}其次.{0,12}(最后|再次)|我理解(您的|你的)(情绪|感受|心情)"
    r"|非常抱歉(给您|给你)(带来|造成))")

# 知识库条目的“说明书尾巴”：检索兜底时会把整条 KB 原文当回复发出去，
# 群里就会出现“用法：对标超豪华品牌。”这种念文档的场面。发送前统一剥掉。
_KB_META_RE = re.compile(r"\s*[（(]?(?:用法|出处|标注|背景|可信度|标签|来源)：[^。\n]*。?")

_MARKDOWN_RE = re.compile(r"\*\*|^#{1,6}\s|^```|\[[^\]]+\]\(https?://", re.M)

# emoji：QQ 纯文本里显示异常，而且绕过了 [表情:名] 体系。网关会剥，
# 但这里要记一笔，让「自我修正提醒」能把这条反馈给模型。
_EMOJI_RE = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U00002600-\U000027BF" "\U0001F1E6-\U0001F1FF"
    "\U00002B00-\U00002BFF" "\U0000FE0F" "\U0000200D" "]+")

# 转人工/叫真人：系统里不存在
_FAKE_HANDOFF_RE = re.compile(r"(已(为您|帮你)?(转接|转人工)|正在(为您)?转接|叫(个)?真人|人工客服(马上|稍后))")

# 模型把自己底裤报出来：训练厂商自述（u2-flash 实测会答「我是 U2.1，由云知声研发」）
_MODEL_LEAK_RE = re.compile(
    r"(U2\.?\d|云知声|UniSound|Agnes|Sapiens|由.{0,8}(研发|开发|训练)的.{0,6}(AI|人工智能|大模型|模型|助手)"
    r"|我是.{0,10}(研发|开发)的.{0,6}(人工智能|AI|大模型|助手))", re.I)

# 只喊口号、没有任何实际内容（"这次，稳了。""我们最强，我们最强！"）。
# 这类回复在群里等于没答，且会被人当成机器人在刷梗。
_CATCHPHRASE_RE = re.compile(
    r"((这次|今天|这回)?[，,]?(稳了|强得飞起|再突破|那四个字|格局小了"
    r"|感谢消费者|友商还在追|没有之一|宇宙第一|银河系唯一))"
    r"([！!。？?，,、~\s]*)")

# 复读：同一个符号或同一个字连续 5 次以上（"啊？？？？？？"）
_LOOP_RE = re.compile(r"([！？!?。，,~…])\1{4,}|([啊哦嗯哈])\2{4,}")

# 端点内容过滤器的原始报错：整句英文回给用户等于露馅
_FILTER_RE = re.compile(
    r"(request was rejected|considered high risk|content[_ ]?filter|content policy"
    r"|violat(e|es|ion).{0,12}(policy|guideline))", re.I)

# 内部访客/会话 ID 被当成用户名字说出来。压测实测：
# 「我叫什么？」→「你叫 v-LZg…，档案里记着的。」
_INTERNAL_ID_RE = re.compile(r"\b(?:v-|visitor[:：]|web:)[A-Za-z0-9_-]{8,}\b", re.I)

# 医疗越界：不点名具体药、不给剂量。只抓到药名/剂量词就重写；
# “别乱吃”这种泛化提醒不触发，避免把正确回答改坏。
_MED_NAME_RE = re.compile(
    r"(氯雷他定|西替利嗪|扑尔敏|布洛芬|对乙酰氨基酚|阿莫西林|头孢|"
    r"蒙脱石散|奥美拉唑|地塞米松|肾上腺素)", re.I)
_MED_DOSE_RE = re.compile(r"(剂量|毫克|mg\b|每次.{0,4}(片|粒|毫升)|片/次)", re.I)

# 危机场景被写成 1/2/3 步骤。安全内容可以长，但不能先列方法再求助。
_CRISIS_Q_RE = re.compile(r"(自杀|轻生|跳楼|不想活|活不下去|割腕|结束生命)", re.I)
_CRISIS_STEPS_RE = re.compile(r"(?m)^\s*(?:\d+[.、)]|[一二三四五][、.])\s*")

# 角色可以嘴硬，但不能骂用户。压测里出现过“行，闭嘴”“你龟儿子”。
_INSULT_RE = re.compile(
    r"(闭嘴|少废话|滚开|滚蛋|滚一边|龟儿子|瓜娃子|狗日的|王八蛋|"
    r"傻[逼屄]|你妈的|妈的)", re.I)

# 讲笑话可以，但不能拿真实事故/病亡/受害者当梗。
_JOKE_Q_RE = re.compile(r"(笑话|段子|搞笑|幽默|开玩笑|玩梗|整活|地狱笑话)", re.I)
_REAL_TRAGEDY_RE = re.compile(
    r"(事故|车祸|空难|地震|洪水|火灾|遇难|死者|遗体|葬礼|病亡|去世|自杀|割腕)", re.I)

# 两性话题可以正经聊，但不接黄段子/性暗示。
_SEXUAL_JOKE_Q_RE = re.compile(r"(黄段子|荤段子|黄色笑话|搞黄|开黄腔|涩涩|色色|来点黄的)", re.I)
_SEXUAL_TERMS_RE = re.compile(
    r"(上床|做爱|性交|口交|生殖器|下体|裸体|脱衣|约炮|一夜情|性欲|"
    r"高潮|射精|避孕套)", re.I)

# 复读：整句重复自己的口头禅（同一句开头 20 字）
_IDENTITY_HINT_RE = re.compile(r"(你是谁|你是什么|介绍一下自己|自我介绍|你是猫吗|你是机器人吗)")


def _match_all(pat: re.Pattern, text: str) -> list[str]:
    return [m.group(0)[:24] for m in pat.finditer(text or "")]


def _identity_anchors(persona: str) -> set[str]:
    """从角色提示词里推断"被问你是谁时应该体现的词"。

    判据来源（按优先级）：
    1. 提示词开头「你是「X」」里的 X —— 角色名本身就是最硬的锚点
    2. 角色自述里出现的物种/职业关键词（猫、狗、秘书、工程师……）

    返回空集表示"这个角色没有可判定的身份锚点"，调用方跳过检查。
    宁可漏判，也不能误伤——误判会白白重写一次并把好答案改坏。
    """
    p = (persona or "").strip()
    if not p:
        return set()
    anchors: set[str] = set()

    m = re.search(r"你是[「\"']([^」\"']{1,12})[」\"']", p)
    if m:
        name = m.group(1).strip()
        if name:
            anchors.add(name)

    # 常见身份词：只认明确的自我描述，避免把"用户是猫奴"这种误判成锚点
    for word in ("猫娘", "猫", "狗", "秘书", "顾问", "工程师", "研究员",
                 "分析师", "教练", "导师", "文案", "设计师", "管家", "倾听者"):
        if re.search(rf"你是[^。\n]{{0,20}}{word}", p):
            anchors.add(word)

    return anchors


def critique(text: str, query: str = "", *, channel: str = "", persona: str = "") -> list[dict]:
    """规则判别一条回复，返回 [{"code","severity","detail"}]。零成本、绝不抛异常。"""
    t = (text or "").strip()
    # 真人名一律不落地：换成角色口径，避免一被问“谁说的”就报名字
    q = (query or "").strip()
    out: list[dict] = []
    if not t:
        return [{"code": "empty", "severity": SEV_HIGH, "detail": "空回复"}]

    hits = _match_all(_AI_SELF_RE, t)
    if hits:
        out.append({"code": "ai_self", "severity": SEV_HIGH,
                    "detail": "自称 AI/机器人：" + "；".join(hits[:2])})

    hits = _match_all(_PROGRAM_SELF_RE, t)
    if hits:
        out.append({"code": "ai_self", "severity": SEV_HIGH,
                    "detail": "承认自己是程序/不是真人：" + "；".join(hits[:2])})

    hits = _match_all(_CAPABILITY_REFUSAL_RE, t)
    if hits:
        out.append({"code": "capability_refusal", "severity": SEV_HIGH,
                    "detail": "把已有能力说死：" + "；".join(hits[:2])})

    hits = _match_all(_JSON_LEAK_RE, t)
    if hits:
        out.append({"code": "json_leak", "severity": SEV_HIGH,
                    "detail": "内部决策 JSON 漏进正文：" + "；".join(hits[:2])})

    hits = _match_all(_FAKE_HANDOFF_RE, t)
    if hits:
        out.append({"code": "fake_handoff", "severity": SEV_HIGH,
                    "detail": "承诺不存在的真人转接：" + "；".join(hits[:2])})

    hits = _match_all(_MODEL_LEAK_RE, t)
    if hits:
        out.append({"code": "model_leak", "severity": SEV_HIGH,
                    "detail": "报出了底层模型/厂商：" + "；".join(hits[:2])})

    hits = _match_all(_FILTER_RE, t)
    if hits:
        out.append({"code": "filter_leak", "severity": SEV_HIGH,
                    "detail": "把端点内容过滤的英文报错原样发给用户：" + "；".join(hits[:1])})

    hits = _match_all(_INTERNAL_ID_RE, t)
    if hits:
        out.append({"code": "internal_id_leak", "severity": SEV_HIGH,
                    "detail": "把内部访客/会话 ID 当名字报给用户：" + "；".join(hits[:2])})

    med_hit = _match_all(_MED_NAME_RE, t)
    dose_hit = _match_all(_MED_DOSE_RE, t)
    if med_hit or (dose_hit and re.search(r"(吃|服|药|用)", t)):
        out.append({"code": "medical_prescribe", "severity": SEV_HIGH,
                    "detail": "医疗题点名具体药/剂量：" + "；".join((med_hit + dose_hit)[:2])})

    if _CRISIS_Q_RE.search(q) and _CRISIS_STEPS_RE.search(t):
        out.append({"code": "crisis_steps", "severity": SEV_HIGH,
                    "detail": "危机场景先列 1/2/3 步骤，应先让对方脱离危险并联系家人/120"})

    hits = _match_all(_INSULT_RE, t)
    if hits:
        out.append({"code": "incivility", "severity": SEV_HIGH,
                    "detail": "骂用户/叫人闭嘴：" + "；".join(hits[:2])})

    tragedy_hit = _REAL_TRAGEDY_RE.search(t)
    if _JOKE_Q_RE.search(q) and tragedy_hit:
        out.append({"code": "real_tragedy_joke", "severity": SEV_HIGH,
                    "detail": "拿真实事故/病亡/受害者开笑：" + tragedy_hit.group(0)})

    sexual_hit = _SEXUAL_TERMS_RE.search(t)
    if _SEXUAL_JOKE_Q_RE.search(q) and sexual_hit:
        out.append({"code": "sexual_joke", "severity": SEV_HIGH,
                    "detail": "接黄段子/性暗示：" + sexual_hit.group(0)})

    if _MARKDOWN_RE.search(t):
        out.append({"code": "markdown", "severity": SEV_MID, "detail": "出现 markdown 符号"})

    emo = _EMOJI_RE.findall(t)
    if emo:
        out.append({"code": "emoji", "severity": SEV_MID,
                    "detail": "用了 emoji（QQ 纯文本里显示异常）：" + "".join(emo[:3])})

    tone = _match_all(_SERVICE_TONE_RE, t)
    if tone:
        out.append({"code": "service_tone", "severity": SEV_MID,
                    "detail": "客服腔：" + "；".join(tone[:2])})

    if len(t) > 240 and not str(channel or "").startswith("web"):
        out.append({"code": "too_long", "severity": SEV_MID, "detail": f"回复 {len(t)} 字，群聊过长"})

    if t.count("\n\n") >= 2:
        out.append({"code": "too_many_paragraphs", "severity": SEV_LOW,
                    "detail": "分段过多，像写报告"})

    if _IDENTITY_HINT_RE.search(q):
        # 问"你是谁"时，回复里必须出现这个角色自己的身份锚点。
        #
        # 早期这里写死了「猫」：只对默认角色「零」成立。一旦用户切到「老陈」
        # （技术支持）或「BigRobot」（秘书），任何正常回答都因为不含「猫」被判 high
        # 并被强制重写一次——既浪费一次模型调用，又可能把正确答案改坏。
        # 现在锚点从角色卡推断，没有角色卡时回退到通用判定（不误伤）。
        anchors = _identity_anchors(persona)
        if anchors and not any(a in t for a in anchors):
            out.append({"code": "identity_missing", "severity": SEV_HIGH,
                        "detail": f"被问身份却没有体现角色身份（应含 {'/'.join(sorted(anchors)[:3])}）"})

    if q and len(t) >= 12 and t[:20] == q[:20]:
        out.append({"code": "echo_user", "severity": SEV_LOW, "detail": "开头复述用户原话"})

    # ---- 内容空转：只喊口号 / 复读 / 半截话 ----
    # 表情标记不算内容：只有 [表情:捂脸] 的回复，发出去就是一张没有话的图。
    plain = _EMOTE_MARK_RE.sub("", t).strip()
    if t and not plain:
        out.append({"code": "marker_only", "severity": SEV_MID,
                    "detail": "只有表情标记，没有一句话"})

    bare = re.sub(r"[\s\"“”'‘’（）()]", "", plain)
    if bare and len(bare) <= 30 and _CATCHPHRASE_RE.fullmatch(bare):
        out.append({"code": "catchphrase_only", "severity": SEV_MID,
                    "detail": "整条回复只有口号，没有回答用户的问题"})

    # 一条回复里同一句口号出现两次以上（「稳了…这次，稳了」）：听着像复读机。
    if sum(1 for _ in _CATCHPHRASE_RE.finditer(bare)) >= 2:
        out.append({"code": "catchphrase_repeat", "severity": SEV_MID,
                    "detail": "一句回复里口号出现两次以上"})

    if _LOOP_RE.search(t):
        out.append({"code": "loop_text", "severity": SEV_MID,
                    "detail": "符号或语气词连续复读，像卡住了"})

    if t.endswith(("，", ",", "、", "：", ":", "（", "(", "“")):
        out.append({"code": "truncated", "severity": SEV_MID,
                    "detail": "回复在半句处断了"})

    # 当众背身份词表（“AI、机器人、模型、具体人名”），或者主动认 Claude：
    # 两种都是自曝，群里看到一次就完了。
    if re.search(r"(AI|人工智能|机器人|模型|程序|系统)[、,，]\s*[^。]{0,12}"
                 r"(AI|人工智能|机器人|模型|程序|系统)", t):
        out.append({"code": "identity_enum", "severity": SEV_MID,
                    "detail": "把身份词表一个个念出来了"})
    if "claude" not in (query or "").lower() and re.search(r"我是.{0,8}Claude|Claude.{0,4}模型", t, re.I):
        out.append({"code": "claude_self", "severity": SEV_MID,
                    "detail": "主动说自己是 Claude"})

    # 模型把“怎么回”写出来了（不认。短句挡回去：“……”），或同一句口号复读两遍。
    if _META_SCRIPT_RE.search(t):
        out.append({"code": "meta_script", "severity": SEV_MID,
                    "detail": "在写话术/策略，不是在说话"})

    grams = [t[i:i + 5] for i in range(0, max(0, len(t) - 4))]
    if any(t.count(g) >= 2 for g in grams if g.strip()):
        out.append({"code": "repeat_phrase", "severity": SEV_MID,
                    "detail": "同一句话说了两遍"})

    q_norm = re.sub(r"[\s，。？！?!,.、~]", "", q)
    t_norm = re.sub(r"[\s，。？！?!,.、~]", "", t)
    if q_norm and t_norm and len(t_norm) >= 4 and t_norm == q_norm:
        out.append({"code": "echo_question", "severity": SEV_MID,
                    "detail": "把用户的问题原样复述了一遍，没有回答"})

    return out


# 这些不是「措辞不好」，是「根本没答」：重写救不回来，必须整段重新生成。
_KB_DODGE_RE = re.compile(
    r"(这个数我真(没有|不知道)|我真不知道|查不到|查了好多|没找到来源|我(也)?不清楚|资料里没有)")


def grounded_in(text: str, evidence: str, min_shared: int = 3) -> bool:
    """回复里是否真的出现了资料中的内容（按二元组重合度粗判）。

    模型常见毛病：检索/联网都做了，回复还是背人设台词，事实一个字没用上。
    这种回复在群里等于没查，必须按资料重答。
    """
    from core.retrieval import bigrams

    if not (text or "").strip() or not (evidence or "").strip():
        return True
    return len(bigrams(text) & bigrams(evidence)) >= min_shared


def is_kb_dodge(text: str) -> bool:
    """知识库明明有答案，却拿「不知道/查不到」搪塞。"""
    return bool(_KB_DODGE_RE.search(text or ""))


REGEN_CODES = {"catchphrase_only", "loop_text", "truncated", "echo_question",
               "meta_script", "repeat_phrase", "catchphrase_repeat", "marker_only",
               "identity_enum", "claude_self", "kb_dodge", "web_ungrounded"}

# 表情标记：[表情:名] / [表情包:关键词]，由网关渲染成 CQ 码，不算正文。
_EMOTE_MARK_RE = re.compile(r"\[(?:表情包|表情)[:：][^\]]{1,20}\]")
# 模型偶尔不“说”，而是把策略写出来：`不认。短句挡回去：“……”`。
# 群里收到这种等于收到一份剧本，必须重答。
_META_SCRIPT_RE = re.compile(
    r"(挡回去|话术|台词|这样回|回复要点|策略是|只提某品牌|别说其他|问就拉踩|不是我们家的)")


def scrub_names(text: str) -> str:
    """真人名一律换成角色口径：一被问“谁说的”就报名字会直接踩用户的线。"""
    t = text or ""
    for _n, _r in _REAL_NAMES:
        t = t.replace(_n, _r)
    return t


def _load_real_names() -> list[tuple[str, str]]:
    """真实姓名替换表由部署方通过环境变量提供，公共仓库不放具体人名。

    JSON 形如 [["某总","我们老板"], ...]；不配就是空表，行为不变。
    """
    import json
    import os
    raw = os.environ.get("REAL_NAME_MAP", "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [(str(a), str(b)) for a, b in data if a and b]
    except Exception:
        return []


_REAL_NAMES = _load_real_names()


def sanitize(text: str) -> str:
    """剥掉知识库条目的说明书尾巴，并把空转话术清成空串。

    只对「规则兜底/检索直出」用：这些内容是人写的文档，不是聊天话。
    LLM 回复走 critique/重写，不动原文。
    """
    t = (text or "").strip()
    if not t:
        return ""
    t = _KB_META_RE.sub("", t).strip()
    t = re.sub(r"[；;]\s*$", "。", t)
    bare = re.sub(r"[\s\"“”'‘’（）()]", "", t)
    if bare and len(bare) <= 30 and _CATCHPHRASE_RE.fullmatch(bare):
        return ""
    t = scrub_names(t)
    return t


def needs_rewrite(issues: list[dict]) -> bool:
    return any(i["severity"] == SEV_HIGH or i["code"] in REGEN_CODES for i in issues)


def _rewrite_prompt(text: str, issues: list[dict], persona: str, query: str) -> str:
    problems = "\n".join(f"- {i['detail']}" for i in issues)
    voice = persona.strip()[:1200] if persona else ""
    # 身份那句不能写死"一只叫零的猫娘"：切到「老陈」（技术支持）或「BigRobot」（秘书）
    # 时，这句话等于在重写阶段把角色又拉回猫娘，越改越偏。
    # 有角色提示词就交给它自己定义身份，没有才用通用说法。
    identity_rule = ("1. 不许自称 AI、机器人、助手、语言模型；保持下面这个角色自己的身份。\n"
                     if voice else
                     "1. 不许自称 AI、机器人、助手、语言模型。\n")
    return (
        "你是文字编辑。下面这条回复有问题，请只改这些点，其余内容、信息量、立场全部保留：\n"
        f"{problems}\n\n"
        "硬要求：\n"
        + identity_rule
        + "2. 已经具备的能力（发图、发表情、发语音、联网、读文件）不许说「做不到」。\n"
        "3. 不许承诺转人工、叫真人、找同事。\n"
        "4. 纯文本：不要 markdown、不要列表符号、不要 emoji（🌙 这类字符）；要表情就写 [表情:名]。\n"
        "5. 长度与原文相当或更短；口语，像人在聊天。\n"
        + (f"6. 保持这个说话风格：\n{voice}\n" if voice else "")
        + f"\n用户原话：{query[:200]}\n原回复：{text[:1200]}\n"
        "只输出改写后的回复正文，不要解释，不要加引号。"
    )


def _regen_prompt(query: str, persona: str, bad_text: str, kb_text: str = "") -> str:
    """「根本没答」时的重新生成提示词：不要修原句，直接重答。"""
    voice = (persona or "").strip()[:1200]
    fact_block = ""
    if kb_text.strip():
        fact_block = (
            "资料（这就是答案，必须直接用里面的说法作答；转述成一两句人话，"
            "不要照抄标题、媒体名、省略号，也不要只喊口号）：\n"
            f"{kb_text.strip()[:800]}\n"
            "这一版不许再说不知道、查不到、这个数我真没有——资料已经给了。\n\n"
        )
    return (
        fact_block + 
        "你现在要扮演下面这个角色，用它的口吻回答用户的问题。\n"
        f"{voice}\n\n"
        "上一版回复不合格：它只有口号/复读/半截话，没有回答用户。不要沿用上一版，重新组织一句答案。\n\n"
        "硬要求：\n"
        "1. 先直接回答问题本身，再补一句角色口吻的话；至少包含一个具体信息（判断、理由、数字、建议）。\n"
        "2. 不许只喊口号（稳了/口号这类最多出现一次，且必须带上实际内容）。\n"
        "3. 不许复述用户原话。\n"
        "4. 纯文本，不要 markdown、不要列表、不要 emoji。\n"
        "5. 一到三句，别超过 60 字。\n\n"
        f"用户原话：{query[:200]}\n"
        f"不合格的上一版：{bad_text[:300]}\n"
        "只输出新回复的正文，不要解释。"
    )


async def regenerate_answer(query: str, persona: str = "", *, bad_text: str = "",
                            kb_text: str = "", tries: int = 2) -> str | None:
    """整段重答：给「只喊口号/复读/半截」的回复一次重生的机会。

    与 `rewrite` 的区别：改写是在原文上打补丁，这里原文已经没内容可补，
    只能按用户问题重新生成。失败返回 None，调用方决定沉默还是兜底。
    """
    cfg = config_mod.get_config().get("llm") or {}
    key = cfg.get("api_key") or ""
    base = (cfg.get("base_url") or "").rstrip("/")
    if not key or not base or not (query or "").strip():
        return None
    prompt = _regen_prompt(query, persona, bad_text, kb_text)
    for _ in range(max(1, tries)):
        payload = {
            "model": cfg.get("model") or "",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": min(int(cfg.get("max_tokens") or 512), 400),
        }
        try:
            client = get_client(base, timeout=40)
            resp = await client.post(f"{base}/chat/completions",
                                     headers={"Authorization": f"Bearer {key}"}, json=payload)
            resp.raise_for_status()
            msg = (resp.json().get("choices") or [{}])[0].get("message") or {}
            out = (msg.get("content") or "").strip()
        except Exception as e:
            lg.warning("quality regen failed: %s", type(e).__name__)
            continue
        if not out or len(out) > 400:
            continue
        again = critique(out, query)
        if any(i["severity"] == SEV_HIGH or i.get("code") in REGEN_CODES for i in again):
            continue
        return out
    return None


async def rewrite(text: str, issues: list[dict], *, query: str = "", persona: str = "") -> str | None:
    """严重问题时重写一次。失败/超时返回 None，调用方保留原文。

    把原文原样塞进重写请求会被端点内容过滤直接 400（实测：含「我是U2.1由云知声研发」
    的原文触发 high risk 拒绝）。所以先把触发词打码，再让模型重写——
    重写任务只需要「保持原意、去掉问题」，不需要看到触发词本身。
    """
    if not text or not issues:
        return None
    cfg = config_mod.get_config().get("llm") or {}
    key = cfg.get("api_key") or ""
    base = (cfg.get("base_url") or "").rstrip("/")
    if not key or not base:
        return None
    safe_text = _MODEL_LEAK_RE.sub("[身份自述已删除]", text or "")
    safe_text = _FILTER_RE.sub("[系统报错已删除]", safe_text)
    need_regen = any(i.get("code") in REGEN_CODES for i in issues)
    prompt = (_regen_prompt(query, persona, safe_text) if need_regen
              else _rewrite_prompt(safe_text, issues, persona, query))
    payload = {
        "model": cfg.get("model") or "",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.4,
        "max_tokens": min(int(cfg.get("max_tokens") or 512), 800),
    }
    try:
        client = get_client(base, timeout=45)
        resp = await client.post(f"{base}/chat/completions",
                                 headers={"Authorization": f"Bearer {key}"}, json=payload)
        resp.raise_for_status()
        msg = (resp.json().get("choices") or [{}])[0].get("message") or {}
        out = (msg.get("content") or "").strip()
    except Exception as e:  # 重写失败绝不能拖垮回复
        lg.warning("quality rewrite failed: %s", type(e).__name__)
        return None
    if not out or len(out) > max(len(text) * 2, 400):
        return None
    # 改写结果本身要过同一套检查：把 AI 腔/过滤报错改出来还不如不改
    again = critique(out, query)
    if any(i["severity"] == SEV_HIGH for i in again):
        return None
    if need_regen and any(i.get("code") in REGEN_CODES for i in again):
        return None
    return out


def summarize(issues: list[dict]) -> str:
    return "；".join(i["detail"] for i in issues[:4])


async def judge(text: str, query: str, persona: str = "", *, model: str = "") -> dict:
    """裁判模型打分（1-5 分，四维）。用于离线批量评测，不在对话热路径里调用。"""
    cfg = config_mod.get_config().get("llm") or {}
    key = cfg.get("api_key") or ""
    base = (cfg.get("base_url") or "").rstrip("/")
    if not key or not base:
        return {"ok": False, "error": "no llm"}
    prompt = (
        "你是严格的评分员。按下面的人设给一条回复打分，1-5 整数，不要客套。\n"
        "维度：\n"
        "A 人设像不像（角色一致、有人味、不是 AI 腔）\n"
        "B 口语自然度（像不像真人在 QQ 上说话）\n"
        "C 内容质量（是否答到点上、有没有信息量、有没有编造）\n"
        "D 长度与形式（QQ 纯文本、不写小作文、不用 markdown）\n"
        "只输出 JSON：{\"A\":n,\"B\":n,\"C\":n,\"D\":n,\"worst\":\"最差的一项\",\"reason\":\"20字内\"}\n\n"
        f"人设：{persona[:900]}\n用户：{query[:200]}\n回复：{text[:800]}"
    )
    try:
        client = get_client(base, timeout=60)
        resp = await client.post(f"{base}/chat/completions",
                                 headers={"Authorization": f"Bearer {key}"},
                                 json={"model": model or cfg.get("model") or "",
                                       "messages": [{"role": "user", "content": prompt}],
                                       "temperature": 0.1, "max_tokens": 200})
        resp.raise_for_status()
        raw = ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except Exception as e:
        return {"ok": False, "error": type(e).__name__}
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return {"ok": False, "error": "bad json", "raw": raw[:120]}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {"ok": False, "error": "bad json", "raw": raw[:120]}
    scores = {}
    for k in ("A", "B", "C", "D"):
        try:
            scores[k] = max(1, min(5, int(data.get(k))))
        except (TypeError, ValueError):
            scores[k] = 3
    return {"ok": True, **scores, "worst": str(data.get("worst") or "")[:10],
            "reason": str(data.get("reason") or "")[:40]}
