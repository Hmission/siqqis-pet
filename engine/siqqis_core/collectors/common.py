# D-FORMAT:v1
"""采集器通用工具 — JSON 文件读取（仅用于采集阶段的原始数据源读取）。"""

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"
GOV_DIR = DATA_DIR / "governance"

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "collector_common_utils",
            "type": "function",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/collectors/common.py"},
            "upstream": ["data/governance/"],
            "downstream": ["maturity_711_collector", "config/capability_manifest.json"],
        }
    ],
}


def read_json_source(path: Path) -> dict:
    """读取 JSON 源文件。文件不存在时返回空 dict。仅限采集器内部使用。"""
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl_source(path: Path, tail: int = 0) -> list[dict]:
    """读取 JSONL 源文件。tail>0 时只读最后 N 行。"""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").strip().split("\n")
    if tail > 0:
        lines = lines[-tail:]
    results = []
    for line in lines:
        if line.strip():
            try:
                results.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return results
