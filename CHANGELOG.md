# Changelog

BigRobot 的清理与更新记录。公开仓库采用干净单提交历史，旧项目、旧截图、旧构建包与旧分支不保留。

## 2027-01-02

### 多协议适配与自由切换（actions 0.0.18 / emotes 0.0.15 / relations 0.0.15）

- **统一协议目录**：`actions` / `emotes` / `relations` 各自内置同一份 `protocols.py`（测试校验三份文件逐字节一致），覆盖 LangBot 内置 **18 种适配器**（OneBot v11/aiocqhttp、QQ 官方、Telegram、Discord、飞书/Lark、钉钉、Slack、KOOK、企业微信/机器人/客服、微信公众号、LINE、WhatsApp、Zalo、HTTP 机器人、WebSocket、网页嵌入机器人），兼容新旧 `-eba` / `-omni` 适配器名；`auto` 默认按当前机器人自动识别。
- **三种切换方式**：LangBot 控制台切换机器人协议（`auto` 自动跟随，支持多机器人分别识别）；三个插件新增「聊天协议」下拉配置 `protocol`（默认 `auto`）；管理员命令 `/actions protocol`、`/emote protocol`、`/印象 协议`（`auto|协议名|reset`，覆盖值持久化到插件存储）。
- **actions**：OneBot 专有透传动作在非 OneBot 协议下直接返回可读错误，不再把 OneBot 动作名丢给适配器；群名片同步识别 `onebot-v11` / `aiocqhttp` 及其 `-eba` / `-omni` 名称，非 OneBot 协议返回 skipped 且只记录一次不反复重试，显式 `onebot11` 可驱动自定义 OneBot 桥接；`/actions protocol` 可查看 18 种协议能力矩阵。新增 8 项测试，83 → **91 passed**。
- **emotes**：新增 73 个 QQ 表情的完整 Unicode emoji 回退表；非 OneBot 协议自动把 `Face` 降级为 emoji 文本（图片仍发 `Image` 组件），提示词与状态随协议调整；`/emote protocol` 可切换。新增 7 项测试，64 → **71 passed**。
- **relations**：OneBot v11 继续走 NapCat HTTP 平台历史；其他协议自动回退到本插件本地记录的最近群聊（最多 30 条、支持任意字符串群 ID，不再强制纯数字群号）；`/印象 协议` 可切换，状态文本显示当前协议。新增 6 项测试，73 → **79 passed**。
- **文档与验证**：新增 [`docs/protocols.md`](docs/protocols.md)（协议表、切换方式、各插件按协议行为矩阵、自定义适配器说明）；中英文 README 与架构图入口改为多协议说明、、测试徽章（543 → 564 passed）、三个插件 README 与版本同步；7 插件 `pytest` **564 passed**，`ruff F/E9/B` 全过。

## 2027-01-01

### README 视觉化改版（小 logo / 架构图 / 徽章 / 精简文字）

- 顶部改用独立的 96×96 `brand/bigrobot-logo-96.png` 纯 Markdown 图片，不再依赖宽高属性，在 GitHub / Gitee / GitCode 与移动端都稳定显示为小 logo，而不是整张大图；新增 4 枚本地 SVG 徽章（LangBot 4.12+ / 7 plugins / pytest 543 passed / Apache-2.0）。
- 新增 `docs/diagrams/` 三套中英文图表（`architecture` 架构总览、`pipeline` 群消息链路、`security` 四道安全边界与客户端边界，各 1120px 逻辑宽 @1.5x PNG），用 Signal Desk 配色与宋体/等宽字体统一视觉。
- 中英文 README 改为图优先结构：架构/链路/安全/界面截图在前，插件、客户端、验证结果压缩为短表与代码块；长更新记录移出 README，仅保留在 CHANGELOG。

### 第 19 轮：深度检查与全面加固（插件状态/审批/安全链路 + 客户端 IPC/下载/Cookie）

