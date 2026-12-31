"""BigRobot WebGuard —— 从 BigRobot（badhope/bigrobot）移植的 SSRF 安全网页抓取插件。

提供 `safe_fetch_url` 工具（LLM 可调）与 `/webguard` 管理命令：
- 只允许 http/https 公网地址，解析出的每个 IP 都必须是公网地址；连接固定使用校验过的公网 IP（防 DNS rebinding）；
- 云元数据地址（169.254.169.254 / 100.100.100.200 / fd00:ec2::254…）单独拉黑；
- 重定向逐跳复查（最多 N 跳），跳到内网/元数据地址立即中止；
- 流式读取、响应体硬上限、只抓文本类内容、超时兜底。
"""
from __future__ import annotations

import json
import logging
import os
import sys

_PLUGIN_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

from langbot_plugin.api.definition.plugin import BasePlugin

from bigrobot_webguard_core.config import as_int, load_config
from bigrobot_webguard_core.fetcher import MIN_CHARS, safe_fetch, search_web
from bigrobot_webguard_core.url_guard import MAX_BYTES, MAX_REDIRECTS

logger = logging.getLogger(__name__)


class BigRobotWebguardPlugin(BasePlugin):
    def __init__(self):
        super().__init__()
        self.tool_enabled = True
        self.search_enabled = True
        self.search_results = 5
        self.max_chars = 2000
        self.max_bytes = MAX_BYTES
        self.max_redirects = MAX_REDIRECTS
        self.timeout_s = 15.0
        self.markdown_output = True

    async def initialize(self) -> None:
        self.sync_config()

    def sync_config(self) -> None:
        cfg = load_config(self.get_config())
        self.tool_enabled = cfg.tool_enabled
        self.search_enabled = cfg.search_enabled
        self.search_results = cfg.search_results
        self.max_chars = cfg.max_chars
        self.max_bytes = cfg.max_bytes
        self.max_redirects = cfg.max_redirects
        self.timeout_s = cfg.timeout_s
        self.markdown_output = cfg.markdown_output

    async def ensure_ready(self) -> None:
        self.sync_config()

    async def run_fetch(self, url: str, max_chars=None) -> str:
        """工具与命令共用入口：返回 JSON 字符串。"""
        await self.ensure_ready()
        if not self.tool_enabled:
            return json.dumps({"ok": False, "error": "网页抓取已在插件配置中关闭"}, ensure_ascii=False)
        limit = self.max_chars
        if max_chars not in (None, ""):
            limit = as_int(max_chars, self.max_chars, MIN_CHARS, self.max_chars)
        result = await safe_fetch(
            str(url or ""),
            max_chars=limit,
            max_bytes=self.max_bytes,
            max_redirects=self.max_redirects,
            timeout_s=self.timeout_s,
            markdown=self.markdown_output,
        )
        return json.dumps(result, ensure_ascii=False, default=str)

    async def run_search(self, query: str, limit=None) -> str:
        """联网搜索入口：返回 JSON 字符串。"""
        await self.ensure_ready()
        if not self.search_enabled:
            return json.dumps({"ok": False, "error": "联网搜索已在插件配置中关闭"}, ensure_ascii=False)
        n = self.search_results if limit in (None, "") else as_int(limit, self.search_results, 3, 8)
        result = await search_web(str(query or ""), limit=n, timeout_s=self.timeout_s)
        return json.dumps(result, ensure_ascii=False, default=str)

    def status_text(self) -> str:
        return "\n".join([
            "网页安全抓取与联网搜索（BigRobot WebGuard）状态",
            f"· 抓取工具：{'开' if self.tool_enabled else '关'}；联网搜索：{'开' if self.search_enabled else '关'}"
            f"（每次 {self.search_results} 条）",
            f"· 单次最多返回 {self.max_chars} 字；响应体上限 {self.max_bytes / 1_000_000:.1f} MB；"
            f"最多 {self.max_redirects} 跳重定向；超时 {self.timeout_s:g}s；Markdown 结构输出：{'开' if self.markdown_output else '关'}",
            "· 防护：仅 http/https 公网地址（逐个 IP 校验并固定连接，防 DNS rebinding）、云元数据地址拉黑、重定向逐跳复查、支持网页/PDF/Word/纯文本",
            "· 联网搜索：必应 RSS（兼容 Atom 解析）同样逐跳校验与固定公网 IP 连接，多 IP 共享连接超时预算，结果链接仅保留 http/https",
        ])