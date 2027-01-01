<img src="brand/bigrobot-logo-256.png" width="88" height="88" alt="BigRobot logo" />

# BigRobot

**Signal Desk · 面向群聊场景的开源 AI Agent 安全运行平台**

[简体中文](README.md) | [English](README.en.md)

**快速跳转：** [界面预览](#界面预览) · [插件](#插件) · [快速开始](#快速开始) · [控制台主题模板](#控制台主题模板) · [壳客户端](#壳客户端) · [品牌与视觉](#品牌与视觉) · [安全与隐私约定](#安全与隐私约定) · [目录结构](#目录结构) · [开发与验证](#开发与验证) · [文档](#文档)

BigRobot 是一个面向群聊场景的开源 AI Agent 安全运行平台。它以 [LangBot](https://github.com/langbot-app/LangBot) 4.12+ 为底座，把插件化运行框架、群聊安全护栏、人设与记忆、风险动作审计、Signal Desk 控制台和 Windows / Android 客户端收在同一套体系里。公开仓库提供 7 个通用能力插件、21 张中性角色卡（默认示例角色 `demo` 小满，另含 5 张经典文学讽刺占位角色）、通用控制台视觉模板和通用客户端壳，**不包含任何具体运营角色的私有内容、真实账号、群号、个人偏好或部署密钥**。

> 具体角色（人设、话术库、立场策略、表情包素材等）属于部署侧私有内容：请放在自己的私有 overlay 或私有构建目录里，不要提交到本仓库及其历史。

## 界面预览

下面的截图来自 `frontend-theme/preview.html` 的通用占位模板（`DEMO CONSOLE` + 演示数据），以及 `clients/desktop/setup.html` 的通用连接页；不包含真实部署地址、账号、角色内容或业务数据。

| 亮色主题 | 暗色主题 |
| --- | --- |
| ![Signal Desk 主题亮色](docs/screenshots/theme-light.png) | ![Signal Desk 主题暗色](docs/screenshots/theme-dark.png) |

| 移动端布局 | 桌面客户端连接页 |
| --- | --- |
| ![Signal Desk 移动端](docs/screenshots/theme-mobile.png) | ![BigRobot 桌面客户端连接页](docs/screenshots/client-setup.png) |

## 插件

| 插件 | 目录 | 作用 |
| --- | --- | --- |
| 角色人设与质量闸门 | `bigrobot-persona/` | 角色卡注入、识图、回复质量规则、角色守卫、可选 LLM 重写/重生成（`gate_max_rounds` 1-3 轮）、评测 harness |
| 群聊护栏 | `bigrobot-guard/` | 入口防刷/忙碌锁、提示词注入与敏感输入护栏（归一化/隐藏字符/上下文膨胀）、输出泄露与 PII 脱敏拦截、同群串行拟人节流、循环护栏 |
| 表情与梗图 | `bigrobot-emotes/` | QQ 表情渲染、可配置表情包库与 `[表情包:关键词]` 标记、拟人分段发送 |
| 群友印象 | `bigrobot-relations/` | 认人/外号/备注记忆、相似印象合并与关键词召回（`/印象 搜`、`recall_memory` 工具）、最近群聊背景、按需拉取历史（`onebot_config_dir`） |
| 动作风控 | `bigrobot-actions/` | 动作风险分级、审批（`/actions show` 单条详情）、哈希链审计与离线导出校验脚本、群名片同步（可选） |
| 日常工具 | `bigrobot-tools/` | 当前时间、天气、计算、单位换算 |
| 安全抓取 | `bigrobot-webguard/` | SSRF 防护（抓取与搜索均固定公网 IP 防 DNS rebinding）下的网页/文本/PDF/Word 读取（Markdown 结构输出）与联网搜索 |
| 控制台主题模板 | `frontend-theme/` | 可复用的 Signal Desk 控制台视觉系统（亮/暗 token + 静态演示页），不含真实品牌与数据 |

各插件的详细配置见对应目录下的 `README.md`。7 个插件的配置解析都独立在各自 `bigrobot_*_core/config.py`，默认值与 `manifest.yaml` 有单元测试对齐。

## 快速开始

```bash
# 每个插件目录下自行构建与测试
cd bigrobot-persona && python -m pytest tests -q && lbp build
cd ../bigrobot-guard && python -m pytest tests -q && lbp build
# ... 其余插件同理

# 在 LangBot 中安装对应 .lbpkg，按各插件 README 填配置
```

- 需要 LangBot 4.12+（插件依赖 `langbot_plugin` SDK）。
- 内置角色卡 21 张，其中 5 张文学讽刺占位角色使用 `{{slot}}` 槽位模板（公开默认不含任何真实品牌、地区、国家或人物），部署时通过 `persona_slot_overrides` 或私有 overlay 替换槽位。
- 默认示例角色 `demo`（小满）只用于演示框架；换成自己的角色时新增 `bigrobot_persona_core/data/characters/<id>.json` 并设置 `default_persona`。
- 需要自定义策略/内容时，建议维护一份私有 overlay：在私有构建目录里覆盖角色卡或插件源码后打包，只把通用修复提交回本仓库。

## 控制台主题模板

`frontend-theme/` 提供一套与业务无关的通用控制台视觉模板：`theme.css` 定义亮/暗双主题 token 与组件样式，`preview.html` 是可直接打开的占位数据演示页。使用 `sd-` 类名前缀，默认品牌为 `DEMO CONSOLE`，接入自己的界面时替换占位名称与数据即可。说明见 [`frontend-theme/README.md`](frontend-theme/README.md)。

## 壳客户端

`clients/` 提供两套与具体部署解耦的通用客户端壳（v1.2.5）：

- **桌面端（`clients/desktop/`）**：Electron 单文件便携版，支持命名环境档案与配置导入导出、`/healthz` 连接诊断、离线恢复页、系统托盘、后台健康监控指数退避与通知、启动静默到托盘、下载通知、窗口状态保存与便携 exe 打包。
- **Android 端（`clients/android/`）**：零依赖原生 WebView 壳，支持最近地址、文件上传选择器、JS 原生对话框、DownloadManager 与 `blob:` 导出下载、网络恢复自动重连、渲染进程崩溃重建、⋮ 分享/复制/关于菜单、自适应图标与自签名 APK 构建。
- 两端均带可运行的单元测试。客户端只加载远程控制台，不内置账号密码、机器人逻辑或业务数据；签名证书与真实部署配置不入库。详细说明见 [`clients/README.md`](clients/README.md)。

## 品牌与视觉

BigRobot 的视觉基调是 **Signal Desk**：墨黑（`#14171B`）、暖纸（`#F2F0EA`）、信号橙（`#EE5A2A`）、深青（`#2A8F7A`）。标题用宋体，标签用等宽字体，界面像一张实时运行的信号台；logo 是深色圆角方块里的「团」字几何标记。

- Logo 文件：[`brand/bigrobot-logo.png`](brand/bigrobot-logo.png)（512px）、[`brand/bigrobot-logo-256.png`](brand/bigrobot-logo-256.png)、[`brand/bigrobot-logo.svg`](brand/bigrobot-logo.svg)、[`brand/bigrobot-logo.webp`](brand/bigrobot-logo.webp)、[`brand/bigrobot-favicon.ico`](brand/bigrobot-favicon.ico)
- 主题文件：[`frontend-theme/theme.css`](frontend-theme/theme.css)、[`frontend-theme/preview.html`](frontend-theme/preview.html)

## 安全与隐私约定

- 公开仓库不包含真实 QQ 号、群号、手机号、邮箱、IP、API Key、Token、密码或具体群聊记录；示例与测试统一使用占位值。
- 具体争议性角色内容、业务话术和真实部署配置只保存在本地私有目录或私有加密备份中，不进入公开仓库与提交历史。
- 提交前自查：不要在角色卡、README、测试、截图或 commit message 中写入具体私有内容。
- 本项目为单提交干净历史，不保留旧项目、旧截图、旧构建包或旧分支历史；完整清理记录见 [`CHANGELOG.md`](CHANGELOG.md)。

## 目录结构

```text
bigrobot-persona/      角色卡 + 人设注入 + 输出质量闸门
bigrobot-guard/        群聊护栏 / 防刷 / 注入与泄露防护
bigrobot-emotes/       表情 / 梗图 / 分段发送
bigrobot-relations/    群友印象 / 最近群聊背景 / 历史工具
bigrobot-actions/      动作风控 / 审批 / 审计
bigrobot-tools/        日常工具
bigrobot-webguard/     安全抓取与搜索
frontend-theme/        通用控制台主题模板（Signal Desk，占位数据）
clients/               Windows 桌面端 / Android 壳客户端（通用模板）
brand/                 BigRobot logo 源文件与导出图
docs/screenshots/      README 中的通用模板截图
CHANGELOG.md           清理与更新记录
README.en.md           English README
```

## 开发与验证

最近一次本地验证（2027-01-01）：

- 7 个插件：`ruff`（F/E9/B）全部通过，`pytest` 共 543 项通过（persona 95 / guard 115 / actions 83 / emotes 64 / relations 73 / webguard 96 / tools 17）；`lbp build` 7 个 `.lbpkg` 全部构建成功。
- 控制台主题模板与桌面连接页：Headless Chromium 截图自查通过（亮/暗主题、桌面设置页 1280×982 无溢出）。
- 桌面端：`cd clients/desktop && node --test test/*.test.cjs` 18 项通过（lib 14 + 版本一致性 1 + 桥接契约 1 + IPC 调用方契约 1），`node --check main.cjs / lib.cjs / preload.cjs` 通过。
- Android：`ShellUtilsTest` 71 项 JVM 断言通过（ECJ 编译）；当前环境无 Android SDK，APK 未构建。

## 更新记录

- **2027-01-01**：第 19 轮深度检查：6 个插件与桌面/Android 全仓加固——actions（`import_state` 白名单清洗、审批执行异常兜底不卡 `executing`、审批人 origin 防冒充、脱敏非字符串键、超长群名片 ID）；guard（护栏统计即时落盘、循环护栏容量修复/静默参数清洗/导入脏标记、节流空会话清理、filter leak 局部标记）；persona（`load_state` 覆盖项与超大时间戳、图片 data URL、judge 分数、cap ids、槽位/角色卡字段）；relations（成员/群/最近群聊容量与白名单、最近群聊 off-by-one、`forget_member` 精准清 last_speaker、OneBot 主机校验与禁代理/禁重定向）；emotes（CQ 注入数据拦截、tag 截断、统计清洗）；webguard（抓取/搜索参数钳制与校验器异常兜底）；桌面端全部 IPC 仅限本地 setup 页面调用并补静态契约测试，`runHealthCheck` 用 `finally` 释放忙碌标记；Android 下载 Cookie 仅同源携带、探测禁自动重定向、清除会话后刷新页面；插件测试 486 → **543 passed**、桌面 16 → **18 passed**、Android 66 → **71 checks**；客户端 1.2.5（Android 125）；重新截图自查。
- **2026-12-31**：第 18 轮全量扫描与手写实现替换：`bandit` 16 条均为低危/误报、`vulture` 仅命中 SDK 回调参数；Android `ShellUtils.isHealthPayload` 手写 JSON 扫描器有多处非法 JSON 误放行，改用 `minimal-json` 严格解析并补 8 项断言（58 → **66 checks**）；桌面 `probeServer` 改用内置 `fetch` 流式限长，修复 `sameOrigin` 把 `file:/about:/data:` 不透明源判同源的问题；webguard `_decode` 改用 `charset-normalizer` 并补 BOM/meta charset（90 → 93）、`_verify_option` 与 tools 改用 `ssl.get_default_verify_paths()`（tools 15 → 17）；全量 **486 passed**、桌面 16 passed、客户端 1.2.4（Android 124）；重新截图自查。
- **2026-12-31**：第 17 轮客户端桥接安全加固：Android `blob:` 下载改为一次性随机令牌闭环（主进程生成 → 注入脚本携带 → `saveBase64`/`reportDownloadError` 常量时间校验并立即消费，页面加载/切换服务器/销毁时清空），阻断同页第三方 iframe 直接调用 JS 桥；新增 8 项 `ShellUtils` 令牌断言与 1 项桥接契约测试；客户端 1.2.3（Android 123）；Android 58 checks、桌面 16 passed；重新截图自查。
- **2026-12-31**：第 16 轮清理、去旧与模块化：修复客户端残留旧版本号（桌面 preload/设置页兜底、Android `MainActivity` User-Agent、`electron-smoke` 断言）并改为单一来源，新增版本一致性单测；删除 persona/guard/relations 未引用死代码与 actions/emotes 无效 `force` 参数；抽出 persona `media.py`、webguard `extractors.py`、桌面 `lib.cjs` 窗口/设置页纯函数；清理 Android 未用字符串与颜色资源；全量插件测试 476 → **481 passed**，桌面 12 → **15 passed**，Android `ShellUtilsTest` 50 checks；客户端 1.2.2（Android 122）；重新截图自查。
- **2026-12-31**：第 15 轮全项目深度审计：桌面端与 Android 客户端探测/同源/状态校验加固；5 个插件对持久化状态、导入导出与畸形配置全量清洗（actions 导出浅拷贝污染审计链、guard/relations/emotes 脏状态崩溃、persona 非有限数值等）；全量插件测试 467 → **476 passed**，桌面 10 → **12 passed**，Android `ShellUtilsTest` 31 → **50 checks passed**；客户端版本 1.2.1（Android 121）；重新无头截图自查。
- **2026-12-31**：收尾加固：webguard 多 IP 重试共享连接超时总预算并按剩余 IP 均分、搜索结果兼容 Atom `<feed>`（测试 85 → 88）；tools 天气/时间/单位输入校验收紧并补齐 4 个工具组件/命令/清单测试（8 → 15）；actions `import_state` 清洗畸形审批记录（75 → 76）；全量 456 → **467 passed**。
- **2026-12-31**：webguard `search_web` 接入 DNS 固定连接防 rebinding（Host/SNI 保留、多 IP 重试、逐跳重解析、非 RSS 与危险协议过滤）并补齐 4 项搜索测试；relations OneBot HTTP 地址解析支持 IPv6 方括号并跳过非法主机/越界端口（测试 451 → **456 passed**）。
- **2026-12-31**：全仓清理与配置模块化：7 个插件新增 `core/config.py`（类型容错、NaN/布尔防护、范围钳制，配置解析与宿主解耦）；修正 `emotes`/`webguard` manifest 默认值漂移；relations 移除旧 system 注入入口、隐藏配置与硬编码 NapCat 目录，新增 `onebot_config_dir`；清理 emotes 私有提示词/旧同义词、guard/persona/actions/relations 死代码；全部插件 README 对齐当前命令与默认值（测试 440 → **451 passed**）。
- **2026-12-30**：actions 新增 `/actions show <ID>` 审批详情与 `scripts/verify_audit_export.py` 离线校验脚本（测试 436 → 440 passed）。
- **2026-12-30**：完成 10 站借鉴学习与加固：persona 质量闸门多轮重写（`gate_max_rounds` 1-3）、Agent 上下文人设摘要；guard 归一化/隐藏字符/上下文膨胀/PII 护栏与同群串行节流；relations 相似印象合并与关键词召回（`/印象 搜`、`recall_memory`）；actions 审批人校验、批量拒绝、审计链结构校验与 Merkle 指纹/包含证明；emotes 冷却扩张；webguard DNS 固定连接防 rebinding、HTML/DOCX Markdown 结构输出；插件 `on_installation_revoked` 后台任务清理；桌面端开机自启动与 `Ctrl+W` 隐藏；7 个插件 `pytest` 374 → 436 passed，`lbp build` 全部通过。
- **2026-12-27**：项目定位统一为「面向群聊场景的开源 AI Agent 安全运行平台」；README 重做品牌头、目录跳转、中英文切换与通用模板界面预览；新增 `README.en.md` 与 `docs/screenshots/`。
- **2026-12-27**：壳客户端升级到 v1.2.0（命名环境档案、配置导入导出、健康监控退避、Android 下载与溢出菜单等）。
- **2026-12-27**：7 个插件与前端完成旧兼容和死代码清理，验证全部通过。
- 更早的记录与清理细节见 [`CHANGELOG.md`](CHANGELOG.md)。

## 文档

- [README.en.md](README.en.md)：English README
- [CHANGELOG.md](CHANGELOG.md)：清理与更新记录
- [frontend-theme/README.md](frontend-theme/README.md)：控制台主题模板说明
- [clients/README.md](clients/README.md)：桌面端与 Android 壳客户端说明
- 插件文档：[persona](bigrobot-persona/README.md) · [guard](bigrobot-guard/README.md) · [emotes](bigrobot-emotes/README.md) · [relations](bigrobot-relations/README.md) · [actions](bigrobot-actions/README.md) · [tools](bigrobot-tools/README.md) · [webguard](bigrobot-webguard/README.md)
- 仓库镜像：[GitHub](https://github.com/badhope/bigrobot) · [Gitee](https://gitee.com/badhope/bigrobot) · [GitCode](https://gitcode.com/badhope/bigrobot)