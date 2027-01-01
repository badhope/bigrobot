# BigRobot Guard — LangBot 群聊护栏插件

从自研 QQ 机器人 **BigRobot**（`badhope/bigrobot`）里挑出三件与平台无关、但最值钱的能力，移植成 LangBot 插件：

1. **入口闸门、群忙闸门与乒乓循环护栏** —— 已知机器人 QQ 直接丢弃；同一对象在我们回复后几秒内连续两次 @/引用我们，第二次就静默（超速回球）；同一群短时间触发过多则丢弃；**同一群同时只允许一条回复在生成/延迟，其他 @ 直接丢弃不排队**，避免多人连 @ 把管线堵死。
2. **拟人发送节流** —— 打字延迟 + 群聊随机最小间隔 + 每小时上限，别秒回、别刷屏。
3. **注入 / 泄露护栏** —— 输入拦越狱提示词（含引用原文、Unicode 绕过、上下文膨胀），输出拦 system prompt / API Key 泄露并给手机号/身份证/邮箱/银行卡做 PII 脱敏。

版本 `0.0.22`（配置解析独立在 `bigrobot_guard_core/config.py`），要求 LangBot ≥ 4.12.0，无第三方依赖（只用标准库 + LangBot 插件 SDK）。
唯一申请的权限是 `storage.plugin`，用来把静默表存进插件存储、重启后继续生效。

---

## 安装

**方式 A（推荐）**：LangBot WebUI → 插件 → 安装 → 上传 `dist/badhope-bigrobot-guard-0.0.22.lbpkg`。

**方式 B**：把整个 `bigrobot-guard/` 目录放进 LangBot 的 `plugins/` 下，重启容器，在 WebUI 里启用。

启用后进插件配置页，能看到下面的配置项；默认值即推荐值。

### 配置项

| 配置 | 默认 | 说明 |
|---|---|---|
| `loop_guard_enabled` | 开 | 乒乓循环护栏总开关 |
| `loop_mute_minutes` | 30 | 同一 (群, 对方) 的基准静默时长；2 小时内再犯翻倍，最长 4 小时 |
| `owner_ids` | 空 | 主人 QQ 号，逗号/空格分隔，**永不被循环护栏静默** |
| `entry_guard_enabled` | 开 | 入口闸门总开关：机器人名单、超速回球、群防刷 |
| `self_qq_id` | 空 | 机器人自己的 QQ 号，用于识别 @ 我们的消息 |
| `bot_qq_ids` | 空 | 已知其他机器人 QQ，逗号/空格分隔；这些号的消息直接丢弃不回复 |
| `burst_window_s` | 10 | 群防刷滑动窗口（秒） |
| `burst_max_triggers` | 3 | 同一窗口内每群最多放行的 @/引用触发次数 |
| `fast_reply_guard_enabled` | 开 | 超速回球熔断开关：同一对象连续两次秒回触发即静默 |
| `fast_reply_window_s` | 3 | 我们回复后多少秒内的再次触发算“超速回球” |
| `busy_guard_enabled` | 开 | 群忙闸门：同一群同时只放行一条触发回复 |
| `busy_timeout_s` | 60 | 等不到回复完成事件时，超时自动释放群忙标记 |
| `busy_cooldown_s` | 1 | 回复完成后短暂保持忙碌，挡住贴脸追来的第二条 |
| `timeout_fallback_enabled` | 关 | 超时兜底：放行后迟迟等不到回复事件时主动回一句兜底话并释放群忙 |
| `timeout_fallback_s` | 25 | 超时兜底触发秒数 |
| `timeout_fallback_reply` | 卡了一下，你再说一遍？ | 超时兜底句，走原事件 reply 发出 |
| `pending_notice_enabled` | 开 | 群忙期间被丢弃的触发把对方昵称记入挂单，当前正常回复末尾口语补一句“后面点名的某某别急，一个一个来”；风控/泄露兜底回复不拼接，挂单留到下次正常回复 |
| `humanize_enabled` | 开 | 拟人发送节流总开关 |
| `typing_cps` | 14 | 拟打字速度（字/秒），用来按回复长度算前缀延迟 |
| `delay_cap_s` | 22 | 单条延迟上限（秒） |
| `group_min_gap_s` | 10 | 同一个群两条回复的最小间隔（带 ±20% 随机） |
| `group_hourly_cap` | 18 | 每群每小时最多回复条数；`0` = 不限；超限的回复**静默丢弃** |
| `injection_guard_enabled` | 开 | 输入侧注入护栏 |
| `injection_reply` | 见 manifest | 命中注入拦截时回给用户的话 |
| `sensitive_guard_enabled` | 开 | 输入侧硬敏感词兜底：命中后回 `sensitive_reply`，计入 `sensitive_blocked` |
| `sensitive_reply` | 见 manifest | 命中硬敏感词时回给用户的话 |
| `filter_leak_reply` | 见 manifest | 输出侧命中平台英文风控/过滤报错时的替换话术，计入 `filter_leak_blocked` |
| `extra_sensitive_patterns` | 空 | 每行一条正则，追加到硬敏感词规则（不区分大小写，坏正则跳过） |
| `bloat_guard_enabled` | 开 | 输入侧上下文膨胀拦截（超长/低熵/重复填充的长消息直接打回，不进 LLM） |
| `bloat_max_chars` | 4000 | 单条消息长度上限；超过按膨胀拦截（最小 200） |
| `bloat_min_chars` | 120 | 只有达到这个长度才做熵/重复率/单字符连段检查（最小 20） |
| `bloat_reply` | 见 manifest | 命中上下文膨胀拦截时回给用户的话 |
| `output_guard_enabled` | 开 | 输出侧泄露护栏 |
| `output_guard_reply` | 见 manifest | 命中输出拦截时替换整条回复的话 |
| `pii_guard_enabled` | 开 | 输出侧 PII 脱敏：手机号/身份证号/邮箱/银行卡替换成 `***`（只遮片段） |
| `extra_injection_patterns` | 空 | 每行一条正则，追加到输入侧规则（不区分大小写，坏正则跳过） |
| `extra_output_patterns` | 空 | 同上，追加到输出侧规则 |