- **actions 0.0.16 → 0.0.17**：脱敏与去 NUL 的字典键统一 `str(k)`，非字符串键不再让审计 canonical JSON 抛 `TypeError`；`import_state` 改为白名单重建审批单并清洗全部字段（字符串截断、`dropped` 最多 50 项、`risk` 只收 0/1/2、`expires_at` 拒绝 bool/非有限/负数、`params` 经 `to_jsonable`+去 NUL），异常 `created_at` 不再让 `pending()` 排序崩溃；`approve()` 外层捕获 `_execute` 异常并落 `action.failed` 审计、置 `failed`、落盘，不再把审批卡死在 `executing`；`is_approver_principal` 拒绝携带 origin 的 `admin@qq:123` 等伪造身份；群名片同步对超长/Unicode 数字 ID 保留字符串，不再 `int()` 崩溃。新增 6 项测试，77 → **83 passed**。
- **guard 0.0.21 → 0.0.22**：各护栏命中统计（injection/command_blocked/bot_blocked/busy_dropped/flood_dropped/timeout_fallback）自增后立即 `persist()`，重启后统计不丢；`load_state` 拒绝 bool/负数；`LoopGuard` 修复满容量时重复检查已有会话误淘汰、`record_outgoing` 三张表随 `MAX_TRACKED_CHATS=500` 封顶、`mute()` 清洗 NUL/NaN/非法 `until`（`until=0` 不再变默认时长）、`import_state` 裁剪后保留 dirty 标记、导入静默/历史表上限 1000/2000；`GroupThrottle` 清理已过期空会话键并给 `_sent` 加 2000 键上限；filter leak 标记改局部变量不再污染事件对象。新增 9 项测试，106 → **115 passed**。
- **persona 0.1.8 → 0.1.9**：`load_state` 的 `chat_overrides` 限 500 项、键长 ≤200，recent 先取最后 20 再清洗并安全处理超大整数时间戳，统计拒绝 bool/负数；图片收集拒绝空 payload、空 `base64://` 与非 base64 data URL；`quality.judge` 拒绝非对象 JSON、bool/Infinity 分数记 3；`persona_caps._normalize_group` 非列表/标量 ids 清洗并封顶 200；槽位覆盖拒绝 bool/NaN 并截断键 64/值 200；角色卡 slots 过滤 bool/NaN、`edge_levels` 只收非空字符串。新增 6 项测试，89 → **95 passed**。
- **relations 0.0.13 → 0.0.14**：成员/群/最后发言人/最近群聊持久化加载按白名单重建并截断（成员 2000、群 500、最后发言人 300、最近群聊 80、每条最近消息 30，备注/外号限额）；`_ensure_member` 与 `remember_member` 统一 2000 成员淘汰，`_ensure_group` 群数封顶；`record_recent_message` 超限修复 off-by-one（不再一次删两个群）；`forget_member` 仅当 `last_speaker` 确实指向被删用户时才清除；OneBot 主机校验拒绝反斜杠/控制字符/%/坏括号并支持合法 IPv6，请求改用空 `ProxyHandler` + 禁止重定向 opener，防止 Bearer token 被环境代理或 302 带出。新增 30 项（含本地 HTTP 重定向/代理/正常解析）测试，43 → **73 passed**。
- **emotes 0.0.13 → 0.0.14**：新增 `_safe_image_data`：URL 拒绝方括号/引号/反斜杠/尖括号/空白/控制字符，`base64://` 非空且匹配 base64 字符（支持 `data:image/...;base64,` 前缀），本地路径拒绝控制字符/引号/尖括号/方括号，非 base64 `data:` URI 拒绝；`add()`、`__init__`/load 与 `to_cq_image()` 全链路阻断 CQ 码注入；tags 键值截断、`load_state` 统计清洗。新增 3 项测试，61 → **64 passed**。
- **webguard 0.0.11 → 0.0.12**：`safe_fetch` / `search_web` 新增 `_clamp_int`/`_clamp_float` 钳制非法 `max_bytes`/`max_redirects`/`timeout_s`/`limit`，不再抛异常或产生 NaN 超时；初始校验器抛任意异常转失败 dict；搜索词强制字符串、limit 3-8 / timeout 3-30 秒。新增 3 项测试，93 → **96 passed**。
- **桌面客户端与 Android（1.2.4/124 → 1.2.5/125）**：桌面 `main.cjs` 所有 IPC 通道校验 `event.sender === mainWindow.webContents` 且顶层页面为本地 `setup.html`（`isSetupSender`），远程控制台页面无法再通过预加载桥读取配置/改服务器/开关窗口；`runHealthCheck` 用 `try/finally` 确保 `healthBusy` 复位并把 `probeServer` 异常转成失败结果；新增 1 项 IPC 契约测试，桌面 16 → **18 passed**。Android 下载仅对同源 URL 附带 Cookie（新增 `ShellUtils.shouldSendCookies`，5 项断言），健康探测 `setInstanceFollowRedirects(false)` 与桌面一致，清除会话在 Cookie 回调中清缓存/存储后重新加载控制台；`ShellUtilsTest` 66 → **71 checks**。
- **验证**：7 插件 `pytest` **543 passed**（83+115+95+73+64+96+17），`ruff F/E9/B`、`lbp build` 全过；桌面 `node --test` **18 passed**；Android `ShellUtilsTest` **71 checks**（ECJ）；重新无头截图并查看桌面设置页 v1.2.5（亮/暗主题重跑），`docs/screenshots/client-setup.png` 同步。
- **遗留边界**：当前环境无 Android SDK，`MainActivity` 未经 Android 工具链完整编译、APK 未产出；`electron-smoke.cjs` 仍需 Playwright + 打包产物未运行。

## 2026-12-31

### 第 18 轮：全量扫描与手写实现替换（严格 JSON / 内置 fetch / charset-normalizer / ssl 默认 CA）

