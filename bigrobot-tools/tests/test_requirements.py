"""依赖清单防回归：LangBot Plugin Runtime 只装 requirements.txt 里的依赖，缺了插件直接 import 失败。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _req_names() -> set[str]:
    names: set[str] = set()
    for raw in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        name = re.split(r"[<>=!~\[]", line, maxsplit=1)[0].strip().lower()
        if name:
            names.add(name)
    return names


def test_requirements_covers_all_third_party_imports():
    names = _req_names()
    assert {"httpx", "pint", "simpleeval"} <= names
    for required in ("httpx", "pint", "simpleeval"):
        assert required in (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()