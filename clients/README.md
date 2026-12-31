# BigRobot Console 客户端（通用壳模板）

一个**壳客户端**：把部署在服务器上的 BigRobot / LangBot 控制台包装成 Windows 桌面程序和 Android 应用。机器人后端、QQ 协议端和插件仍运行在服务器，客户端只负责连接、加载控制台并提供原生增强；不保存账号密码，也不内置机器人逻辑。

当前模板版本：**1.2.4**（桌面 Electron + Android 原生 WebView）。

## 功能概览

- **连接与诊断**：地址规范化（只接受 http/https，拒绝内嵌账号密码）；`/healthz` 健康检查 + 诊断卡片（目标、健康、HTTP 状态、耗时、BigRobot 识别、时间）+ 一键复制诊断；连接拒绝/DNS/超时/证书/重置等中文原因。
- **环境档案与配置**：最多 8 个命名环境档案（名称 + 地址，当前优先、同名可改名、无名称取 host）；设置页环境名称输入与芯片；配置导入/导出 JSON 仅含地址/档案/开关，不包含 Cookie、Token 或凭据；导入校验至少一个有效地址。
- **离线与恢复**：断线、HTTP 5xx、渲染进程崩溃进入离线恢复页并显示原因；打开离线页自动探测上次地址；桌面托盘后台监控（可关）使用 60s → 2m → 4m → 5m 指数退避，掉线/恢复通知；Android 网络恢复回调自动重载。
- **原生集成**：桌面系统托盘（状态/环境名/延迟 + 重新连接 + 服务器设置 + 后台监控开关 + 关闭到托盘开关 + 启动静默最小化开关 + 开机自动启动开关）、窗口位置/大小/最大化保存、下载完成通知、打开下载目录、清除本地会话与缓存、单实例锁、快捷键（`Ctrl+W` 按「关闭到托盘」设置隐藏或关闭窗口）；Android 顶部刷新/加载进度/⋮ 更多菜单（分享当前页面、复制当前链接、清除登录状态与缓存、关于）、系统文件选择器（含多选）、JS `alert/confirm/prompt` 原生对话框、DownloadManager 下载（带 Cookie）、`blob:` 导出的可信页面保存桥、WebView 渲染进程崩溃重建、自适应图标。
- **安全边界**：同源页面留在应用内，外链交系统浏览器；Android 外链 scheme 白名单；下载文件名过滤路径字符；blob 桥每次导出生成一次性随机令牌（仅主进程注入的脚本持有，桥接入口常量时间校验后立即消费），并校验当前页面属于已连接服务器；不保存账号密码；窗口状态/设置页判定抽入 `lib.cjs` 并有单测。
- **逻辑测试**：桌面 URL/配置/档案/导入导出/退避/探测/窗口状态/设置页判定/开机自启动/版本一致性/桥接契约共 16 项 Node 单测；Android `ShellUtils` 纯 Java 逻辑有 66 项 JVM 断言，不依赖模拟器；两端 smoke 脚本可用于打包产物验证。

## Windows 桌面端（Electron）

```bash
cd desktop
npm install
npm run test            # 纯 Node 单测（lib.cjs）
npm start               # 本地开发（需要 Electron）
npm run dist:win        # 生成单文件便携 exe（electron-builder portable）
```

- 首次打开填写环境名称（可选）与控制台根地址（如 `http://127.0.0.1:5300` 或经反向代理的 HTTPS 地址），可先点「测试连接」。
- 配置保存在用户目录的 `config.json`，窗口状态在 `window-state.json`；不保存账号密码。
- 外链交给系统浏览器；同源页面在应用内加载；支持 `Ctrl+,`（设置）、`F5`（刷新）、`Ctrl+Shift+R`（强制重连）、`Alt+←/→`（前进后退）。
- 未配置代码签名证书时 Windows SmartScreen 会提示，这是未签名程序的正常现象。
- 托盘菜单可切换「后台监控服务器状态」「关闭窗口时最小化到托盘」「启动时静默最小化到托盘」；应用菜单可导出/导入配置。

## Android 端（原生 WebView 壳）

零 Gradle、零 AndroidX，直接用 Android SDK build-tools 编译（`libs/minimal-json-0.9.5.jar` 随仓库提供，用于严格健康响应解析）：

```bash
cd android
export ANDROID_HOME=$HOME/android-sdk           # 需 build-tools 35.0.0 + platforms/android-35
export BIGROBOT_KS=/path/to/release.jks          # 自己的签名 keystore，不要提交
export BIGROBOT_KS_PASS='***'
export ECJ_JAR=/path/to/ecj.jar                  # 无 javac 时提供；有 javac 可不填
./build_apk.sh ../release
./test/run_tests.sh                               # ShellUtils JVM 单测（无 javac 时同样需要 ECJ_JAR）
```

- minSdk 26 / targetSdk 34，版本 1.2.4 (124)，包名 `top.badhope.bigrobot`；版本号由 `AndroidManifest.xml` 单一来源提供（构建脚本与运行时 User-Agent/关于页自动读取）。
- 首次打开填写控制台地址，可点击「测试连接」检查 `/healthz`，保存后进入控制台；支持最近地址芯片、清除本机登录状态与 ⋮ 菜单（分享/复制/清除/关于）。
- 只允许同源页面在 WebView 内打开，其他 `http(s)` / `mailto` / `tel` 链接跳到系统应用；支持 HTTPS 与局域网 HTTP；`blob:` 下载脚本带一次性令牌，第三方 iframe 无法直接调用 `BigRobotAndroid.saveBase64`。
- 普通文件下载交给系统 DownloadManager；控制台生成的 `blob:` 导出文件会校验页面来源后保存到下载目录（Android 10+ 走 MediaStore，无存储权限；Android 8–9 未授权时存应用专属下载目录）。

> 本目录只包含通用客户端代码和构建脚本。签名证书、服务器地址、账号信息不进入仓库。

## 测试

- `desktop/test/lib.test.cjs`：14 项，覆盖地址规范化、环境档案上限与改名、导入导出字段白名单、健康退避、错误分类（含 undici `cause` 解包）、`/healthz` 探测（内置 `fetch` 流式限长与慢速滴流总时限）、窗口状态钳制/离屏清位、设置页精确路径判定与不透明源同源拒绝，以及 `launchAtLogin` 严格布尔持久化与导入导出白名单。
- `desktop/test/version-sync.test.cjs`：1 项，校验桌面/Android/构建脚本/文档版本号一致，并禁止 preload、设置页、smoke 与 `MainActivity` 再手写版本号。
- `desktop/test/android-bridge-contract.test.cjs`：1 项，静态校验 Android blob 桥的一次性令牌生成/注入/常量时间校验/消费与清空契约。
- `desktop/test/electron-smoke.cjs`：需要 Playwright 与打包后的桌面可执行文件，通过环境变量 `PLAYWRIGHT_MODULE` 指定 Playwright 模块路径；走通设置页 → 环境命名 → 测试连接 → 控制台 → 断线离线页 → 重连。
- `android/test/ShellUtilsTest.java` + `test/run_tests.sh`：66 项 JVM 断言（URL 规范化/host 校验/严格同源/桥接令牌/健康响应严格 JSON 解析/文件名清洗/MIME 扩展名）。
