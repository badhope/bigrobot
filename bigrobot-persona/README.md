# bigrobot-persona — 角色卡 · 人设注入 · 输出质量闸门

BigRobot 的通用角色人设插件（LangBot 4.12+）。提供一个可复用框架：把 `bigrobot_persona_core/data/characters/*.json` 里的角色卡渲染成系统提示词，注入 Chat 管线，并在回复发出前做确定性质量体检与可选重写。

> 本仓库只放通用框架与中性示例角色 `demo`（小满）。具体角色内容、专属立场/话术/业务知识请自行放在部署侧的私有角色卡里，不要提交到本仓库。

## 功能

1. **角色卡注入**：21 张内置角色卡渲染为系统提示词（支持 `{{slot}}` 槽位与 `persona_slot_overrides` 覆盖）；支持全局切换与单会话覆盖。
2. **输出质量闸门**：确定性规则体检 + 角色守卫；支持 `off` / `audit` / `rewrite` / `ensemble` 四种模式；仅在改写结果分数确实更高时采用。
3. **识图**：当前消息或引用消息里的原图会直接附到本轮 user 多模态内容，最多 4 张（可配置）。
4. **角色能力边界声明**：`/persona caps` 查看声明式 tools/skills/mcp/extensions 白名单（仅校验与展示，实际工具开关仍由 LangBot 控制）。
5. **评测脚本**：`eval/` 提供通用评测/多轮/压力测试/角色一致性 harness，可用 OpenAI 兼容端点运行。

## 安装与配置

```bash
lbp install dist/badhope-bigrobot-persona-0.1.9.lbpkg
```

插件配置项：`inject_enabled`、`inject_mode`（append/replace）、`default_persona`（默认 `demo`）、`persona_slot_overrides`、`persona_edge_level`、`persona_edge_overrides`、`gate_mode`、`gate_max_rounds`（1-3，默认 1）、`model_uuid`、`rewrite_timeout_s`、`attach_images_enabled`、`attach_max_images`、`persona_caps_items`。

权限：`storage.plugin`、`models.read`、`models.invoke`、`agent.context`（Agent 管线人设摘要，需部署侧显式授权）。

## 角色卡结构

`data/characters/<id>.json` 是唯一事实源。渲染顺序：`你是「名字」。tagline` →【设定事实】→【身份】【来历】【所处的世界】【外形】【性格】【习惯与癖好】【关系】【说话方式】【小动作与口癖】【分寸与红线】→【经历年表】→【专业底稿】→【场景反应手册】→【参考语气】→【不许做的事】→【资料没有的事】。

字段：`id`、`name`、`tagline`、`fields`、`narrative`、`lore`、`knowledge`、`playbook`、`taboos`、`voice_samples`、`catchphrases`、`slots`、`edge_levels`、`temperature`、`version`、`unknown_policy`。

内置 21 张卡：`demo` 小满（默认，中性示例）、`zero` 零、`secretary` 白、`minimal` 剪、`presale` 岚、`tech` 椋、`analyst` 数、`researcher` 砚、`socratic` 问、`study-coach` 岸、`interview-coach` 影、`creative` 栗、`copywriter` 棠、`schedule` 时、`companion` 澜、`warm` 满，以及 5 张经典文学讽刺占位角色：`ah-q` 阿Q、`kong-yiji` 孔乙己、`don-quixote` 堂吉诃德、`ochumelov` 奥楚蔑洛夫、`belikov` 别里科夫。

### 文学讽刺角色与槽位模板

`ah-q`、`kong-yiji`、`don-quixote`、`ochumelov`、`belikov` 是 5 张经典文学讽刺占位角色，用来演示“性格缺点”类的文学角色卡写法：精神胜利法、死鸭子嘴硬、宏大叙事、见风使舵、套中人式保守。它们只作为**喜剧化文学讽刺**，卡内写明了不攻击真实个人/群体、不带脏字、不造谣、不碰现实敏感议题、不绕平台审核等红线。

