"""知识 / 记忆生命周期只读总览：/api/siqqis/knowledge/overview。

聚合真实数据源（不造假、不补 0）：
  - 产品记忆库 memory_bridge.stats()（memories.db）
  - 知识图谱 kg_body.summary_view() + kg_confidence.confidence_profile()
  - 调度状态（memory_mirror / knowledge_graph 最近运行）
  - 9D 记忆 JSON 存储（若本机存在则只读统计；否则诚实 not_integrated）
不提供写入；不自动轮转/删除任何记忆。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter

ENGINE = Path(__file__).resolve().parents[5]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from database.bridges import memory_bridge  # noqa: E402
from scripts.search.kg_confidence import confidence_profile  # noqa: E402
from siqqis_core.services.siqqis import kg_body  # noqa: E402

SCHEMA = "siqqis.knowledge_overview.v1"
DATA_DIR = ENGINE / "data"
GRAPH = DATA_DIR / "knowledge_graph.json"
MANIFEST = DATA_DIR / "knowledge_graph" / "manifest.json"
SCHEDULER_STATE = DATA_DIR / "runtime" / "siqqis_core_scheduler_state.json"
NINE_D_JSON = DATA_DIR / "agent_memory" / "nine_d_memories.json"
MEMORY_INGEST_MAX_AGE_S = 43200
KG_MAX_AGE_S = 86400

router = APIRouter(tags=["siqqis-core"])


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_ts(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _freshness(ts: Any, max_age_s: int) -> dict[str, Any]:
    parsed = _parse_ts(ts)
    if parsed is None:
        return {"state": "unknown", "reason": "timestamp_missing_or_invalid", "age_sec": None, "max_age_sec": max_age_s}
    age = max(0, int((dt.datetime.now(dt.timezone.utc) - parsed).total_seconds()))
    return {"state": "fresh" if age <= max_age_s else "stale", "age_sec": age, "max_age_sec": max_age_s}


def _read_json(path: Path) -> tuple[Any, str | None]:
    if not path.is_file():
        return None, "file_missing"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _memory_block(state: dict[str, Any]) -> dict[str, Any]:
    try:
        raw = memory_bridge.stats()
        stats = {
            "total": int(raw.get("total") or 0),
            "deleted": int(raw.get("deleted") or 0),
            "by_scope": raw.get("by_scope") if isinstance(raw.get("by_scope"), dict) else {},
            "by_kind": raw.get("by_kind") if isinstance(raw.get("by_kind"), dict) else {},
            "by_project": raw.get("by_project") if isinstance(raw.get("by_project"), dict) else {},
        }
        active = stats["total"]
        deleted = stats["deleted"]
        denominator = active + deleted
        deleted_ratio = round(deleted / denominator, 4) if denominator else 0.0
        available, reason = True, None
    except Exception as exc:  # noqa: BLE001
        stats, deleted_ratio = None, None
        available, reason = False, f"{type(exc).__name__}: {exc}"
    last_run = state.get("last_run") if isinstance(state.get("last_run"), dict) else {}
    last_at = state.get("last_memory_mirror_at")
    rotation = {
        "mode": "soft_delete_only",
        "auto_archive": False,
        "note": "当前仅支持软删除；未启用自动归档/清理策略",
        "active": stats["total"] if stats else None,
        "soft_deleted": stats["deleted"] if stats else None,
    }
    return {
        "available": available,
        "reason": reason,
        "stats": stats,
        "deleted_ratio": deleted_ratio,
        "last_ingest": {
            "at": last_at,
            "freshness": _freshness(last_at, MEMORY_INGEST_MAX_AGE_S),
            "run": last_run.get("memory_mirror") if isinstance(last_run.get("memory_mirror"), dict) else None,
        },
        "rotation": rotation,
    }


def _kg_block(state: dict[str, Any]) -> dict[str, Any]:
    summary = kg_body.summary_view(GRAPH, MANIFEST)
    available = bool(summary.get("available"))
    reason = summary.get("reason") if not available else None
    confidence: dict[str, Any] = {
        "usage_policy": "unknown",
        "reason": "graph_missing" if not available else None,
        "coverage": 0.0,
        "ambiguous_ratio": 0.0,
        "total_edges": 0,
        "distribution": {},
    }
    if available:
        graph = kg_body._load_graph(GRAPH) or {}
        edges = [e for e in (graph.get("edges") or []) if isinstance(e, dict)]
        try:
            profile = confidence_profile(edges)
            confidence = {
                "usage_policy": profile.get("usage_policy") or "unknown",
                "reason": profile.get("reason"),
                "coverage": profile.get("coverage"),
                "ambiguous_ratio": profile.get("ambiguous_ratio"),
                "total_edges": profile.get("total_edges"),
                "distribution": profile.get("distribution") or {},
            }
        except Exception as exc:  # noqa: BLE001
            confidence = {**confidence, "reason": f"{type(exc).__name__}: {exc}"}
    last_run = state.get("last_run") if isinstance(state.get("last_run"), dict) else {}
    kg_run = last_run.get("knowledge_graph") if isinstance(last_run.get("knowledge_graph"), dict) else None
    built_at = (kg_run or {}).get("built_at") or summary.get("manifest_built_at") or summary.get("built_at")
    return {
        "available": available,
        "reason": reason,
        "summary": summary,
        "confidence": confidence,
        "last_build": {
            "at": built_at,
            "freshness": _freshness(built_at, KG_MAX_AGE_S),
            "run": kg_run,
        },
    }


def _nine_d_block(path: Path) -> dict[str, Any]:
    base = {
        "available": False,
        "reason": "not_integrated",
        "source": None,
        "total": None,
        "deleted": None,
        "by_dimension": None,
        "by_category": None,
        "pending_sync": None,
        "last_updated_at": None,
        "note": "单发行包未接入 9D 记忆总线（无 nine_d_memories.json）；当前产品记忆库为 memories.db",
    }
    if not path.is_file():
        return base
    raw, err = _read_json(path)
    if err:
        return {**base, "reason": err, "note": "9D 记忆 JSON 不可读", "source": path.name}
    items = raw.get("memories") if isinstance(raw, dict) else raw
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        return {**base, "reason": "invalid_structure", "note": "9D 记忆 JSON 结构不合法", "source": path.name}
    active = [item for item in items if not item.get("deleted_at")]
    by_dim: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    pending = 0
    latest: dt.datetime | None = None
    for item in active:
        dim = str(item.get("dimension") or "unknown")
        cat = str(item.get("category") or "unknown")
        by_dim[dim] = by_dim.get(dim, 0) + 1
        by_cat[cat] = by_cat.get(cat, 0) + 1
        if str(item.get("sync_status") or "") == "pending":
            pending += 1
        parsed = _parse_ts(item.get("updated_at") or item.get("created_at"))
        if parsed and (latest is None or parsed > latest):
            latest = parsed
    return {
        "available": True,
        "reason": None,
        "source": path.name,
        "total": len(active),
        "deleted": len(items) - len(active),
        "by_dimension": by_dim,
        "by_category": by_cat,
        "pending_sync": pending,
        "last_updated_at": latest.isoformat().replace("+00:00", "Z") if latest else None,
        "note": "只读统计；写入仍由外部 9D 总线负责",
    }


def _governance(memory: dict[str, Any], kg: dict[str, Any], nine_d: dict[str, Any]) -> dict[str, Any]:
    warnings: list[str] = []
    if not memory.get("available"):
        warnings.append("memory_unavailable")
    else:
        ingest_fresh = ((memory.get("last_ingest") or {}).get("freshness") or {}).get("state")
        if ingest_fresh == "stale":
            warnings.append("memory_ingest_stale")
    if not kg.get("available"):
        warnings.append("graph_missing")
    else:
        policy = (kg.get("confidence") or {}).get("usage_policy")
        if policy == "candidate_only":
            warnings.append("kg_confidence_candidate_only")
    if not nine_d.get("available"):
        warnings.append(str(nine_d.get("reason") or "nine_d_unavailable"))
    return {
        "warnings": warnings,
        "kg_policy": (kg.get("confidence") or {}).get("usage_policy"),
        "kg_coverage": (kg.get("confidence") or {}).get("coverage"),
        "memory_deleted_ratio": memory.get("deleted_ratio"),
    }


def overview_view() -> dict[str, Any]:
    state_raw, _err = _read_json(SCHEDULER_STATE)
    state = state_raw if isinstance(state_raw, dict) else {}
    memory = _memory_block(state)
    kg = _kg_block(state)
    nine_d = _nine_d_block(NINE_D_JSON)
    return {
        "ok": True,
        "schema": SCHEMA,
        "generated_at": _now_iso(),
        "memory": memory,
        "knowledge_graph": kg,
        "nine_d": nine_d,
        "governance": _governance(memory, kg, nine_d),
    }


@router.get("/api/siqqis/knowledge/overview")
def siqqis_knowledge_overview():
    return overview_view()
