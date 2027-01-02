# BigRobot Emotes — LangBot 表情 / 梗图 / 拟人分段插件

从 BigRobot（`badhope/bigrobot`）的 `gateway/humanize.py` 与表情/梗图库逻辑移植而来的 LangBot 插件
（v0.0.15，插件名 `badhope/bigrobot-emotes`）。

三件事：

1. **表情净化**：把模型写的 `[表情:得意]`、emoji、markdown 统一转换成 QQ 原生表情组件或纯文本，不把标记原文/CQ 码发出去；支持 LangBot 18 种协议，非 OneBot 协议自动把 73 个 QQ 表情转成 Unicode emoji（`protocol: auto` 跟随当前机器人，或配置 / `/emote protocol` 切换）。
2. **梗图收藏库**：`[表情包:关键词]` 按「原词 > 同义词 > 标签」从收藏库挑一张真图；没命中只删标记、不随机发图。
   素材库默认为空，通过 `/emote add` 或 `emote_dir` 自行维护。
3. **拟人分段**：长回复按句子拆成最多 N 条，首条由 LangBot 正常发送，剩余气泡按间隔补发；插件卸载/停用时取消未发完的任务。

要求 LangBot ≥ 4.12.0，只申请 `storage.plugin` 权限保存收藏库状态；无第三方依赖。

## 安装

- **WebUI**：上传 `dist/badhope-bigrobot-emotes-0.0.15.lbpkg` 或在插件市场安装。
- **开发目录**：把整个 `bigrobot-emotes/` 放进 LangBot 的 `plugins/` 目录后重启。
- **本地打包**：`lbp build` → `dist/badhope-bigrobot-emotes-0.0.15.lbpkg`。

## 配置

配置解析在 `bigrobot_emotes_core/config.py`（纯逻辑，带类型容错和范围钳制），默认值与 `manifest.yaml` 保持一致：

| 配置 | 默认 | 说明 |
|---|---|---|
| `render_enabled` | 开 | 渲染开关：`[表情:名]`/emoji → QQ 表情、markdown 净化 |
| `prompt_hint_enabled` | 开 | 是否在 PromptPreProcessing 注入表情/梗图用法提示 |
| `tool_enabled` | 开 | 是否注册 LLM 表情检索工具 `search_emotes` |
| `split_enabled` | 开 | 拟人分段开关 |
| `split_max_chars` | `90` | 每段最大字数（20–500） |
| `split_max_parts` | `3` | 最多拆成几条（1–5），超出并入最后一条不丢内容 |
| `split_interval_s` | `1.2` | 气泡间隔秒数（0–10） |
| `auto_laugh_enabled` | 开 | 闲聊自动补一张捧腹大笑表情包 |
| `auto_laugh_prob` | `0.28` | 自动配图概率（0–1）；回复带笑点词临时 +0.13（上限 0.98），技术/医疗/求助类跳过 |
| `emote_dir` | 空 | 本地素材目录；相对路径依赖此目录，未配置时只能用绝对路径/URL |
| `max_emotes` | `120` | 收藏库容量（1–300） |
| `protocol` | `auto` | 聊天协议：`auto` 跟随当前机器人；OneBot v11 发原生表情，其他协议自动转 emoji，可强制指定 18 种之一 |

## 命令

| 命令 | 别名 | 说明 |
|---|---|---|
| `/emote` / `/emote status` | `s` | 查看开关、分段参数、收藏库统计与运行计数 |
| `/emote list [条数]` | `ls` | 按序号列出收藏库条目 |
| `/emote search <关键词>` | `find` | 检索收藏库（模型工具 `search_emotes` 同源逻辑） |
| `/emote add <关键词> <URL或本地路径>` | `a` | 添加一条可发送图片并打标签 |
| `/emote del <序号>` | `delete` / `rm` | 删除指定序号收藏 |
| `/emote test <关键词>` | `t` | 预演某个关键词会命中哪张图（不实际发送） |
| `/emote reload` | — | 丢弃内存缓存，从插件存储重新读取 |
| `/emote protocol [auto\|协议名\|reset]` | `proto` / `协议` | 查看并切换本插件运行时协议（持久化，`reset` 回到配置值） |

## 边界与行为

- 收藏库只保存**可发送图片条目**（`image`）：状态版本 v2；加载旧状态时自动丢弃非图片条目，不再保留不可发送的历史类型。
- 本地素材在发送时读成 base64（单张 ≤ 512KB），不依赖 NapCat 访问同一路径；素材目录为空时相对路径不可读并明确提示。
- 梗图未命中、图片读不到或格式不支持时只删标记/丢弃图片，绝不随机甩图；技术、医疗、求助类正经回复不自动配图。
- 分段只补发后续气泡，不重发首条；插件停用/卸载/升级时 `on_installation_revoked` 会取消未完成任务。
- 单测覆盖表达式渲染、梗图库匹配/同义词、自动配图概率边界、分段补发、生命周期清理与多协议表情降级（非 OneBot 转 emoji、auto 按机器人适配器识别）。

## 开发与验证

```bash
cd bigrobot-emotes
python3 -m pytest tests -q   # 71 passed
ruff check --select F,E9,B .
lbp build
```

目录结构：

```
bigrobot-emotes/
├── manifest.yaml
├── main.py
├── bigrobot_emotes_core/
│   ├── config.py      # 配置解析与默认值
│   ├── emote_lib.py   # 收藏库、同义词、检索与 CQ 图片生成
│   ├── faces.py       # QQ 表情表与表达式净化
│   └── chain.py       # 消息链渲染与拟人分段
├── components/
│   ├── commands/emote.py
│   └── event_listener/default.py
├── assets/icon.svg
└── tests/
```

## 更新记录

- **0.0.15**：新增 `protocols.py` 多协议目录与 `protocol` 配置 / `/emote protocol` 运行时切换；非 OneBot 协议（Telegram / Discord / 飞书等）自动把 73 个 QQ 表情降级为 Unicode emoji 文本，图片仍发 Image 组件；提示词随协议调整；新增 `test_protocols.py`，测试 64 → 71 passed。
- **0.0.14**：新增 `_safe_image_data` 校验：URL 拒绝方括号/引号/反斜杠/尖括号/空白/控制字符，`base64://` 要求非空且匹配 base64 字符（支持 `data:image/...;base64,` 前缀），本地路径拒绝控制字符/引号/尖括号/方括号，非 base64 `data:` URI 不再当本地路径放行；`add()`、`__init__()`/load 与 `to_cq_image()` 全链路防 CQ 码注入；`tags` 键值截断、`load_state` 统计拒绝 bool/负数；新增 3 项加固单测，测试 61 → 64 passed。
- **0.0.13**：`persist()` 去掉未生效的 `force` 参数并同步命令调用，清理假接口；测试 61 passed。
- **0.0.12**：收藏库加载对 `ts` 非法/非有限数值回退 0，超过 `max_emotes` 的旧条目在加载与配置同步时裁剪，坏状态不再拖垮插件（测试 61 passed）。
- **0.0.11**：配置解析抽取到 `bigrobot_emotes_core/config.py`（修正布尔/NaN 等异常输入），清理部署专用梗图提示词与同义词，README 对齐当前命令与默认值。
- 0.0.10：实现 `on_installation_revoked`，插件停用/卸载/升级时取消未发完的分段气泡任务，避免卸载后继续发消息。
- 0.0.9：移除旧版表情索引导入与不可发送的历史兼容分支，收藏库统一为图片条目。
