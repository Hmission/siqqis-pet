"""感知层数据收集器 — 汇聚系统自感知信号。

职责：聚合 cursor_health / known_pitfalls / token_budget 等信号，
供 skill_tree_scan.py 感知维度评分使用。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _safe_read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _collect_perception() -> Dict[str, Any]:
    """采集系统感知信号。返回包含 known_pitfalls / token_budget / cursor_returns 的快照。"""
    cursor_health = _safe_read_json(BASE_DIR / "data" / "governance" / "cursor_health.json", {})
    router_state = _safe_read_json(BASE_DIR / "data" / "agent_router_state.json", {})
    metrics = _safe_read_json(BASE_DIR / "data" / "governance" / "latest_check.json", {})

    known_pitfalls: list = router_state.get("known_pitfalls", [])
    token_budget: dict = router_state.get("token_budget", {})
    cursor_returns: int = cursor_health.get("total_returns", 0)

    return {
        "known_pitfalls_count": len(known_pitfalls),
        "known_pitfalls": known_pitfalls[:5],
        "token_budget": token_budget,
        "cursor_returns": cursor_returns,
        "gov_score": metrics.get("governance_score"),
    }


if __name__ == "__main__":
    import sys

    result = _collect_perception()
    print(json.dumps(result, ensure_ascii=False, indent=2))
