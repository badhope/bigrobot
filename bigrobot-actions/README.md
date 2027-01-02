# bigrobot-actions — 动作风险分级 · 审批 · 审计哈希链

从 BigRobot 的动作风控层（`core/actions/*`）移植的 LangBot 插件（v0.0.18，插件名 `badhope/bigrobot-actions`）。
给 LLM 的平台调用装上「先分级、再判权、危险动作人工批、全程可校验」四道闸。

## 做了什么

- **多协议（18 种 LangBot 适配器）**：默认 `protocol: auto` 跟随当前机器人协议，OneBot v11 走原生动作/群名片同步，其他协议自动识别并在不支持时返回可读错误或跳过，不会把 OneBot 动作名丢给适配器；支持配置或管理员 `/actions protocol` 运行时切换，详见 [`docs/protocols.md`](../docs/protocols.md)。
- **动作注册表（31 个）**：把 LangBot 4.12 适配器实际支持的平台 API 整理成动作，按风险分三档：
  - **L0 只读（17）**：`now`（本地时间）、`get_login_info`、`get_status`、`get_version_info`、`get_group_list`、
    `get_group_info`、`get_group_member_list`、`get_group_member_info`、`get_group_honor_info`、`get_friend_list`、
    `get_user_info`、`get_message`、`get_forward_msg`、`get_image`、`get_record`、`can_send_image`、`can_send_record` 等；
  - **L1 可逆写（10）**：`send_message`、`delete_message`、`send_group_forward_msg`、`mute_member`、`unmute_member`、
    `set_group_card`、`set_group_name`、`set_group_whole_ban`、`approve_friend_request`、`approve_group_invite`；
  - **L2 破坏性（4）**：`kick_member`、`leave_group`、`set_group_admin`、`set_group_special_title`。
- **参数白名单**：每个动作只透传声明的参数，多余字段丢弃并在审批单里记 `dropped`。
- **授权判定**：
  - 取「部署档位」与「触发者档位」的较小值作为有效档位（T0 只读 / T1 辅助 / T2 运营 / T3 自治，T3 还要 `allow_tier3`）；
  - L0 永远放行；L2 必须 `l2_enabled` 打开 **并且** 进审批（`leave_group` 无论如何都强制审批）；
  - 被授权 QQ 按部署档位放行 L1；陌生 QQ 触发 Agent 时只读；Agent 在 T1 只允许 `t1_allowlist` 里的动作（默认只有 `send_message`）。
- **审批单**：`pending → executing → executed / failed / denied / expired`；带参数摘要 `params_digest`，
  批准前校验状态、过期时间和摘要是否被改（防「先批 A、后换成 B」）；批准是一次性的，先置 `executing` 再执行；
  参数在入库/摘要/执行前统一去掉 U+0000（NUL），避免存储后端拒绝或参数被截断；服务层兜底校验处理人必须是管理员 / 定时任务；`/actions clear` 可一键拒绝全部待审批单（过期的记过期）。
- **审计哈希链**：`action.denied / action.invalid / action.pending_approval / approval.approved / approval.denied /
  approval.expired / approval.tampered / action.executing / action.executed / action.failed` 全部按
  `sha256(prev_hash + 记录)` 串链存插件 KV，`/actions audit --verify` 可校验链是否被改动。
  校验同时检查结构连续性：创世记录 / 裁剪锚点一致、记录编号逐条 +1、`next_id` 与链尾衔接（尾部被删也能发现）。
- **Merkle 指纹**：每条记录哈希再做一棵二叉 Merkle 树（叶子 `0x00` / 节点 `0x01` 域分隔，奇数节点上提），
  `AuditChain.inclusion_proof(id)` 可生成单条记录的包含证明并用 `verify_inclusion_proof()` 离线校验；
  `/actions audit --root` 输出「链头哈希 + Merkle 根 + 裁剪锚点」，抄到外部即可事后比对历史是否被裁剪/改动；
  `AuditChain.export_document()` + `verify_export_document()` 提供自包含的离线导出校验。