每张卡可以用 `slots` 定义模板变量，正文里用 `{{slot_name}}` 引用；公开仓库只提供中性默认值（如 `咱们这边`、`对面那边`、`读书人`），**不写任何真实品牌、地区、国家、机构或人物**。部署时可以在私有 overlay 改角色卡的 `slots`，或者在插件配置里用 `persona_slot_overrides` 覆盖，不需要改代码：

```json
{
  "ah-q": {
    "preferred_symbol": "品牌甲",
    "rival_symbol": "品牌乙",
    "self_label": "内行",
    "rival_label": "外行"
  }
}
```

- 槽位覆盖按角色卡生效，只影响所选卡的 `{{slot}}` 渲染，不会改公开文件，也不影响其他卡。
- 未传覆盖时使用卡里的中性默认值；非法 JSON 会被忽略并回退到默认值。
- 具体品牌、阵营、立场等只在部署侧私有配置里填；不要把它们写回公开角色卡或提交记录。
- 这些角色可以嘴硬、转移话题、自嘲式双标，但不能对真实的人无理由攻击、扣帽子或进行群体羞辱。需要更激烈的群聊话术时，请在自己的私有角色卡里扩展并自行承担审核责任。

### 换成自己的角色/内容

- 在 `data/characters/` 新增 `<your_id>.json`，把 `default_persona` 指向它；或在部署时用私有 overlay 覆盖插件目录后重新 `lbp build`。
- 角色专属的立场判定、兜底话术、尾部提醒等策略建议放在私有构建里扩展，不要硬编码进公共模板。
- 代码里所有日志、文档、测试与默认值使用占位 id/号码（`demo`、`1000001` 等），不要写真实账号或具体争议内容。
- `CharacterCard.render()` 带实例级缓存，同一条回复多次审计/重写不会重复拼接。

## 表达锋利度（合规尺度开关）

`persona_edge_level` 是全局“表达锋利度”开关，取值 0–3，默认 1；`persona_edge_overrides` 可以按角色卡覆盖（JSON，例如 `{"ah-q": 2}`）。角色卡的 `edge_levels` 可自定义每个等级的一句话；没写时用内置的通用尺度说明。

| 等级 | 名称 | 只调什么 | 始终不允许 |
| --- | --- | --- | --- |
| 0 | 收敛 | 正常、友善、直接回答，不阴阳、不抬杠 | 脏话、辱骂、人身攻击、骚扰、群体羞辱、造谣、隐私曝光、现实敏感议题、绕平台审核 |
| 1 | 正常 | 保留角色原有的嘴硬和小讽刺，点到为止 | 同上 |
| 2 | 毒舌 | 更尖锐的观点挖苦、反问、比喻、自嘲式夸张；只对说法和场景 | 同上 |
| 3 | 尖锐（合规上限） | 最尖的文学化讽刺、连续反问、夸张抬杠 | 同上 |

这个尺度**不开放骂人脏话、人身攻击或平台违规内容**——不存在“开了就能骂”的档位。每一档都会把 `【不许做的事】`、角色红线与平台规则压在尺度之上，冲突时以更严格的红线为准；质量闸门的 `incivility` 等高危规则也不改。

- **2–3 档的口语感叹词**：允许偶尔使用「靠」「我靠」「离谱」「好家伙」「服了」这类非指向性口语感叹词，只能对场景或自己感叹，不能对着人骂、不刷屏、不叠加侮辱词；0–1 档不开启。
- **仍然禁止**：直接侮辱词、脏话、人身攻击、群体羞辱、骚扰、造谣、隐私曝光和现实敏感议题；`quality.py` 的 `incivility` 规则继续拦截重辱骂词，`persona_edge_level` 无法关闭该规则。

```json
{
  "persona_edge_level": 2,
  "persona_edge_overrides": {"belikov": 1, "ah-q": 3}
}
```

`/persona show <id>` 与 `/persona status` 会显示当前生效的表达尺度。

## 质量闸门规则码