- **全量扫描结果**：`bandit -r`（排除 tests/eval/dist）16 条全为 LOW 或误报型 MEDIUM（`relations` `"0.0.0.0"` 字符串比较 B104、受限拼装的 OneBot `urlopen` B310；`try/except/pass`、非密码 `random` 均为有意兜底）；`vulture --min-confidence 70` 只报 LangBot SDK 回调未用形参（不能删）；扩展 ruff 仅风格/复杂度提示与 3 处循环变量复用（非缺陷）。人工复核发现并修复下述真实问题。
- **Android `ShellUtils.isHealthPayload`（真实缺陷 + 替换手写解析器）**：原手写扫描器会误放行 `{"x":garbage,"code":0}`、`{"x":, "code":0}`、`{"x":[}],"code":0}`、尾随文本、单引号键、`{"code":-0}` 等非法 JSON。引入 **`minimal-json 0.9.5`**（MIT，`clients/android/libs/minimal-json-0.9.5.jar`，附来源与 SHA-256）做顶层对象/`code` 数字且原样为 `0` 的严格校验；`build_apk.sh` 接入编译 classpath 与 d8 输入，`run_tests.sh` 接入测试 classpath；`ShellUtilsTest` 58 → **66 checks**。
- **桌面客户端（1.2.3/123 → 1.2.4/124）**：
  - `lib.cjs::sameOrigin` 修复不透明源 bug：`file:`/`about:`/`data:` 的 `origin` 均为 `"null"`，原先互判同源；现在显式拒绝 `origin === 'null'`，并补 3 组断言。
  - `probeServer` 去掉手写 `http/https` 请求、socket 定时器与事件编排，改用 Node/Electron 内置 `fetch` + `AbortController` + 流式 `getReader()`，保留 4096 字节超长截断、总时限与中文错误分类（新增 undici `cause` 解包与 `AbortError`/`UND_ERR_*_TIMEOUT` 映射）；原有 7 项探测测试全过。
- **webguard 0.0.10 → 0.0.11**：`extractors._decode` 改为 BOM → HTTP charset → `charset-normalizer`（候选 `utf_8/gb18030/big5`）解码，修复 UTF-8 BOM 泄漏与仅 `<meta charset>` 页面识别，`requirements.txt` 增补 `charset-normalizer>=3.3`；`_verify_option` 改用标准库 `ssl.get_default_verify_paths()`；新增 3 项测试，90 → **93 passed**。
- **tools 0.0.5 → 0.0.6**：`weather._verify_option` 同样改用 `ssl.get_default_verify_paths()`，补 2 项 CA 回退测试；15 → **17 passed**。
- **验证**：7 插件 `pytest` **486 passed**（89+106+77+61+43+93+17）；`ruff F/E9/B`、`compileall` 全过；桌面 `node --test test/*.test.cjs` **16 passed**；Android `ShellUtilsTest` **66 checks passed**（ECJ + minimal-json）；重新无头截图并查看桌面设置页 v1.2.4（亮/暗主题重跑），`docs/screenshots/client-setup.png` 同步。
- **遗留边界**：当前环境无 Android SDK，`build_apk.sh` 的 javac/ECJ + d8 接入 minimal-json 的路径未实际产出 APK，需有 SDK 环境补构建与真机冒烟；`electron-smoke.cjs` 仍需 Playwright + 打包产物未运行。

### 第 17 轮：Android blob 桥接一次性令牌加固（客户端 1.2.3 / Android 123）

- **问题**：`addJavascriptInterface` 暴露的 `BigRobotAndroid.saveBase64(name, mime, base64)` 只校验顶级页面 `webView.getUrl()` 同源；同页第三方 iframe 仍可直接调用桥接口保存文件/刷提示。第 15–16 轮记录为架构级遗留。
- **修复（不引入 WebView 新依赖，不改远程控制台协议）**：
  - `MainActivity.downloadBlob()` 先校验当前顶级页面与控制台同源，再为每次 `blob:` 导出调用 `ShellUtils.newBridgeToken()` 生成一次性 UUID 令牌，存入 `volatile pendingBridgeToken`，并通过主进程注入的主框架脚本以参数 `t` 传给 `saveBase64(t, …)` / `reportDownloadError(t, …)`。
  - `DownloadBridge.saveBase64()` / `reportDownloadError()` 入口先用 `ShellUtils.bridgeTokenValid(expected, provided)` 做常量时间比较（`MessageDigest.isEqual`，空值一律拒绝），通过后立即消耗令牌；非法令牌静默忽略，不再触发 Toast 或落盘。
  - 令牌在 `onPageStarted`、切换服务器、进入设置页、清除会话、`onDestroy` 时清空，防跨页/跨状态复用；`downloadBlob` 注入前额外做一次顶级页同源校验。
  - `ShellUtils` 新增 `newBridgeToken()` / `bridgeTokenValid()`；`ShellUtilsTest` 50 → **58 checks**（格式/唯一性/匹配/空值/前缀后缀不匹配）；新增 `clients/desktop/test/android-bridge-contract.test.cjs` 静态契约测试（1 项），约束注入脚本携带令牌、桥接方法必须带 token 参数并校验消费、生命周期清空点齐全且不再出现旧三参调用。
- **版本与文档**：桌面与 Android 客户端 **1.2.2 → 1.2.3**（Android `versionCode 122 → 123`）；`package.json`、`AndroidManifest.xml`、`build_apk.sh`、根中英文 README、`clients/README.md`、截图桩与 `docs/screenshots/client-setup.png` 同步。
- **验证**：Android `ShellUtilsTest` **58 checks passed**（ECJ 编译）；桌面 `node --test test/*.test.cjs` **16 passed**（lib 14 + 版本一致性 1 + 桥接契约 1）；7 插件本轮未改代码，保持 481 passed；重新无头截图并查看桌面设置页 v1.2.3（主题亮/暗样式未改，重新生成无溢出）。
- **遗留边界**：环境缺 Android SDK，`MainActivity` 仍未经 Android 工具链完整编译、APK 未构建，需在有 SDK 环境补 `build_apk.sh` 与真机/模拟器安装冒烟；`electron-smoke.cjs` 仍需 Playwright + 打包产物未运行；同源顶层页面 XSS 仍属于控制台自身信任域（令牌防的是同页第三方子框架直接调用桥接，不改变顶层同源页面的信任模型）。

