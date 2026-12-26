"""知识治理信号统计 · 母仓只读投影（GET /api/monitor/knowledge-governance/signals/stats）。

服务天体仪「演化待决策」面板头部“信号候选 (N)”徽标（siqqis_evolution_pending.js 的
fetchSignalStats）。字段与业务仓 api.knowledge_governance_endpoints 的同名端点逐键对齐；
数据源直读母仓 <bundle>/data/knowledge_graph/（kg_signal_index / kg_evolution_candidates /
kg_bridge_state / kg_evolution_ledger）——信号引擎与演化桥（ADR-0211）均属母仓域。

2026-09-16 收编：原 8888 侧该端点为 404，面板候选徽标永不显示（数据明明在母仓）。

修改约束:
- 只读投影：绝不触发任何写动作，不生成/不修复数据文件
- 文件缺失/损坏时按业务仓同构语义给 0 / -1，禁止兜底造假
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter

router = APIRouter(prefix="/api/monitor/knowledge-governance", tags=["knowledge-governance"])

_BUNDLE_ROOT = Path(__file__).resolve().parents[4]
_KG_DIR = _BUNDLE_ROOT / "data" / "knowledge_graph"

_SIGNAL_INDEX = _KG_DIR / "kg_signal_index.json"
_CANDIDATES = _KG_DIR / "kg_evolution_candidates.json"
_BRIDGE_STATE = _KG_DIR / "kg_bridge_state.json"
_LEDGER = _KG_DIR / "kg_evolution_ledger.json"


def _load_json(path: Path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


@router.get("/signals/stats")
def get_kg_signals_stats() -> dict:
    """信号引擎统计（ADR-0211 W1-3）· 只读。"""
    stats: dict = {"ok": True}

    # 信号索引统计
    if _SIGNAL_INDEX.exists():
        try:
            index = _load_json(_SIGNAL_INDEX)
            signals = index.get("signals", {})
            stats["signal_count"] = len(signals)
            stats["by_type"] = {}
            stats["by_severity"] = {}
            for sig in signals.values():
                t = sig.get("type", "unknown")
                s = sig.get("severity", "info")
                stats["by_type"][t] = stats["by_type"].get(t, 0) + 1
                stats["by_severity"][s] = stats["by_severity"].get(s, 0) + 1
            stats["schema"] = index.get("schema", "")
            stats["generated_at"] = index.get("generated_at", "")
        except (json.JSONDecodeError, OSError):
            stats["signal_count"] = -1
    else:
        stats["signal_count"] = 0

    # 候选统计
    if _CANDIDATES.exists():
        try:
            cdata = _load_json(_CANDIDATES)
            stats["candidate_count"] = cdata.get("total", 0)
            stats["candidate_by_status"] = cdata.get("by_status", {})
        except (json.JSONDecodeError, OSError):
            stats["candidate_count"] = -1
    else:
        stats["candidate_count"] = 0

    # 桥接统计
    if _BRIDGE_STATE.exists():
        try:
            bs = _load_json(_BRIDGE_STATE)
            stats["bridge_bridged"] = bs.get("total_bridged", 0)
            stats["bridge_last_run"] = bs.get("last_run")
        except (json.JSONDecodeError, OSError):
            stats["bridge_bridged"] = -1
    else:
        stats["bridge_bridged"] = 0
        stats["bridge_last_run"] = None

    # 台账统计
    if _LEDGER.exists():
        try:
            ledger = _load_json(_LEDGER)
            stats["ledger_total"] = ledger.get("total", 0)
            stats["ledger_by_status"] = ledger.get("by_status", {})
        except (json.JSONDecodeError, OSError):
            stats["ledger_total"] = -1
    else:
        stats["ledger_total"] = 0

    return stats


# ADR-0022 · A 类能力声明
# 能力自登记（2026-09-19 · C4 补登记）：探针报 registered_routes 未在 manifest——
# 本文件为 2026-09-16 收编的只读投影路由，补自登记使 capability 全量重建后不蒸发。
__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "knowledge_governance_router",
            "file": "siqqis_core/src/siqqis_core/api/knowledge_governance_router.py",
            "type": "router",
            "tier": "auxiliary",
            "health_probe": {
                "method": "file_exists",
                "target": "siqqis_core/src/siqqis_core/api/knowledge_governance_router.py",
            },
            "upstream": [],
            "downstream": ["/api/monitor/knowledge-governance/signals/stats"],
            "adr_trace": ["ADR-0021", "ADR-0022"],
            "sop_ref": "docs/sop/UNDECLARED_CAPABILITIES_SOP.md",
            "notes": "天体仪「演化待决策」面板信号候选徽标只读投影（2026-09-16 收编）；C4 补登记 2026-09-19。",
            "related_routes": ["/api/monitor/knowledge-governance/signals/stats"],
        }
    ],
}