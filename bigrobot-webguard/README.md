# bigrobot-webguard — SSRF 安全网页抓取

从 BigRobot 的 `core/url_guard.py` 与抓取工具边界移植、按 LangBot 插件形态重写的安全抓取插件
（v0.0.12，插件名 `badhope/bigrobot-webguard`，配置解析独立在 `bigrobot_webguard_core/config.py`）。给 LLM 一个 `safe_fetch_url` 抓取工具与 `search_web` 搜索工具。

## 拦住什么

- **协议**：只允许 `http` / `https`；拒绝 `file:`、`gopher:`、`data:`、`ftp:` 等。
- **地址**：URL 里不允许带 userinfo（`http://user@host`）、控制字符、畸形端口、超过 2048 字符。
- **DNS 解析**：解析出的**每一个** IP 都必须是公网地址；私有、回环、链路本地、多播、保留、未指定、site-local
  一律拒绝；IPv4-mapped IPv6（`::ffff:127.0.0.1`）会拆出内嵌 v4 再判；IPv6 scope id 先剥掉；
  `0x7f000001`、`2130706433`、`0177.0.0.1`、`127.1` 等非规范 IP 字面量按系统解析结果拦截。
- **DNS 固定连接（防 rebinding）**：每一跳校验通过后立即解析出公网 IP，HTTP 连接直接连这个 IP，
  `Host` 头与 TLS SNI 仍用原域名；IPv4/IPv6 交替最多试 3 个 IP（连接失败换下一个），
  连接层不再二次解析域名，解析校验与连接之间不再有 TOCTOU 窗口（学自 safehttpx 的 pinned transport 机制）。
- **云元数据地址单独拉黑**：`169.254.169.254`、`169.254.170.2`、`100.100.100.200`、`fd00:ec2::254`、`metadata.google.internal` 等。
- **重定向**：手动逐跳跟随（最多 `max_redirects` 跳），每一跳都重新过 URL 检查；跳到内网/元数据地址立即中止。
- **响应体**：流式读取、硬上限 `max_bytes`（超出截断并标记）；只接受文本类内容
  （`text/*`、`application/xhtml+xml`、`application/xml`、`application/json`）；HTTP ≥400 直接报错。
- **正文抽取**：`trafilatura` 提正文、`lxml` 解析标题与 HTML 文本（畸形 HTML 不再靠正则硬洗）；RSS / Atom 用 `defusedxml` 解析；
  编码按 BOM → HTTP charset → charset-normalizer（候选 utf-8/gb18030/big5）检测；PDF（pypdf）与 DOCX（python-docx）可读；
  **Markdown 结构输出**（默认开）：网页保留标题/列表/加粗/表格，DOCX 标题转 `#`、列表转 `-`/`1.`、表格转管道表（学自 MarkItDown/Trafilatura 的 Markdown 结构化思路）；
  按 `max_chars` 截断；超时/网络错误兜底返回错误，不抛异常。

## 安装与配置

```bash
lbp install dist/badhope-bigrobot-webguard-0.0.12.lbpkg
pip install -r requirements.txt   # httpx / trafilatura / lxml / defusedxml / pypdf / python-docx / charset-normalizer
```

权限：无（不需要插件存储，也不调用宿主平台 API）。

| 配置项 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `tool_enabled` | boolean | `true` | 是否把 `safe_fetch_url` 工具暴露给模型 |
| `search_enabled` | boolean | `true` | 是否把 `search_web` 搜索工具暴露给模型 |
| `search_results` | integer | `5` | 搜索默认返回结果条数（3–8） |
| `max_chars` | integer | `2000` | 返回正文最大字符数（单次可调，范围见 `fetcher.MAX_CHARS`） |
| `max_bytes` | integer | `2000000` | 响应体最大字节数（约 2MB） |
| `max_redirects` | integer | `3` | 最多跟随几跳重定向 |
| `timeout_s` | float | `15` | 单跳请求超时（秒） |
| `markdown_output` | boolean | `true` | 抽取网页/DOCX 时输出 Markdown 结构；关闭则纯文本 |

## 工具

`safe_fetch_url(url)` → 返回 JSON 字符串：

```json
{
  "ok": true,
  "url": "原始地址",
  "final_url": "重定向后的最终地址",
  "status": 200,
  "title": "页面标题",
  "text": "正文……",
  "chars": 1234,
  "truncated": false,
  "redirects": 0,
  "content_type": "text/html; charset=utf-8",
  "error": ""
}
```