### 第 16 轮：旧内容清理、死代码移除与模块化（单一版本来源 / 拆分纯逻辑模块）

- **修复上一轮版本升级遗漏的旧版本号（客户端 1.2.1 → 1.2.2，Android 121 → 122）**：
  - 桌面 `preload.cjs` 不再手写 `'1.2.0'` 兜底：优先读主进程注入的 `BIGROBOT_APP_VERSION`，独立调试时从 `package.json` 读取；`setup.html` 去掉 `'1.2.0'` 兜底；`electron-smoke.cjs` 改为读取 `package.json` 期望版本。
  - Android `MainActivity` 删除 `VERSION = "1.2.0"` 字面量，改为 `resolveAppVersion()` 从 `PackageManager` 读取 `AndroidManifest` 的 `versionName`，User-Agent 与「关于」页同步正确。
  - 新增 `clients/desktop/test/version-sync.test.cjs`：强制桌面 `package.json`、AndroidManifest/build_apk、README 中的版本与 `versionCode` 一致，并禁止 preload/设置页/smoke/MainActivity 再写死版本号。
- **清理未引用死代码与假接口**：
  - persona：删除 `quality.py` 中未用的 `grounded_in`/`is_kb_dodge`/`summarize`/`_bigrams`/旧 `_KB_DODGE_RE` 与旧 `REGEN_CODES` 码（`kb_dodge`/`web_ungrounded`），删除 `personas.match_persona`。
  - guard：`on_installation_revoked` 改为复用 `reset_busy()`（统一清空忙碌表/序号/待发提示），删除未用的 `GroupThrottle.sent_last_hour()`。
  - relations：删除未用 `_SET_OK` 常量，移除 `score_text` 未用 `updated` 参数。
  - actions / emotes：删除 `persist()` 从未生效的 `force` 参数（此前无条件落盘），调用方统一无参调用，消除假接口与扩展 lint 噪音。
  - Android：删除未用的 `offline_detail_renderer` 字符串与 `card`/`teal` 颜色资源。
- **模块化**：
  - 新增 `bigrobot-persona/bigrobot_persona_core/media.py`：`current_user_elements()` / `collect_images()` 从主类抽出（纯逻辑、无插件依赖）；`main.py` 仅保留委托；新增 3 项模块单测（去重/引用转发/大小与深度限制/内容归一化）。
  - 新增 `bigrobot-webguard/bigrobot_webguard_core/extractors.py`：HTML/PDF/DOCX/纯文本正文与编码提取从 `fetcher.py` 拆出，`fetcher.py` 保留同名导入兼容并只负责网络抓取与搜索；新增 2 项 extractors 单测。
  - 新增 `normalizeWindowState()` 与 `isSetupPageUrl()` 到桌面 `lib.cjs`，`main.cjs` 的窗口状态读取与设置页判定改调纯函数；`lib.test.cjs` 新增 2 项测试（钳制/离屏/脏值、路径精确匹配与 Windows 大小写）。
- **版本、文档与验证**：
  - 插件版本：persona **0.1.8** / guard **0.0.21** / actions **0.0.16** / emotes **0.0.13** / relations **0.0.13** / webguard **0.0.10** / tools **0.0.5**；桌面与 Android **1.2.2**（Android `versionCode 122`）。各 manifest、README、根中英文 README、`clients/README.md` 同步。
  - 验证：7 插件 `pytest` **481 passed**（persona 89 / guard 106 / actions 77 / emotes 61 / relations 43 / webguard 90 / tools 15）；`ruff` F/E9/B 全过；`compileall` 全过；`lbp build` 7 个包全部成功；桌面 `node --test test/*.test.cjs` **15 passed**；Android `ShellUtilsTest` **50 checks passed**；重新无头截图并逐张查看，`docs/screenshots/client-setup.png` 更新为 v1.2.2。
- **遗留边界（沿用）**：Android `addJavascriptInterface` 仍无法按 iframe 来源区分（仅校验顶级页面同源）；环境缺 Android SDK 未构建 APK；`electron-smoke.cjs` 需 Playwright + 打包产物未运行；截图桩不替代 Electron IPC。

### 第 15 轮：全项目深度审计（客户端探测与同源 / 持久化状态清洗 / 畸形输入容错）

- **桌面客户端 1.2.0 → 1.2.1**：
  - `lib.cjs` 重写 `probeServer`：响应正文超过 4096 字节立即按 `bigrobot=false` 结束并销毁连接，新增整次探测总时限（防慢速滴流无限拖）、`settled` 防重复回调与 `res.on('error')` 兜底，所有错误/超时走统一收口；`lib.test.cjs` 10 → **12 项**。
  - `main.cjs`：`isSetupPage` 收紧为与 `SETUP_PAGE` 绝对路径精确匹配（Windows 忽略大小写），窗口状态读取严格校验有限数值并钳制尺寸，可见性改用钳制后的边界。
