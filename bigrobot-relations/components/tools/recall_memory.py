"""LLM 工具 recall_memory：按关键词召回当前会话内的群友印象 / 群备注。"""
from __future__ import annotations

import json

from langbot_plugin.api.definition.components.tool.tool import Tool

from main import _session_identity


class RecallMemory(Tool):
    async def call(self, params, session, query_id):
        try:
            data = params if isinstance(params, dict) else {}
            query = str(data.get("query") or "").strip()
            if not query:
                return json.dumps({"ok": False, "error": "query 不能为空"}, ensure_ascii=False)
            try:
                limit = int(data.get("limit") or 6)
            except (TypeError, ValueError):
                limit = 6
            scope, _uid, _ = _session_identity(session)
            if not scope:
                return json.dumps({"ok": False, "error": "拿不到当前会话范围"}, ensure_ascii=False)
            return await self.plugin.recall_memories_tool(scope, query, limit)
        except Exception as exc:  # noqa: BLE001
            return json.dumps(
                {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]},
                ensure_ascii=False,
            )