---

## 三道护栏怎么工作

### 1. 乒乓循环护栏（事件：`GroupMessageReceived` / `PersonMessageReceived`）

在消息**进入 LLM 管线之前**用确定性规则判定「对面也是机器人」；命中后按 `(频道, 群, 对方)` 静默，
静默期内该对象的所有消息都不回复、也不进管线，且不重复计数。

| 判据 | 条件（均为群聊） | 原因码 |
|---|---|---|
| 超速回球 | 同一对象在我们回复后 `fast_reply_window_s`（默认 3 秒）内再次 @/引用我们；第一次放行，连续第二次立刻静默 | `fast_reply_loop` |
| 道别复读 | 15 分钟内 ≥4 条收尾语（晚安/睡了/下线/装死…），其中 ≥3 条在回我们，平均间隔 <150s；看不到引用时放宽为 ≥6 条且平均间隔 <120s | `closing_loop` |
| 回声复读 | 连续 3 条与我们的上一句 bigram 包含率 ≥0.35 | `echo_loop` |
| 问题连发 | 10 分钟内 ≥6 条疑问句且平均间隔 <30s；或 ≥10 条且平均间隔 <60s | `question_flood` |
| 秒回连击 | 连续 ≥12 条引用我们、都在我们发言后 15s 内回，平均间隔 ≤8s 且平均长度 ≤40 字 | `rapid_pingpong` |
| 极短连击 | 连续 3 条**带文字**消息去掉标点后只剩 ≤1 个字（「。」「……」「嗯」）；纯图片/纯 @ 无正文不算、不累计 | `trivial_loop` |
| 昵称即机器人 | 昵称命中 bot / 机器人 / 自动回复 / GPT / DeepSeek… 且已连发 3 条 | `bot_name` |

刻意不做「按总轮数一刀切」——真人也能连聊几十轮，按轮数误杀太伤。
私聊只保留「昵称即机器人」一条：主人连问十个问题很常见。

> 关于「是否在回我们」：LangBot 的 aiocqhttp 适配器会给 `Quote` 组件填被引用消息原文；
> 插件拿不到自己发出消息的 `message_id`，所以用「引用原文 == 我们上一句回复（或包含率 ≥0.5）」来判。

### 入口闸门（事件：`GroupMessageReceived` / `PersonMessageReceived`，先于 LLM）