- **Android 客户端 1.2.0 (120) → 1.2.1 (121)**：
  - `ShellUtils.normalizeUrl` 拒绝越界端口、空端口与非数字端口；新增 `isSameOrigin` 严格同源比较（协议+主机+有效端口，默认端口补全、IPv6 括号归一、拒绝 userinfo/畸形端口）。
  - `isHealthPayload` 改为顶层 JSON 对象扫描器：只接受顶层整数 `0` 的 `code`，兼容任意键顺序与嵌套对象，拒绝 `0.5`、字符串 `"0"`、尾逗号与嵌套 code。
  - `MainActivity` 去掉 `serverHost` 字段，页面跳转与 `DownloadBridge.saveBase64` 改用严格同源校验，阻断同主机不同端口/协议被当内部页或调用 JS 桥；`ShellUtilsTest` 31 → **50 项**通过（ECJ 编译；环境无 Android SDK，APK 未构建）。
- **actions 0.0.14 → 0.0.15**：修复 `export_state()` 只做浅拷贝导致外部修改导出文档会反向污染内存审计链；`from_state` 捕获 `next_id`/记录 id 的 `OverflowError`；离线校验对 bool/字符串/对象/Inf 的 `count` 返回失败；`_card_sync_done` 容忍脏 `at/ok/failed`，`format_sync_result` 容忍非对象结果/非列表 failures；测试 76 → **77 passed**。
- **guard 0.0.19 → 0.0.20**：`LoopGuard` 导入与读取静默表/触发历史时清洗畸形键、非有限数值和字段类型（未闭合冒号键、非法 JSON 非对象根、非数字 `until/hits/drops/at` 归一），坏持久化不再拖垮 `/guard` 或初始化；测试 105 → **106 passed**。
- **emotes 0.0.11 → 0.0.12**：收藏库加载对非数字/NaN/Inf/布尔 `ts` 回退 0；构造与配置同步时按 `max_emotes` 裁剪；测试 60 → **61 passed**。
- **relations 0.0.11 → 0.0.12**：印象库加载全量清洗成员/群/最近消息/最后发言人/统计字段并推导缺失 `scope_id`；群历史格式化容忍畸形 `time/sender/data`；`_resolve_onebot_http` 跳过非对象配置与非法 `network` 结构；群头衔清理 NUL 等脏字符；测试 41 → **43 passed**。
- **persona 0.1.6 → 0.1.7**：角色卡加载过滤非对象 lore/知识项、非字符串红线/口癖/语音样本、非有限数值，`normalize_edge_level` 与配置覆盖解析安全处理 NaN/Inf/布尔；状态加载清洗畸形 `recent` 与统计；测试 82 → **86 passed**。
- **webguard 0.0.9 / tools 0.0.5**：本轮复核未改代码（88 / 15 passed 保持）。
- **版本与文档**：各插件 `manifest.yaml`/README、根中英文 README、`clients/README.md`、客户端版本号与 `CHANGELOG.md` 全部同步；更新 `docs/screenshots/client-setup.png`。
- **验证**：全量 `pytest` **476 passed**（persona 86 / guard 106 / actions 77 / emotes 61 / relations 43 / webguard 88 / tools 15）；7 插件 `ruff` F/E9/B 全过；`lbp build` 7 个包全部成功；桌面 `node --test` **12 passed**；Android `ShellUtilsTest` **50 checks passed**；Headless Chromium 重新截图并逐张查看（桌面设置页 v1.2.1、主题亮/暗无溢出）。
- **遗留边界**：Android `addJavascriptInterface` 仍无法按 iframe 来源区分 JS 桥调用，当前只校验顶级页面 `webView.getUrl()` 同源；如需彻底隔离需改为 `WebViewClient.shouldInterceptRequest` 消息通道或限制第三方 iframe，本轮未调整桥接架构。

### 第 14 轮：收尾可选加固（多 IP 超时预算 / Atom / 工具与状态健壮性）

- **webguard 0.0.8 → 0.0.9**：
  - `safe_fetch` 与 `search_web` 抽出共用 `_send_pinned_get` / `_remaining_attempt_timeout`：多 IP 重试时单跳 `timeout_s` 的连接超时是**全部尝试共享的总预算**，按剩余 IP 数均分（先失败的 IP 未用完的时间自动留给后续 IP，预算耗尽即 `ConnectTimeout` → 抓取/搜索超时），不再按“最多 3 个 IP × 每 IP 一份完整超时”放大等待（对齐 safehttpx 的 connect deadline 思路，独立实现）。
  - 搜索结果解析支持 **RSS `<rss>` 与 Atom `<feed>`** 两种根（RSS 按本地标签遍历 `channel/item` 兼容命名空间，Atom 取 `entry` 的 `title`、`link[@rel=alternate]`、`summary`/`content`），非这两种根仍报解析失败；链接协议/账号过滤与摘要截断保持一致。
  - 测试 85 → **88**（补超时预算纯函数与真实多 IP 请求预算均分、Atom 解析/选择 alternate 链接/危险链接跳过）。
- **tools 0.0.4 → 0.0.5**：
  - `fetch_weather` 加固：非法时区输入统一转字符串；城市名限 80 字；`days` 处理 bool/NaN/Inf；`timeout_s` 非数字/NaN/Inf/bool 回落 12s 并钳制 3–30s；地理编码只接受字典且经纬度有限并在合法范围内、跳过脏候选继续尝试下一个城市名后缀；天气响应非字典报「天气服务返回格式异常」；`current`/`daily`/各日数组非预期类型安全归一；`region/city/timezone/date` 强制字符串。
  - `current_time` 接受任意类型时区输入不抛异常；`convert_units` 拒绝 bool 值。
  - 补齐此前为空白的组件/插件测试：4 个 Tool 包装（缺参、非 dict、开关、参数透传）、`/tools` 命令状态、天气异常与边界、组件清单可发现性、依赖清单；测试 8 → **15**。