## 安装与配置

```bash
lbp install dist/badhope-bigrobot-actions-0.0.18.lbpkg
```

权限：`storage.plugin`、`bot.read`、`bot.platform_api`、`bot.message.send`。其中 `bot.read` 用于群名片同步时列出机器人列表；安装后需在插件权限页确认授予全部声明的权限（或通过 `PUT /api/v1/plugins/badhope/bigrobot-actions/permissions` 带 `confirm=true` 确认）。

| 配置项 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `tool_enabled` | boolean | `true` | 是否把 `bigrobot_action` 工具暴露给模型 |
| `deployment_tier` | integer | `1` | 部署档位 T0–T3；T3 仍需 `allow_tier3=true` 才生效，否则按 T1 |
| `allow_tier3` | boolean | `false` | 显式解锁 T3 自治 |
| `authorized_qq` | string | `''` | 被授权 QQ，逗号/空格/分号分隔；可放行 L1 |
| `t1_allowlist` | string | `send_message` | T1 档位 Agent 可用的动作，逗号分隔 |
| `l2_enabled` | boolean | `false` | L2 总开关；关闭时 L2 一律拒绝（不是进审批） |
| `auto_sync_group_card` | boolean | `true` | 启动后自动把各 QQ 群机器人群名片改成 `group_card_name`（做过一轮即记住；失败群不反复刷，避免机械 API 痕迹） |
| `group_card_name` | string | `BigRobot` | QQ 群名片名称 |
| `protocol` | select | `auto` | 聊天协议：`auto` 跟随当前机器人，或强制 onebot11 / telegram / discord / lark 等 18 种之一（仅影响本插件） |
| `approval_ttl_s` | integer | `300` | 审批单有效期（秒） |
| `max_audit_entries` | integer | `2000` | 审计只保留最近 N 条（链式哈希仍连续） |

**第一次用建议**：保持 `deployment_tier=1`、`l2_enabled=false`，先跑 `/actions catalog` 和 `/actions whoami` 看判定；
确认要放行 L2 再开 `l2_enabled`。

## 命令（`/actions`，管理员）

| 子命令 | 别名 | 作用 |
|---|---|---|
| `/actions` / `status` | `s` | 风控状态：动作数、档位、L2 开关、被授权 QQ、白名单、待审批/审计条数 |
| `/actions catalog` | `list` / `ls` | 列出 31 个动作与风险等级 |
| `/actions pending` | `p` | 列出待审批单（ID / 动作 / 风险 / 摘要 / 过期时间） |
| `/actions show <ID>` | `detail` / `info` / `get` | 查看单条审批详情：状态、脱敏参数、处理人/原因/结果、关联审计事件；到期会刷新为过期 |
| `/actions approve <ID>` | `a` | 批准并一次性执行 |
| `/actions deny <ID> [原因]` | `d` | 拒绝 |
| `/actions clear [原因]` | `denyall` / `cancel` | 一键拒绝全部待审批动作（过期的记为过期） |
| `/actions audit [条数 \| --verify \| --root]` | `log` | 查看审计尾部 / 校验哈希链 / 输出可外部比对的 Merkle 指纹 |
| `/actions run <动作名> [JSON 参数]` | `r` | 以管理员身份手动走一遍风控执行 |
| `/actions sync-cards [名字]` | `cards` / `group-cards` | 通过 OneBot v11 平台 API 给所有群重设机器人群名片（新加群后可用；其他协议自动跳过） |
| `/actions protocol [auto\|协议名\|reset]` | `proto` / `协议` | 查看并切换本插件运行时协议（持久化，`reset` 回到配置值） |
| `/actions whoami` | `id` | 查看当前触发者在本风控里的身份与权限 |

## 数据

