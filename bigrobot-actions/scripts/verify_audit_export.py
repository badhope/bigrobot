#!/usr/bin/env python3
"""离线校验 /actions 审计导出文档（JSON 文件或标准输入 `-`）。

用法：
  python3 scripts/verify_audit_export.py export.json
  cat export.json | python3 scripts/verify_audit_export.py -

退出码 0=通过，1=校验失败/读取失败，2=用法错误。
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bigrobot_actions_core.audit import verify_export_document  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] in ("-h", "--help"):
        print("用法：verify_audit_export.py <export.json|->")
        return 2
    try:
        if args[0] == "-":
            raw = sys.stdin.read()
        else:
            raw = pathlib.Path(args[0]).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"读取失败：{exc}")
        return 1
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        print(f"读取失败：不是合法 JSON（{exc}）")
        return 1
    res = verify_export_document(doc)
    if res.get("ok"):
        print(f"校验通过：共 {res.get('checked', 0)} 条记录，Merkle 根 {res.get('merkle_root', '')}")
        return 0
    extra = f"（断点 #{res['broken_at']}）" if res.get("broken_at") else ""
    print(f"校验失败：{res.get('reason', '未知原因')}{extra}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
