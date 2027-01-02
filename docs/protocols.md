# 多协议适配与切换

BigRobot 的插件跑在 [LangBot](https://github.com/langbot-app/LangBot) 4.12+ 上，**连接层协议由 LangBot 适配器负责**。BigRobot 这一层做的是：识别当前机器人是什么协议，把原本写死 OneBot v11 的能力按协议自动降级或切换，让同一套插件可以直接用在 Telegram、Discord、飞书、QQ 官方机器人等平台上。

## 支持范围

`actions` / `emotes` / `relations` 三个插件内置同一份 `protocols.py`，覆盖 LangBot 内置的 **18 种适配器**（含 `-eba` / `-omni` 新旧名称）：

| 协议 key | LangBot 适配器 | 说明 |
| --- | --- | --- |
| `onebot11` | `onebot-v11`、`aiocqhttp` 及其 `-eba` / `-omni` | OneBot v11 / QQ：唯一支持原生 QQ 小黄脸、群名片同步与 NapCat 平台历史 |
| `qqofficial` | `qqofficial` | QQ 官方机器人 |
| `telegram` | `telegram` | Telegram |
| `discord` | `discord` | Discord |
| `lark` | `lark` | 飞书 / Lark |
| `dingtalk` | `dingtalk` | 钉钉 |
| `slack` | `slack` | Slack |
| `kook` | `kook` | KOOK |
| `wecom` | `wecom` | 企业微信 |
| `wecombot` | `wecombot` | 企业微信机器人 |
| `wecomcs` | `wecomcs` | 企业微信客服 |
| `officialaccount` | `officialaccount` | 微信公众号 |
| `line` | `line` | LINE |
| `whatsapp` | `whatsapp` | WhatsApp |
| `zalo` | `zalo` | Zalo |
| `http_bot` | `http_bot` | HTTP 通用接入 |
| `websocket` | `websocket` | WebSocket 聊天 |
| `web_page_bot` | `web_page_bot` | 网页嵌入机器人 |

`persona` / `guard` / `tools` / `webguard` 全部通过 LangBot 的事件对象与统一平台 API 工作，没有单协议写死代码，天然跟随当前机器人协议。

## 三种切换方式

1. **自动（推荐，默认 `auto`）**：在 LangBot 控制台启用哪个协议的机器人，插件就按哪个协议处理当前事件；同一个 LangBot 里同时挂 OneBot + Telegram 机器人时也能按机器人分别识别，不需要改 BigRobot 配置。
2. **插件配置**：`bigrobot-actions`、`bigrobot-emotes`、`bigrobot-relations` 的配置页都有「聊天协议 / Chat protocol」下拉框（`protocol`，默认 `auto`，可选上表 18 种）。设为非 `auto` 会强制该插件按指定协议处理，适合自定义适配器名不在这 18 种里的情况。
3. **管理员命令（运行时即时生效并持久化）**：
   - `/actions protocol` 查看，`/actions protocol telegram` 切换，`/actions protocol reset` 清除覆盖；
   - `/emote protocol ...`、`/印象 协议 ...` 用法相同。
   - `reset` 回到插件配置值；覆盖值只影响对应插件，不影响其他插件。

## 各插件按协议的行为

| 能力 | OneBot v11 | 其他协议 | 自定义/未知适配器 |
| --- | --- | --- | --- |
| `actions` 通用动作（发送、撤回、群列表等） | 按适配器能力执行 | 按适配器能力执行 | 按适配器能力执行 |
| `actions` OneBot 专有动作（透传 `call_platform_api`） | 允许 | 直接返回可读错误，不把 OneBot 动作名丢给适配器 | `auto` 下沿用旧行为；强制 `onebot11` 允许 |
| `actions` 群名片同步 | 用 `get_login_info` / `get_group_list` / `set_group_card` 批量设置 | 自动跳过并记录结果（只尝试一次，不反复重试） | 配置 `protocol: onebot11` 可把自定义 OneBot 桥接当 OneBot 用 |
| `emotes` 表情渲染 | 发送原生 `Face` 组件 | 73 个 QQ 表情全部转为 Unicode emoji 文本，图片仍发 `Image` 组件 | `auto` 且拿不到机器人信息时保留旧的原生 `Face` 行为 |
| `emotes` 提示词 | 提示模型发 QQ 小黄脸 | 提示模型当前协议会自动转 emoji | 同左 |
| `relations` 按需拉取群聊历史 | 走本机 NapCat OneBot HTTP 历史 | 自动回退到本插件本地记录的最近群聊（最多 30 条，非数字群 ID 也可用） | `auto` 下沿用 OneBot HTTP；显式选非 OneBot 协议走本地回退 |

> 平台历史接口在 LangBot 各适配器里并不统一，BigRobot 不绕过 LangBot 去保存平台账号凭据；非 OneBot 协议下用 `relations` 自己已记录的短摘要做回退，避免功能直接报错。

## 自定义适配器

- 如果自定义适配器说的是 OneBot v11：把对应插件的 `protocol` 设为 `onebot11`，`actions` 会按 OneBot 兼容方式选机器人、允许透传动作与群名片同步。
- 如果自定义适配器是其他协议：`auto` 拿不到已知适配器名时会保守沿用旧行为；建议在插件配置里直接选最接近的协议（例如 `telegram`），让 `emotes` 走 emoji 回退、`relations` 走本地历史回退。
- LangBot 新增 Satori / OneBot v12 等适配器时，只需在 `protocols.py` 的 `PROTOCOL_SPECS` 里补一条 `ProtocolSpec` 并同步到三个插件（测试会校验三份文件完全一致且 73 个表情映射无漏项）。

## 验证

```bash
cd bigrobot-actions && python -m pytest tests/test_protocols.py -q
cd bigrobot-emotes && python -m pytest tests/test_protocols.py -q
cd bigrobot-relations && python -m pytest tests/test_protocols.py -q
```

测试覆盖：协议别名与新旧适配器名、自动/强制模式、跨协议表情 emoji 降级、非 OneBot 群名片跳过只记录一次、非 OneBot 历史本地回退、OneBot 专有动作拦截、三个管理员切换命令与持久化。
