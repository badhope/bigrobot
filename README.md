![BigRobot logo](brand/bigrobot-logo-96.png)

# BigRobot

**Signal Desk · 面向群聊场景的开源 AI Agent 安全运行平台**

[简体中文](README.md) | [English](README.en.md)

![runtime](docs/badges/runtime.svg) ![plugins](docs/badges/plugins.svg) ![pytest](docs/badges/tests.svg) ![license](docs/badges/license.svg)

群聊消息先过护栏，再进人设与记忆，最后经质量闸门和表情系统发出。BigRobot 把这条链路做成 7 个 LangBot 插件，配一套 Signal Desk 控制台与 Windows / Android 壳客户端。

## 架构总览

![BigRobot 群聊 Agent 安全运行架构](docs/diagrams/architecture.png)

**入站 → 护栏 → 上下文 → 推理 → 质量 → 护栏 → 发送**：`guard` 守两端，`persona` / `relations` 管上下文与质量，`emotes` 负责发送；`actions`、`webguard`、`tools` 按需调用。

## 消息链路

![BigRobot 一条群消息的旅程](docs/diagrams/pipeline.png)

## 安全边界

![BigRobot 四道安全边界](docs/diagrams/security.png)

## 界面预览

| Signal Desk · 亮色 | Signal Desk · 暗色 |
| --- | --- |
| ![Signal Desk 主题亮色](docs/screenshots/theme-light.png) | ![Signal Desk 主题暗色](docs/screenshots/theme-dark.png) |

| 移动端布局 | 桌面客户端连接页 |
| --- | --- |
| ![Signal Desk 移动端](docs/screenshots/theme-mobile.png) | ![BigRobot 桌面客户端连接页](docs/screenshots/client-setup.png) |

控制台模板在 `frontend-theme/`（`sd-` 类名、亮/暗 token、占位品牌 `DEMO CONSOLE`）；桌面端（Electron）与 Android 端（原生 WebView）是通用壳客户端，只加载远程控制台，不内置账号、Bot 逻辑或业务数据。截图均为占位演示数据。

## 插件

| 插件 | 作用 |
| --- | --- |
| [`bigrobot-persona/`](bigrobot-persona/) | **角色人设与质量闸门**：角色卡注入、识图、质量规则与 1–3 轮重写/重生成、评测 harness |
| [`bigrobot-guard/`](bigrobot-guard/) | **群聊护栏**：防刷/忙碌锁、注入与敏感输入、输出泄露与 PII 脱敏、拟人节流、循环护栏 |
| [`bigrobot-emotes/`](bigrobot-emotes/) | **表情与梗图**：QQ 表情、表情包库与 `[表情包:关键词]`、拟人分段发送；18 种协议自动切换（非 OneBot 转 emoji） |
| [`bigrobot-relations/`](bigrobot-relations/) | **群友印象**：认人/外号/备注、相似印象合并与关键词召回、最近群聊背景、按需拉历史（非 OneBot 本地回退） |
| [`bigrobot-actions/`](bigrobot-actions/) | **动作风控**：风险分级、人工审批、哈希链审计与离线导出校验；多协议动作校验与群名片同步 |
| [`bigrobot-tools/`](bigrobot-tools/) | **日常工具**：当前时间、天气、计算、单位换算 |
| [`bigrobot-webguard/`](bigrobot-webguard/) | **安全抓取**：SSRF 防护（固定公网 IP 防 DNS rebinding）、网页/文本/PDF/Word 读取与搜索 |

配置解析独立在各插件 `bigrobot_*_core/config.py`，默认值与 `manifest.yaml` 有单测对齐；逐项配置见各插件 README。

**多协议**：`actions` / `emotes` / `relations` 支持 LangBot 内置的 18 种聊天协议，默认 `protocol: auto` 跟随当前机器人自动切换；也可在插件配置或 `/actions protocol`、`/emote protocol`、`/印象 协议` 里手动切换，详见 [`docs/protocols.md`](docs/protocols.md)。

## 快速开始

```bash
# 每个插件各自测试、打包，然后在 LangBot 中安装生成的 .lbpkg
cd bigrobot-persona && python -m pytest tests -q && lbp build
cd ../bigrobot-guard && python -m pytest tests -q && lbp build
# 其余插件同理
```

- 运行时：[LangBot](https://github.com/langbot-app/LangBot) 4.12+（插件依赖 `langbot_plugin` SDK）。
- 默认角色：`demo`（小满）仅作演示；内置 21 张中性角色卡，其中 5 张为 `{{slot}}` 占位模板。新增角色放到 `bigrobot_persona_core/data/characters/<id>.json` 并设置 `default_persona`。
- 私有内容：角色话术、真实账号和部署配置放在自己的私有 overlay 或私有构建目录，不要提交到本仓库。

## 客户端

`clients/` 提供两套与部署解耦的通用壳（v1.2.5）：

- **Windows 桌面（`clients/desktop/`）**：Electron 单文件便携版，命名环境档案与配置导入导出、`/healthz` 诊断、离线恢复页、系统托盘、健康监控退避、静默启动、窗口状态保存与便携 exe 打包。
- **Android（`clients/android/`）**：零依赖原生 WebView 壳，最近地址、文件上传、JS 原生对话框、DownloadManager 与 `blob:` 导出、断网重连、渲染进程崩溃重建、分享/复制/关于菜单与自签名 APK 构建。
- 两端带单元测试，详见 [`clients/README.md`](clients/README.md)。

## 开发与验证

| 范围 | 最新结果（2027-01-02） |
| --- | --- |
| 插件 | 7 个插件：`pytest` **564 passed**（persona 95 / guard 115 / actions 91 / emotes 71 / relations 79 / webguard 96 / tools 17）；`ruff`、`lbp build` 全部通过 |
| 桌面端 | `node --test` **18 passed**；`node --check` 通过 |
| Android | `ShellUtilsTest` **71 checks passed**（ECJ）；无 Android SDK，APK 未构建 |
| 视觉 | Signal Desk 亮/暗主题、桌面设置页无头截图自查通过 |

## 文档与镜像

- 文档：[English README](README.en.md) · [更新记录](CHANGELOG.md) · [多协议](docs/protocols.md) · [控制台主题](frontend-theme/README.md) · [客户端](clients/README.md)
- 插件：[persona](bigrobot-persona/README.md) · [guard](bigrobot-guard/README.md) · [emotes](bigrobot-emotes/README.md) · [relations](bigrobot-relations/README.md) · [actions](bigrobot-actions/README.md) · [tools](bigrobot-tools/README.md) · [webguard](bigrobot-webguard/README.md)
- 品牌：logo 源文件与 favicon 在 [`brand/`](brand/)；墨黑 `#14171B`、暖纸 `#F2F0EA`、信号橙 `#EE5A2A`、深青 `#2A8F7A`，标题宋体、标签等宽字体。
- 镜像：[GitHub](https://github.com/badhope/bigrobot) · [Gitee](https://gitee.com/badhope/bigrobot) · [GitCode](https://gitcode.com/badhope/bigrobot)

> 公开仓库不含真实 QQ 号、群号、手机号、邮箱、IP、API Key、Token、密码或群聊记录；测试与截图均使用占位值。完整清理与更新历史见 [`CHANGELOG.md`](CHANGELOG.md)。