- **actions 0.0.13 → 0.0.14**：`import_state` 清洗畸形审批记录（跳过非对象/缺动作或编号项；未知状态标为失败并补 error；非法 params/dropped/risk/expires_at 归一安全值；按 `max_approvals` 裁剪），避免损坏存储让 `/actions pending`、详情或批准流程抛异常；测试 75 → **76**。
- **版本**：persona 0.1.6 / guard 0.0.19 / actions 0.0.14 / emotes 0.0.11 / relations 0.0.11 / webguard 0.0.9 / tools 0.0.5。
- **验证**：全量 `pytest` **467 passed**（persona 82 / guard 105 / actions 76 / emotes 60 / relations 41 / webguard 88 / tools 15）；7 插件 `ruff` F/E9/B 全过；`lbp build` 7 个包全部成功；桌面 10 passed；本轮未改前端/客户端，无新增截图。

### 第 13 轮：搜索请求防 DNS rebinding + OneBot 地址边界

- **webguard 0.0.7 → 0.0.8**：`search_web` 与 `safe_fetch` 共用 DNS 固定连接护栏：默认用 `url_guard.check_url` 逐跳校验，解析出公网 IP 后直接连 IP（保留 `Host` 头与 TLS SNI），连接失败按 IPv4/IPv6 交替重试最多 3 个 IP，每个重定向跳重新校验、重新解析，内网解析/内网跳转在发请求前拦截；非 `<rss>` 根（含可解析的 HTML）按解析失败返回，结果链接只保留合法 `http/https` 绝对地址（过滤 `javascript:`/`data:`/带账号密码链接）。
- **webguard 搜索测试从 0 补齐到 4 项**（3 个搜索单测 + 1 个插件搜索工具测试）：RSS 解析/摘要截断/危险协议过滤/固定 IP + Host/SNI、重定向逐跳复查与重新固定、内网解析零请求、换 IP 重试、连接失败/超时/畸形 XML/非 RSS/HTTP 503/缺少 Location/重定向循环 4 跳/响应超限/空 query/初始 URL 拒绝；另补插件搜索工具开关、limit 3–8 钳制、异常兜底 JSON 测试。
- **relations 0.0.10 → 0.0.11**：`_resolve_onebot_http` 对 NapCat 配置补边界校验——IPv6 主机自动加方括号、含 `/ ? # @`/空白的主机项跳过、端口限制 1–65535，非法项自动尝试下一个可用配置；补对应单测。
- **版本**：persona 0.1.6 / guard 0.0.19 / actions 0.0.13 / emotes 0.0.11 / relations 0.0.11 / webguard 0.0.8 / tools 0.0.4。
- **验证**：全量 `pytest` **456 passed**（persona 82 / guard 105 / actions 75 / emotes 60 / relations 41 / webguard 85 / tools 8）；7 插件 `ruff` F/E9/B 全过；`lbp build` webguard 0.0.8 与 relations 0.0.11 重新构建成功；本轮未改客户端/前端，无新增截图。

### 第 12 轮：全仓清理、配置模块化与文档对齐

- **配置解析全部下沉到 `bigrobot_*_core/config.py`**：7 个插件统一提供 `as_bool`/`as_int`（persona/guard/webguard 另含 `as_float` 与 JSON/正则解析），修复布尔被当成数字、`NaN/Inf` 穿透、范围钳制不一致等问题；`main.py` 只负责把解析后的 `*Config` 绑定到属性；每个插件新增「配置解析 + manifest 默认值一致性」测试（+11 项）。
- **修正 manifest 与代码默认值漂移**：`bigrobot-emotes` 的 `split_max_parts` 2 → 3（与代码/README 一致）；`bigrobot-webguard` 的 `max_bytes` 5000000 → 2000000（与代码安全默认/README 一致）。
- **relations 清旧**：移除生产不再使用的旧 system 提示词注入入口 `inject_into_messages` 及 `PRIVATE_MARKER`；移除不在 manifest 中的隐藏配置 `history_api_url`/`history_api_token` 与硬编码 `/opt/example/napcat/...` 目录，新增可见配置 `onebot_config_dir`（仍兼容 `BIGROBOT_ONEBOT_CONFIG_DIR`，两者皆空时返回明确错误）；删除未用 store 辅助方法。版本 0.0.9 → **0.0.10**。
- **emotes 清旧**：移除部署专用的梗图提示词与同义词（川大/看小熊/对称/缺德笑等），提示词改为基于实际收藏库标签；移除不再存在的 `/emote import` 文档、mface 旧描述与私有素材数量；版本 0.0.10 → **0.0.11**。
- **其它死代码清理**：persona 移除未调用旧钩子 `tail_reminder_block`；actions 移除未用 `audit_counts`/`count_kinds`；guard 统计默认值抽出 `DEFAULT_STATS` 复用；`main.py`/README 版本与测试数同步。
- **文档全量对齐**：guard README 补 `sensitive_guard_enabled`/`sensitive_reply`/`filter_leak_reply`/`extra_sensitive_patterns`、修正 `timeout_fallback_enabled` 默认为关、删除「还没搬的」过期表格并改「相关插件分工」；webguard README 补 `search_enabled`/`search_results` 与 `search_web`；relations README 修正注入位置与配置表；persona/actions/tools/clients/根中英文 README 版本、测试数、更新记录全部同步。
- **版本**：persona 0.1.6 / guard 0.0.19 / actions 0.0.13 / emotes 0.0.11 / relations 0.0.10 / webguard 0.0.7 / tools 0.0.4。
- **验证**：全量 `pytest` **451 passed**（persona 82 / guard 105 / actions 75 / emotes 60 / relations 40 / webguard 81 / tools 8），基线 440 只增不降；7 插件 `ruff` F/E9/B 全过；`lbp build` 7 个 `.lbpkg` 全部成功；桌面端 `node --test` 10 项通过（本轮未改客户端，无新增截图）。