插件存储键 `bigrobot_actions_state_v1`：`{version:1, approvals, audit}`（策略不落盘，始终以插件配置为准）；`bigrobot_actions_card_sync_v1` 存最近一次群名片同步结果，`bigrobot_actions_protocol_v1` 存运行时协议覆盖值。
`export_state/import_state` 可用于备份迁移；`import_state` 会跳过非对象/缺少动作或编号的脏审批记录，把未知状态标为失败、把非法参数/风险等级/过期时间归一到安全默认值，并按 `max_approvals` 裁剪，损坏的存储不会让 `/actions pending`、详情或批准流程崩溃；`AuditChain.export_document()` 额外带 `merkle_root` 与 `count`，可交给 `verify_export_document()` 离线复核，也可直接用自带脚本离线校验：`python3 scripts/verify_audit_export.py export.json`（或从标准输入 `-` 读取，退出码 0/1/2）。

## 测试

```bash
python -m pytest tests -q   # 90 passed
lbp build
```

覆盖：注册表 31 动作与参数清洗（含 NUL 清理）、策略判定矩阵、审批生命周期与篡改检测、批量拒绝、单条审批详情、哈希链校验（结构连续性 + Merkle 根/包含证明 + 离线导出及 CLI 校验）、审计脱敏、
执行器（local/adapter/raw/send，多协议拦截 OneBot 专有动作）、畸形导入状态清洗、插件配置、工具调用、命令、协议目录与运行时切换。

## 已知边界

- 依赖 `call_platform_api` 的 aiocqhttp 适配器；换到不支持的平台适配器时 raw 动作会失败并记审计。
- 审计存插件 KV，容量受 `max_audit_entries` 限制；需要长期归档请从 KV 导出。
- 审批命令只在聊天里由管理员处理，没有 Web 管理页。
- 审计链与 Merkle 指纹都存本地插件 KV：能发现「改记录 / 删中间 / 尾删 / 没锚点的前缀删除」，但拥有 KV 写权限的人可以整条重算；要防这类改造，请把 `/actions audit --root` 的指纹定期抄到外部。

## 更新记录

- **0.0.18**：新增 `protocols.py` 多协议目录（LangBot 18 种内置适配器，兼容 `onebot-v11` / `aiocqhttp` 及 `-eba` / `-omni` 名称）；`protocol` 配置与 `/actions protocol` 运行时切换；群名片同步在非 OneBot 协议下返回 skipped 且只记录一次不再反复尝试，显式 `onebot11` 可驱动自定义 OneBot 桥接；OneBot 专有动作在其他协议下直接给出可读错误；新增 `test_protocols.py`，测试 83 → 91 passed。
- **0.0.17**：脱敏/去 NUL 统一把字典键 `str(k)` 归一（非字符串键不再让审计 canonical JSON 抛 `TypeError`）；`import_state` 按白名单重建审批记录并清洗全部字段（截断 dropped/字符串、拒绝 bool/非有限过期时间、params 键转字符串），异常 `created_at` 不再让 `pending()` 排序崩溃；`approve()` 外层捕获执行器异常并把审批置 `failed`，不再卡在 `executing`；审批人校验拒绝带 `origin` 的 `admin@qq:123` 冒充；群名片同步对超长/Unicode 数字 ID 保留字符串不再 `int()` 崩溃；新增 6 项加固单测，测试 77 → 83 passed。
- **0.0.16**：`persist()` 去掉从未生效的 `force` 参数（调用方全部改为无条件直写，避免“看似可跳过落盘”的假接口）；测试 77 passed。
- **0.0.15**：`export_state()` 改为逐条拷贝，外部修改导出文档不再污染内存审计链；离线校验对畸形 `count`/`next_id`/记录 id 返回失败而非抛异常；群名片同步状态被写脏（`at`/`ok`/`failed` 非数字、`failures` 非列表）时自动同步与状态输出仍正常（测试 77 passed）。