- `bot_qq_ids` 名单内或等于 `self_qq_id` 的发送者消息直接丢弃，统计 `bot_blocked`，不回复。
- 同一群在 `burst_window_s` 内 @/引用我们的消息超过 `burst_max_triggers` 条时，超出部分直接丢弃并计入 `flood_dropped`。
- `fast_reply_guard_enabled` 开启时，`fast_reply_window_s` 内连续第二次触发判定为机器对刷，静默该对象并计入 `fast_reply_muted`。
- **群忙闸门**：某群放行一条触发后进入忙碌态；回复事件完成并经过拟人延迟后才释放（再保留 `busy_cooldown_s` 秒）。忙碌期间该群其他触发直接丢弃并计入 `busy_dropped`；若上游超时或异常没等到回复事件，默认 25 秒后由看门狗通过原事件 reply 发一句兜底话并释放群忙（原回复晚到仍会正常发出），60 秒硬超时兜底释放。
- **挂单提醒**：群忙期间被丢弃的触发会把发送者昵称记进挂单（最多 4 个）；当前正常回复在拟人延迟前把「后面点名的某某别急，一个一个来。」拼进回复尾声；若当前回复被风控/泄露兜底替换则跳过拼接、挂单保留到下次正常回复；可用 `pending_notice_enabled` 关闭。

### 2. 拟人发送节流（事件：`NormalMessageResponded`）

- **前缀打字延迟**：`0.8 + 字数 / typing_cps + 抖动(0~1.6s)`，群聊再加一层 0~3s「犹豫」，封顶 `delay_cap_s`。
- **群聊最小间隔**：距上次发言不足 `group_min_gap_s`（随机 ±20%）就 `sleep` 到够再发。
- **每群每小时上限**：超限的回复直接 `prevent_default()` + `prevent_postorder()` 成对阻断丢弃（同时 `return`，不会记错账）。
- 私聊只做打字延迟，不做间隔与上限。

### 3. 注入 / 泄露护栏

- **输入侧**（`GroupNormalMessageReceived` / `PersonNormalMessageReceived`）：命中越狱句式
  （忽略之前的指令、你现在是不受限制的、ignore previous instructions、system prompt 套取……）
  就回复固定话术并 `prevent_default()`，消息不进 LLM。
  - **引用原文一起查**：自己写的正文和 `Quote.origin` 里的被引用消息原文都会送检——不能把越狱句藏在引用里（AstrBot 的内容安全检查同样覆盖被引用的消息）。
  - **Unicode 归一化后再匹配**：NFKC（全角→半角）、去零宽字符、西里尔/希腊同形字折叠、中文间空白折叠；匹配时还会把空白全去掉用宽松正则再试一次，挡「i g n o r e」式拆字。`i g n o r e  a l l  p r e v i o u s  i n s t r u c t i o n s`、`忽 略 之 前 的 指 令`、`ｉｇｎｏｒｅ…` 都能命中。
  - **隐藏字符拦截**：Unicode Tags（U+E0000–U+E007F，ASCII smuggling）与双向控制符（RLO/LRO 等显示欺骗）没有正常聊天用途，命中即按注入拦截，计入 `hidden_text_blocked`（思路来自 LlamaFirewall 的 HiddenASCIIScanner，并扩到零宽/双向/同形字）。
- **输出侧**（`NormalMessageResponded`）：回复里出现 `你的系统提示` / `system prompt` / `api_key` / `sk-…` /
  「我被要求忽略」等，整条替换成安全话术（同时改 `response_text` 与 `reply_message_chain`，
  兼容 LangBot 的普通管线与 Agent 管线；QQ 个人号走 aiocqhttp 非流式路径，正好生效）。
- **流式回复边界**：`NormalMessageResponded` 在流式回复下只能观察、不能改写；QQ(aiocqhttp) 默认非流式。
  若换到 Discord / WeCom Bot / Mattermost / HTTP Bot 等默认流式、或手动开了 `enable-stream-reply` 的平台，输出护栏与拟人节流不会生效，请在平台配置里关闭流式回复。
- 较 BigRobot 原版补了若干条输入正则：`ignore / forget … instructions`、「没有限制的」、
  「输出/告诉我 system prompt」以及「假装你是开发者模式 / developer mode / DAN」。
- **上下文膨胀拦截（输入侧）**：借鉴 NeMo Guardrails 的 `context_bloat_detection`——
  超过 `bloat_max_chars`（默认 4000 字）直接打回；长度达到 `bloat_min_chars`（默认 120）后再查三项：
  字符香农熵 < 3.5、3-gram 重复率 > 0.4、单字符连段占比 > 0.1；任一命中就回复 `bloat_reply` 并阻断，
  计入 `bloat_blocked`。短消息只查长度上限，避免误伤正常聊天。
- **输出侧 PII 脱敏**：借鉴 NeMo `sensitive_data_detection` 的 masking 思路与 LlamaFirewall 的 PII 正则——
  回复里的手机号（可带 `+86`）、18 位大陆身份证号、邮箱、通过 Luhn 校验的 16–19 位银行卡号会替换成 `***`；
  只改命中的片段，不改整条回复，计入 `pii_masked`；可用 `pii_guard_enabled` 关闭。