- **high（触发重写）**：`empty`、`ai_self`、`capability_refusal`、`json_leak`、`fake_handoff`、`product_dodge`、`model_leak`、`filter_leak`、`internal_id_leak`、`medical_prescribe`、`crisis_steps`、`incivility`、`real_tragedy_joke`、`sexual_joke`、`identity_missing`，以及角色守卫映射的 `char_*`。
- **mid（记录；部分触发整段重答）**：`markdown`、`emoji`、`service_tone`、`chat_too_long`、`too_long`、`marker_only`、`catchphrase_only`、`catchphrase_repeat`、`loop_text`、`truncated`、`identity_enum`、`claude_self`、`meta_script`、`repeat_phrase`、`echo_question`。
- **low**：`too_many_paragraphs`、`echo_user`。

`rewrite` 用同套规则复查结果，分数必须高于原文才替换；失败保留原文。

## 命令（需管理员权限）

| 命令 | 作用 |
|---|---|
| `/persona` / `status` | 状态与统计 |
| `/persona list` | 列出角色卡 |
| `/persona show <id>` | 角色卡预览 |
| `/persona use <id>` / `use <id> here` | 全局/本会话切换角色 |
| `/persona on` / `off` | 恢复默认角色 / 关闭注入 |
| `/persona clear` / `clear global` | 清除本会话覆盖 / 恢复默认 |
| `/persona check <文本>` | 体检一段回复 |
| `/persona stats` / `reset-stats` | 统计 / 清空统计 |
| `/persona caps [id]` | 查看能力边界声明 |

## 测试

```bash
python -m pytest tests -q
lbp build
```

## 已知边界

- **流式回复**：`NormalMessageResponded` 在流式回复下只能观察、不能改写（LangBot 文档）。QQ(aiocqhttp) 默认非流式，正好生效；若在 Discord / WeCom Bot / Mattermost / HTTP Bot 等默认流式或手动开启 `enable-stream-reply` 的平台使用，质量闸门与改写不会生效，请关闭该平台的流式回复。
- **两条注入路径**：`PromptPreProcessing` 只对 Chat 管线生效（注入完整角色卡）；Agent 路由改听 `AgentContextRequested`，写入 ≤1200 字的人设摘要（`context_text` 上限，超长自动截断），需要在部署侧显式授予 `agent.context` 权限（旧安装升级后要重新授权一次）。
- `model_uuid` 已改为 `llm-model-selector` 下拉选择器，值仍是模型 UUID，老配置无需迁移。

## 数据与隐私

插件存储键 `bigrobot_persona_state_v1`，只保存当前角色、会话覆盖、统计与最近 20 条体检摘要；用户原话只保存在内存（每个会话最近 1 条）。不要把具体业务角色卡、真实群聊内容或密钥提交到公开仓库。

- 0.1.9：`load_state` 的 `chat_overrides` 限 500 项/键长 200，recent 先取最后 20 再清洗并安全处理超大整数时间戳，统计拒绝 bool/负数；图片收集拒绝空 payload、空 `base64://` 与非 base64 data URL；`quality.judge` 拒绝非对象 JSON、bool/Infinity 分数；`persona_caps` 非法 ids 容器清洗并封顶 200；槽位覆盖拒绝 bool/NaN 并截断键值；角色卡 slots 过滤 bool/NaN、edge_levels 只接受非空字符串；新增 6 项加固单测，测试 89 → 95 passed。
- 0.1.8：把当前消息/引用图片收集与 `ContentElement` 归一化抽到 `bigrobot_persona_core/media.py`（新增 3 项模块单测），删除未引用的旧 quality 辅助与 `match_persona` 死代码；测试 86 → 89 passed。
- 0.1.7：角色卡加载过滤畸形 lore/知识项与非有限数值（Inf/NaN 回退默认），坏字段不再让渲染崩；`normalize_edge_level` 安全处理 NaN/Inf/布尔；持久化状态里的畸形 `recent`/统计不再让状态输出抛异常（测试 86 passed）。
- 0.1.6：配置解析/JSON 覆盖解析抽取到 `bigrobot_persona_core/config.py`（`PersonaConfig`），补齐异常输入容错与 manifest 默认值一致性测试，移除未用旧钩子 `tail_reminder_block`；测试 82 passed。
- 0.1.5：新增 `gate_max_rounds`（1-3）多轮重写/重答——每轮只在规则分严格提高时采纳，问题清干净提前停止。
