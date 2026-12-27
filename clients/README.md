# BigRobot Console 客户端（通用壳模板）

一个**壳客户端**：把部署在服务器上的 BigRobot / LangBot 控制台包装成 Windows 桌面程序和 Android 应用。机器人后端、QQ 协议端和插件仍运行在服务器，客户端只负责连接、加载控制台并提供原生增强；不保存账号密码，也不内置机器人逻辑。

当前模板版本：**1.1.0**（桌面 Electron + Android 原生 WebView）。

## 功能概览

- **连接与诊断**：控制台地址规范化（只接受 http/https，拒绝内嵌账号密码）、`/healthz` 健康检查、HTTP 状态/耗时/BigRobot 识别诊断卡片、一键复制诊断、最近 5 个服务器地址、设置页自动探测失败原因。
- **离线与恢复**：断线、HTTP 5xx、渲染进程崩溃进入离线恢复页并显示原因；网络恢复自动重连；桌面托盘每 60 秒后台监控（可关闭）并通知掉线/恢复；Android 网络恢复回调自动重载。
- **原生集成**：桌面系统托盘、窗口位置/大小/最大化保存、下载完成通知、打开下载目录、清除本地会话与缓存、单实例锁、快捷键；Android 顶部刷新/加载进度、系统文件选择器（含多选）、JS `alert/confirm/prompt` 原生对话框、DownloadManager 下载（带 Cookie）、`blob:` 导出的可信页面保存桥、自适应图标。
- **安全边界**：同源页面留在应用内，外链交系统浏览器；Android 外链 scheme 白名单；下载文件名过滤路径字符；blob 桥校验当前页面属于已连接服务器；不保存账号密码。
- **配置与清理**：配置原子写入；桌面 `serverUrl / recentServers / closeToTray / healthMonitor`；Android SharedPreferences 保存当前地址与最近 5 个地址；两端均提供清除本地登录状态与缓存。

## Windows 桌面端（Electron）

```bash
cd desktop
npm install
npm run test            # 纯 Node 单测（lib.cjs）
npm start               # 本地开发（需要 Electron）
npm run dist:win        # 生成单文件便携 exe（electron-builder portable）
```

- 首次打开填写控制台根地址（如 `http://127.0.0.1:5300` 或经反向代理的 HTTPS 地址），可先点「测试连接」。
- 配置保存在用户目录的 `config.json`，窗口状态在 `window-state.json`；不保存账号密码。
- 外链交给系统浏览器；同源页面在应用内加载；支持 `Ctrl+,`（设置）、`F5`（刷新）、`Ctrl+Shift+R`（强制重连）、`Alt+←/→`（前进后退）。
- 未配置代码签名证书时 Windows SmartScreen 会提示，这是未签名程序的正常现象。
- 托盘菜单可切换「后台监控服务器状态」与「关闭窗口时最小化到托盘」。

## Android 端（原生 WebView 壳）

零 Gradle、零 AndroidX，直接用 Android SDK build-tools 编译：

```bash
cd android
export ANDROID_HOME=$HOME/android-sdk           # 需 build-tools 35.0.0 + platforms/android-35
export BIGROBOT_KS=/path/to/release.jks          # 自己的签名 keystore，不要提交
export BIGROBOT_KS_PASS='***'
export ECJ_JAR=/path/to/ecj.jar                  # 无 javac 时提供；有 javac 可不填
./build_apk.sh ../release
```

- minSdk 26 / targetSdk 34，版本 1.1.0 (110)，包名 `top.badhope.bigrobot`。
- 首次打开填写控制台地址，可点击「测试连接」检查 `/healthz`，保存后进入控制台；支持最近地址芯片与清除本机登录状态。
- 只允许同源页面在 WebView 内打开，其他 `http(s)` / `mailto` / `tel` 链接跳到系统应用；支持 HTTPS 与局域网 HTTP。
- 普通文件下载交给系统 DownloadManager；控制台生成的 `blob:` 导出文件会校验页面来源后保存到下载目录（Android 10+ 走 MediaStore，无存储权限；Android 8–9 未授权时存应用专属下载目录）。

> 本目录只包含通用客户端代码和构建脚本。签名证书、服务器地址、账号信息不进入仓库。

## 测试

- `desktop/test/lib.test.cjs`：地址规范化、配置读写与最近地址上限、错误分类、`/healthz` 探测、非 BigRobot 200/5xx 区分、拒绝连接容错。
- `desktop/test/electron-smoke.cjs`：需要 Playwright 与打包后的桌面可执行文件，通过环境变量 `PLAYWRIGHT_MODULE` 指定 Playwright 模块路径；走通设置页 → 测试连接 → 控制台 → 断线离线页 → 重连。