## 2026-12-30

### 第 11 轮续作（actions 审批详情 + 离线校验 CLI）

- **actions 0.0.12**：新增 `/actions show <ID>`（别名 `detail`/`info`/`get`）查看单条审批详情：状态（待审批/执行中/已执行/失败/已拒绝/已过期）、脱敏摘要与参数、发起人/处理人/拒绝原因/执行结果、参数摘要与关联审计事件；查看时会把已到期仍 pending 的单子刷新为 `expired` 并补 `approval.expired` 审计，`/actions pending` 底部增加详情入口提示。
- 新增离线校验脚本 `bigrobot-actions/scripts/verify_audit_export.py`：读取 `AuditChain.export_document()` 导出的 JSON 文件或标准输入，调用 `verify_export_document()` 校验结构链、Merkle 根与条数，退出码 0/1/2，方便不装宿主也能离线复核导出文档。
- actions 测试 70 → **74 passed**；全量 `pytest` 436 → **440 passed**；`ruff` F/E9/B 全过。

### 借鉴学习与加固总览（10 站）

- **第 1–2 站（LangBot / MaiBot）**：7 插件补齐 `requirements.txt`、LangBot 4.12+ 组件/权限对齐（Agent `agent.context` 人设摘要、`llm-model-selector`）；relations 成员互动时间线、emotes 冷却扩张。
- **第 3–4 站（AstrBot / LlamaFirewall / NeMo / Guardrails AI）**：guard 引用原文送检、Unicode 归一化与隐藏字符拦截、上下文膨胀拦截、输出侧 PII 脱敏；guard 0.0.18 给拟人节流加同群异步锁（`_pace_reply` 覆盖 wait/delay/record），修复延迟 sleep 期间并发回复抢跑；base64/hex 编码绕过固化为红队边界用例（不加规则）。
- **第 5 站（HumanLayer / OpenAI Agents SDK / immudb）**：actions NUL 清理、审批人身份兜底、`/actions clear` 批量拒绝、审计链结构校验、Merkle 指纹/包含证明/离线导出校验、`/actions audit --root`；0.0.11。
- **第 6 站（Mem0 / Letta）**：relations 相似印象合并（`MERGE_RATIO=0.82` 防误合并）、关键词召回 `search_memories`、`/印象 搜` 与 `recall_memory` LLM 工具；0.0.9。
- **第 7 站（Trafilatura / MarkItDown / safehttpx）**：webguard DNS 校验后固定公网 IP 连接（Host/SNI 保留域名、多 IP 重试、重定向逐跳重解析）防 rebinding；HTML/DOCX 输出 Markdown 结构（标题/列表/表格，`markdown_output` 可关）；`manifest` 0.0.6。
- **第 8 站（NoneBot2 / Koishi）**：relations / guard / emotes 实现 `on_installation_revoked`，插件停用/卸载/升级时取消延迟落盘、超时兜底看门狗、未发完的分段气泡任务；版本 0.0.9 / 0.0.18 / 0.0.10。
- **第 9 站（Pake / koishi-desktop / koishi-android）**：桌面端新增 `launchAtLogin` 开机自动启动（托盘开关 + 系统登录项同步，配置导入导出含该字段）与 `Ctrl+W` 按 `closeToTray` 隐藏/关闭窗口；设置页快捷键提示同步并重新截图自查；桌面单测 9 → 10。
- **第 10 站（总回归）**：
  - persona 新增 `gate_max_rounds`（1-3，默认 1）多轮重写/重答：每轮规则分严格提高才采纳、问题清干净提前停；0.1.5。
  - 全量 `pytest` **436 passed**（persona 80 / guard 103 / actions 70 / emotes 59 / relations 38 / webguard 80 / tools 6），基线 374 起只增不降；7 插件 `ruff` F/E9/B 全过。
  - 7 个插件 `lbp build` 全部构建成功（persona 0.1.5 / guard 0.0.18 / actions 0.0.11 / emotes 0.0.10 / relations 0.0.9 / webguard 0.0.6 / tools 0.0.3）。
  - 桌面端 `node --test` 10 项通过；Android 代码未改（`ShellUtilsTest` 31 项保持）；Headless Chromium 重新截图自查主题亮/暗与桌面设置页；`docs/screenshots/client-setup.png` 更新。

## 2026-12-27

### bigrobot-persona 0.1.4

