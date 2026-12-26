"""
kg_contract_checker.py — J.1 合同一致性检查器

对比 docs/ 中 SSOT 定义的字段与 kg_engine.py 实际返回字段的一致性。
扫描已知 SSOT 文档中的字段定义，与运行时 graph 返回值对比，报告漂移。

CLI:
  python scripts/governance/kg_contract_checker.py --json
  python scripts/governance/kg_contract_checker.py --strict  # exit 1 if drifts found
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
_SCHEMA_VERSION = "kg_contract_checker.v1"

# Known required fields per SSOT (KNOWLEDGE_GOVERNANCE_AND_GRAPH_DESIGN.md)
_REQUIRED_GRAPH_FIELDS = {
    "graph_type",
    "nodes",
    "edges",
    "relation_profile",
    "built_at",
}

_REQUIRED_NODE_FIELDS = {
    "id",
    "label",
    "type",
}

_REQUIRED_EDGE_FIELDS = {
    "source",
    "target",
    "relation",
}

_REQUIRED_ENGINE_HEALTH_FIELDS = {
    "schema",
    "engine",
    "graph",
    "shape",
    "gate_overview",
}

_REQUIRED_GATE_OVERVIEW_FIELDS = {
    "overall_status",
    "gates",
    "schema",
}


def check_graph_contract(graph: dict) -> list[dict]:
    """Check that graph output conforms to SSOT field contract."""
    drifts = []

    # Top-level fields
    for field in _REQUIRED_GRAPH_FIELDS:
        if field not in graph:
            drifts.append({"level": "error", "type": "missing_top_field", "field": field})

    # Node field check (sample first 3 nodes)
    nodes = graph.get("nodes") or []
    for i, node in enumerate(nodes[:3]):
        for field in _REQUIRED_NODE_FIELDS:
            if field not in node:
                drifts.append({"level": "warn", "type": "missing_node_field", "field": field, "node_index": i})

    # Edge field check (sample first 3 edges)
    edges = graph.get("edges") or []
    for i, edge in enumerate(edges[:3]):
        for field in _REQUIRED_EDGE_FIELDS:
            if field not in edge:
                drifts.append({"level": "error", "type": "missing_edge_field", "field": field, "edge_index": i})

    return drifts


def check_engine_health_contract(engine_health: dict) -> list[dict]:
    """Check engine_health fields conform to SSOT."""
    drifts = []
    for field in _REQUIRED_ENGINE_HEALTH_FIELDS:
        if field not in engine_health:
            drifts.append({"level": "warn", "type": "missing_engine_health_field", "field": field})

    gate_overview = engine_health.get("gate_overview") or {}
    if gate_overview:
        for field in _REQUIRED_GATE_OVERVIEW_FIELDS:
            if field not in gate_overview:
                drifts.append({"level": "warn", "type": "missing_gate_overview_field", "field": field})

    return drifts


def run_contract_check() -> dict:
    """Run the full contract check against live graph and engine health."""
    try:
        from services.knowledge_governance_view_service import _get_graph_with_truth, _engine_health_payload

        graph, _ = _get_graph_with_truth("full", "", "")
    except Exception as exc:
        return {"ok": False, "error": f"Failed to load graph: {exc}", "drifts": []}

    drifts = []
    drifts.extend(check_graph_contract(graph))

    try:
        engine_health = _engine_health_payload(graph, detail="full")
        drifts.extend(check_engine_health_contract(engine_health))
    except Exception as exc:
        drifts.append({"level": "error", "type": "engine_health_load_error", "error": str(exc)})

    errors = [d for d in drifts if d.get("level") == "error"]
    return {
        "schema": _SCHEMA_VERSION,
        "ok": len(errors) == 0,
        "total_drifts": len(drifts),
        "errors": len(errors),
        "warnings": len(drifts) - len(errors),
        "drifts": drifts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="J.1 合同一致性检查器")
    parser.add_argument("--json", action="store_true", dest="emit_json", help="输出 JSON")
    parser.add_argument("--strict", action="store_true", help="有 error 时 exit 1")
    args = parser.parse_args()

    result = run_contract_check()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.strict and not result.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
