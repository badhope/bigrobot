"""依赖清单存在性：本插件只用标准库 + langbot_plugin，requirements.txt 保留为占位说明。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_requirements_file_exists():
    assert (ROOT / "requirements.txt").is_file()