失败时 `ok=false`，`error` 是中文/英文可读原因（如「地址不是公网地址」「只允许 http/https」「HTTP 403」）。

`search_web(query, limit?)`：返回搜索结果列表（标题/链接/摘要），结果条数受 `search_results`（3–8）约束；受 `search_enabled` 开关控制。

搜索请求与抓取共用安全边界：默认逐跳校验 URL、把域名解析为公网 IP 后固定连接（`Host` 头与 TLS SNI 保留原域名、多 IP 重试、每跳重新解析），拒绝内网解析与内网重定向；返回的搜索源必须是 RSS `<rss>` 或 Atom `<feed>` 根（否则按解析失败处理），每条链接仅保留合法 `http/https` 地址（过滤 `javascript:`/`data:`/带账号密码的链接），摘要压成纯文本并截到 320 字。多 IP 重试时单跳 `timeout_s` 是连接超时总预算，按剩余 IP 数均分（学自 safehttpx 的 connect deadline），不会因重试 3 个 IP 把等待放大 3 倍。

## 命令（`/webguard`，管理员）

| 子命令 | 别名 | 作用 |
|---|---|---|
| `/webguard` | | 查看抓取护栏状态与配置 |
| `/webguard fetch <url>` | `f` / `test` | 以管理员身份试抓一个地址（走同一套护栏） |

## 测试

```bash
python -m pytest tests -q   # 96 passed
lbp build
```

覆盖：配置解析与 manifest 默认值、协议/userinfo/控制字符/畸形端口/超长 URL 拒绝、私有/回环/链路本地/多播/保留/IPv4-mapped/元数据地址判定、
DNS 多 IP 任一非公网即拒、重定向逐跳校验与跳数上限、非法跳转协议、非文本 Content-Type、流式字节上限、
HTTP 错误码、超时与网络错误、HTML 正文/标题抽取与编码兜底、DNS 固定连接（Host/SNI/换 IP 重试/逐跳重解析/内网解析拒绝）、HTML 与 DOCX 的 Markdown 结构输出、联网搜索（固定 IP + Host/SNI、换 IP 重试、重定向复查与内网拦截、RSS/Atom 解析、非 RSS/Atom/畸形 XML/超时/超大响应处理、危险结果协议过滤）、多 IP 连接超时总预算（均分/耗尽/重试共享）、搜索工具开关与 limit 钳制、插件配置与命令；extractors 文档类型识别/UTF-8 BOM/UTF-16/meta charset/GB18030/Big5 解码/纯文本提取单测。

## 更新记录

- **0.0.12**：`safe_fetch` 与 `search_web` 新增 `_clamp_int`/`_clamp_float` 参数钳制（非法 max_bytes/max_redirects/timeout/limit 不再抛异常或走 NaN 超时），初始校验器抛任意异常都转成失败 dict，搜索词强制字符串、limit 3-8/timeout 3-30 秒钳制；新增 3 项加固单测，测试 93 → 96 passed。
- **0.0.11**：`_decode` 改用 `charset-normalizer` 检测（候选 utf-8/gb18030/big5）并补 BOM 剥离，不再手写编码回退；`_verify_option` 改用标准库 `ssl.get_default_verify_paths()` 获取平台 CA 路径；新增 3 项单测，测试 90 → 93 passed。
- **0.0.10**：把 HTML/DOCX/PDF/纯文本正文与编码提取拆到 `bigrobot_webguard_core/extractors.py`（`fetcher` 保留原名导出兼容），`fetcher.py` 只留网络抓取/搜索；新增 2 项 extractors 模块单测，测试 88 → 90 passed。

## 已知边界

- **DNS 重绑定**：默认路径（抓取与搜索）已通过“校验后固定公网 IP 连接 + Host/SNI 保留域名”消除 TOCTOU；若宿主显式注入自定义 `url_checker` 而不传 `resolver`，则沿用注入的校验器行为（为了测试与自定义解析器兼容）。
- **搜索结果自身页面**：只过滤返回链接的协议与账号信息，不预先抓取/校验第三方结果页；真正打开时走 `safe_fetch_url` 的完整 SSRF 护栏。
- **RSS/Atom 字段**：RSS 读取 `<channel><item>`，Atom 读取 `<feed><entry>` 的 `title`、`link[@rel=alternate]`、`summary`/`content`；不读全文正文、附件或分页。
- 不执行 JavaScript；需要渲染的 SPA 页面只能抓到静态壳。
- 不解析非 PDF/DOCX 的二进制文档（老式 .doc、xlsx 等不读）。