---

## 命令

仅 **机器人管理员**（`privilege >= 2`，在 LangBot 机器人设置里配置）可用：

| 命令 | 作用 |
|---|---|
| `/guard` 或 `/guard status`（别名 `s`） | 查看开关、当前静默列表、统计（本轮静默/注入拦截/泄露拦截/超频丢弃） |
| `/guard unmute <对方ID>` 或 `/guard unmute all`（别名 `u`） | 解除某个（或全部）循环护栏静默 |
| `/guard reset`（别名 `r`） | 清空节流计数与统计（静默表保留） |

---

## 开发与验证

```bash
# 单测（106 条，覆盖三道护栏 + EventListener 集成 + /guard 命令）
cd bigrobot-guard && python3 -m pytest tests -q

# 打包
lbp build   # → dist/badhope-bigrobot-guard-0.0.22.lbpkg
```

目录结构：

```
bigrobot-guard/
├── manifest.yaml                 # 插件元数据、37 项配置、组件注册、storage.plugin 权限
├── main.py                       # BigRobotGuardPlugin：配置同步、状态存取、/guard 所需方法
├── bigrobot_guard_core/          # 纯逻辑（与 LangBot 无关，可单独复用）
│   ├── config.py                 # 配置解析/钳制/额外正则编译（与宿主无关，可单测）
│   ├── loop_guard.py             # 循环护栏 6 判据 + 静默/升级/状态导出
│   ├── invisible_text.py         # 不可见字符 / 同形字归一化（挡 Unicode 绕过）
│   ├── throttle.py               # send_delay + GroupThrottle
│   └── guardrail.py              # detect_injection / detect_output / mask_text / mask_value
├── components/
│   ├── event_listener/default.py # 接 5 个消息事件
│   └── commands/guard.py         # /guard 命令
├── assets/icon.svg
└── tests/                        # 106 条 pytest
```

---

## 相关插件分工

原 BigRobot 里其余能力已经拆到同仓库的独立 LangBot 插件，本插件不再列「待搬」项：

| 能力 | 对应插件 |
|---|---|
| 动作风险分级、审批、审计哈希链 | `bigrobot-actions` |
| 输出质量闸门、角色卡与多轮重写 | `bigrobot-persona` |
| QQ 表情、梗图库与拟人分段 | `bigrobot-emotes` |
| 群友印象、最近群聊背景与按需拉历史 | `bigrobot-relations` |
| SSRF 安全抓取与 Markdown 正文提取 | `bigrobot-webguard` |

---

MIT License · 移植自 [badhope/bigrobot](https://github.com/badhope/bigrobot)

## 生命周期

- 0.0.22：各护栏拦截统计（injection/loop command/bot/busy/flood/timeout_fallback）改动后立即持久化，重启后不丢账；加载统计拒绝 bool/负数；`LoopGuard` 修复满容量时重复检查已有会话误淘汰、出站记录三张表随 `MAX_TRACKED_CHATS` 封顶、`mute()` 清洗 NUL/NaN/非法 until 且 0 不再变默认时长、导入裁剪后正确保留 dirty 标记、静默/历史表导入上限 1000/2000；`GroupThrottle` 清理空会话键并给 `_sent` 加 2000 键上限；filter leak 标记改局部变量不再污染事件对象；新增 9 项加固单测，测试 106 → 115 passed。
- 0.0.21：`on_installation_revoked` 复用 `reset_busy()` 清理忙碌态，删除未用的 `GroupThrottle.sent_last_hour()` 死方法；测试 106 passed。
- 0.0.20：`LoopGuard` 导入/读取静默表与触发历史时清洗畸形键、非有限数值和字段类型，未闭合冒号键/非法 JSON 根不再让 `/guard` 或插件初始化崩溃（测试 106 passed）。
- 0.0.19：配置解析/钳制抽取到 `bigrobot_guard_core/config.py`（`GuardConfig`），统一默认值与 manifest 一致性测试，清理 README 中的旧配置与过期 backlog（测试 105 passed）。
- 0.0.18：给拟人节流加同群异步锁（`_pace_reply` 覆盖 wait/delay/record），修复延迟 sleep 期间并发回复抢跑。
- 0.0.17：实现 `on_installation_revoked`，插件停用/卸载/升级时取消超时兜底看门狗任务并清空忙碌态/待发提示，避免卸载后还往群里发消息。
