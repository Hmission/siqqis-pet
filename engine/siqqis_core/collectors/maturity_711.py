# D-FORMAT:v1
"""711 成熟度采集器 — 复用 calc_711_maturity 逻辑，结果写 SQL。"""

import sys
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "maturity_711_collector",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/collectors/maturity_711.py"},
            "upstream": ["config/governance_policy.json"],
            "downstream": ["data/governance/metrics_history.jsonl"],
        }
    ],
}


def collect() -> tuple[float, dict]:
    """执行 711 成熟度计算并返回 (score, data)。"""
    sys.path.insert(0, str(BASE_DIR))
    from scripts.governance.calc_711_maturity import evaluate_all

    result = evaluate_all()
    score = result.get("average_percentage", 0)
    return score, result