- 表达尺度 2–3 档补充少量非指向性口语感叹词（「靠」「我靠」「离谱」「好家伙」「服了」），只能对场景或自己感叹，不能对着人骂、不刷屏、不叠加侮辱词；0–1 档不开启。
- 直接侮辱词、脏话、人身攻击仍由角色红线与 `quality.py` 的 `incivility` 规则拦截，不会加入公开角色卡或尺度配置。

### bigrobot-persona 0.1.3

- 新增合规的表达锋利度尺度：`persona_edge_level`（0 收敛 / 1 正常 / 2 毒舌 / 3 尖锐·合规上限，默认 1）和按角色覆盖 `persona_edge_overrides`；角色卡支持 `edge_levels` 自定义每档文案。
- 尺度只调整反问、讽刺、抬杠的语气强度，不开放脏话、辱骂、人身攻击、骚扰、群体羞辱、造谣、隐私曝光或绕过审核；所有等级都保留角色红线与质量闸门。
- 5 张文学讽刺卡补充了各自的 0–3 档表达文案；`/persona status` 与 `/persona show` 显示当前尺度；测试补充尺度渲染、配置覆盖与回退。

### bigrobot-persona 0.1.2

- 新增 5 张经典文学讽刺占位角色：`ah-q` 阿Q、`kong-yiji` 孔乙己、`don-quixote` 堂吉诃德、`ochumelov` 奥楚蔑洛夫、`belikov` 别里科夫。只作喜剧化文学讽刺，卡内写入不攻击真实个人/群体、不带脏字、不造谣、不碰现实敏感议题、不绕平台审核等红线。
- 角色卡支持 `slots` 与 `{{slot}}` 占位符，公开默认值全为中性词（如“咱们这边/对面那边/读书人”），不含真实品牌、地区、国家、机构或人物。
- 新增 `persona_slot_overrides` 插件配置，可按 `card_id -> {slot: value}` 覆盖槽位，不改公开卡文件；非法 JSON 自动忽略并回退默认值。
- 修复 `.gitignore` 中未锚定的 `data/` 误忽略 `bigrobot_persona_core/data/characters/` 的问题（改为仅忽略根目录 `/data/`），全部 21 张角色卡随仓库分发。
- README 与 manifest 说明同步更新；测试补充文学角色渲染、槽位覆盖与配置回退；bigrobot-persona 76 项通过，7 个插件共 374 项通过。

### 文档与视觉

- 项目定位统一为：**面向群聊场景的开源 AI Agent 安全运行平台**（Signal Desk）。

- README 重做：顶部 BigRobot logo、目录跳转、中英文切换、通用模板界面预览和品牌色说明。
- 新增 `README.en.md`（English README）与 `docs/screenshots/`（占位模板截图，不含真实部署数据）。
- README 结构改为功能总览、界面预览、快速开始、插件、主题模板、客户端、安全约定与文档入口。

### 壳客户端 1.2.0

- 桌面端：命名环境档案（最多 8 个，名称 + 地址）、配置导入导出、`/healthz` 连接诊断、离线恢复页、系统托盘、后台健康监控指数退避与通知、启动静默到托盘、下载通知、窗口状态保存、便携 exe 打包。
- Android 端：最近地址、文件上传选择器、JS 原生对话框、DownloadManager 下载、`blob:` 导出、网络恢复自动重连、渲染进程崩溃重建、⋮ 分享/复制/关于菜单、自适应图标、自签名 APK 构建。
- 测试：桌面端 9 项单测与 Electron 冒烟通过；Android `ShellUtilsTest` 31 项断言通过、APK v2/v3 验签通过。
- 客户端仅加载远程控制台，不内置账号密码、机器人逻辑或业务数据；签名证书与真实部署配置不入库。

### 插件与前端清理

- `bigrobot-emotes`：移除旧版表情索引导入与不可发送的 `mface` 历史兼容分支，收藏库统一为可发送图片条目（状态 version 2，旧状态加载时自动丢弃非图片条目）；命令精简为 status / list / search / add / del / test / reload。
- `bigrobot-guard`：移除旧网关 `[引用:id]` 文本回退解析，引用判定完全走 `reply_self` 布尔值；清理旧 SDK 类名回退与失效统计变量。
- `bigrobot-persona`：能力边界只接受结构化 `{"mode","ids"}` 配置；移除未使用的末尾提醒插入死代码。
- `bigrobot-actions` / `bigrobot-relations` / `bigrobot-tools` / `bigrobot-webguard`：清理未使用导入/变量、过时命名与防御性死分支，统一文件句柄关闭，更新抓取器 UA。
- 控制台前端：启用 `noUnusedLocals` / `noUnusedParameters`，清理全部未使用 React 默认导入与死变量，移除旧品牌 logo 与未引用的脚手架静态资源。
- 验证：7 个插件 ruff（F/E9/B）全过，pytest 374 项全过（其中 bigrobot-persona 76 项）；前端 `tsc --noEmit` 通过，单元测试 341 项通过，`npm run build` 成功。

## 更早

- 仓库按「公开模板仓 + 私有数据仓」拆分：公开仓只保留可复用插件、通用主题模板、通用客户端壳与中性示例；具体角色、话术、运营数据和真实部署配置转入私有 overlay。
- 2026-12-24：确定 BigRobot 品牌、Signal Desk 主题与「团」字 logo。