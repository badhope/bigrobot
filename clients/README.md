# BigRobot Console 客户端

一个**壳客户端**：把部署在服务器上的 BigRobot / LangBot 控制台包装成 Windows 桌面程序和 Android 应用。机器人后端、QQ 协议端和插件仍运行在服务器，客户端只负责加载控制台页面。

## Windows 桌面端（Electron）

```bash
cd desktop
npm install
npm run test            # 纯 Node 单测
npm start               # 本地开发（需要 Electron）
npm run dist:win        # 生成单文件便携 exe（electron-builder portable）
```

- 首次打开填写控制台根地址（如 `http://127.0.0.1:5300` 或经反向代理的 HTTPS 地址），可先点「测试连接」。
- 配置保存在用户目录的 `config.json`，不保存账号密码。
- 外链交给系统浏览器；同源页面在应用内加载；支持 `Ctrl+,`、`F5`、`Alt+←/→`、`Ctrl+Shift+I`。
- 未配置代码签名证书时 Windows SmartScreen 会提示，这是未签名程序的正常现象。

## Android 端（原生 WebView 壳）

零 Gradle、零 AndroidX，直接用 Android SDK build-tools 编译：

```bash
cd android
export ANDROID_HOME=$HOME/android-sdk           # 需 build-tools 35.0.0 + platforms/android-35
export BIGROBOT_KS=/path/to/release.jks          # 自己的签名 keystore，不要提交
export BIGROBOT_KS_PASS='***'
./build_apk.sh ../release
```

- minSdk 26 / targetSdk 34，包名 `top.badhope.bigrobot`。
- 首次打开填写控制台地址，可点击「测试连接」检查 `/healthz`，保存后进入控制台。
- 只允许同源页面在 WebView 内打开，其他 `http(s)` 链接跳到系统浏览器；支持 HTTPS 与局域网 HTTP。

> 本目录只包含通用客户端代码和构建脚本。签名证书、服务器地址、账号信息不进入仓库。
