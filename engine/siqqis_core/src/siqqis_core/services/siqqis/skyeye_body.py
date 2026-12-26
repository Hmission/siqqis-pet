"""硅炁天眼模式 API — 全局俯瞰九链健康 + 跨链桥 + 热点定位。

P1.3 自诊断升级：为前端天眼面板提供结构化诊断数据。
"""

from __future__ import annotations

import json
import logging
import threading
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter

from utils.env_bootstrap import bootstrap as _bootstrap

_bootstrap(verbose=False)

from siqqis_core.services.siqqis.snapshot_core import _DATA_ROOT, _pick_data

logger = logging.getLogger(__name__)

skyeye_router = APIRouter(prefix="/api/siqqis", tags=["skyeye"])

CANONICAL_CHAIN_IDS = [
    "intelligence",
    "trust",
    "cognitive",
    "governance",
    "evolution",
    "business",
    "observable",
    "dev",
    "infra",
]

CANONICAL_BRIDGE_TYPES = [
    "trust_gate",
    "audit_trail",
    "governance_eval",
    "evolution_drive",
    "business_feedback",
    "cognitive_sync",
]


def _load_json(path: Path) -> dict | list | None:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("天眼: 读取 %s 失败: %s", path, e)
    return None


def _build_skyeye_overview():
    """天眼模式：全局态势一页纸（构建器；路由层加 60s 请求内缓存）。"""
    latest_check = _load_json(_pick_data("governance", "latest_check.json")) or {}
    maturity = _load_json(_pick_data("governance", "711_maturity_scores.json")) or {}
    decoupling = _load_json(_pick_data("governance", "decoupling_metrics.json")) or {}
    system_state = _load_json(_pick_data("agent_inbox", "system_state.json")) or {}
    self_desc = _load_json(_pick_data("governance", "self_description_coverage.json")) or {}
    heartbeat = _load_json(_pick_data("king_evolution", "heartbeat.json")) or {}

    gov_score = latest_check.get("governance_score", 0)
    passed = latest_check.get("passed", 0)
    failed = latest_check.get("failed", 0)
    total = latest_check.get("total_checks", 0)

    checks = latest_check.get("checks", {})
    failed_items = []
    if isinstance(checks, dict):
        failed_items = [
            {"name": k, "detail": v.get("detail", "")}
            for k, v in checks.items()
            if isinstance(v, dict) and v.get("status") == "fail"
        ]
    elif isinstance(checks, list):
        failed_items = [
            {"name": c.get("name", ""), "detail": c.get("detail", "")}
            for c in checks
            if isinstance(c, dict) and c.get("status") == "fail"
        ]

    chain_scores = {}
    bridge_health = {}
    _genome = None
    try:
        from siqqis_core.src.siqqis_core.services.kernel_orrery_service import (
            build_capability_genome,
            compute_chain_scores_ssot,
            compute_ui_bridge_scores,
        )

        _genome = build_capability_genome()
        chain_scores = compute_chain_scores_ssot(_genome)
        bridge_health = compute_ui_bridge_scores(_genome)
    except Exception:
        for cid in CANONICAL_CHAIN_IDS:
            chain_scores[cid] = {"score": 0, "status": "unknown"}
        for bt in CANONICAL_BRIDGE_TYPES:
            bridge_health[bt] = {"score": 0, "status": "unknown"}

    data_continuity_note = (
        "会话记忆、门禁审计等为事件/会话驱动：无专工在岗时写入非连续属正常。"
        "硅炁守护会约每30分钟心跳 runtime 指标、约每20分钟触碰当日会话文件（若已存在）。"
    )
    observable_data_classes: dict[str, str] = {}
    if _genome:
        for n in _genome.get("nodes") or []:
            if n.get("group") == "observable" and isinstance(n.get("id"), str):
                observable_data_classes[str(n["id"])] = str(n.get("data_class") or "")

    weakest_chain = None
    weakest_score = 100
    for cid, cdata in chain_scores.items():
        s = cdata.get("score") if isinstance(cdata, dict) else None
        if s is None:
            continue  # 不参与评分（out_of_scope/pending_integration）的链不竞争「最弱」
        if s < weakest_score:
            weakest_score = s
            weakest_chain = cid

    # score=None 语义＝不参与评分（ADR-0376 部署形态表驱动 · 未部署≠故障），不计入 health 计数
    healthy_bridges = sum(
        1 for b in bridge_health.values()
        if isinstance(b, dict) and (b.get("score") or 0) >= 60
    )

    hotspots = []
    if weakest_chain:
        hotspots.append(
            {
                "type": "weakest_chain",
                "chain": weakest_chain,
                "score": weakest_score,
            }
        )
    for item in failed_items[:3]:
        # detail 可能是字符串/列表/对象（治理检查会塞结构化证据）；写死 [:100] 会在非字符串上
        # 抛 KeyError: slice —— 2026-11-24 实测该端点间歇 500 的根因（取决于 checks 内容）。
        _detail = item.get("detail")
        if isinstance(_detail, str):
            _detail = _detail[:100]
        elif isinstance(_detail, (list, tuple)):
            _detail = list(_detail)[:5]
        elif isinstance(_detail, dict):
            _detail = {k: _detail[k] for k in list(_detail)[:8]}
        hotspots.append(
            {
                "type": "governance_failure",
                "name": item.get("name") or "",
                "detail": _detail,
            }
        )

    pending_count = system_state.get("pending_count", 0)
    daemon_status = heartbeat.get("status", "unknown")

    maturity_avg = maturity.get("average_percentage", 0)
    maturity_modules = maturity.get("module_count", 0)

    decoupling_overall = decoupling.get("overall_score", 0)
    reverse_deps = len(decoupling.get("reverse_dependency_violations", []))

    desc_coverage = self_desc.get("docstring_coverage_pct", 0)

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "governance": {
            "score": gov_score,
            "passed": passed,
            "failed": failed,
            "total": total,
            "failed_items": failed_items,
        },
        "nine_chains": chain_scores,
        "bridges": {
            "healthy": healthy_bridges,
            "total": len(CANONICAL_BRIDGE_TYPES),
            "details": bridge_health,
        },
        "hotspots": hotspots,
        "maturity_711": {
            "average_pct": maturity_avg,
            "module_count": maturity_modules,
        },
        "decoupling": {
            "overall": decoupling_overall,
            "reverse_violations": reverse_deps,
        },
        "self_description": {
            "coverage_pct": desc_coverage,
        },
        "daemon": {
            "status": daemon_status,
        },
        "inbox_pending": pending_count,
        "weakest_chain": weakest_chain,
        "data_continuity_note": data_continuity_note,
        "observable_data_classes": observable_data_classes,
    }


_skyeye_cache_lock = threading.Lock()
_skyeye_cache: dict = {"ts": 0.0, "payload": None}
_SKYEYE_CACHE_TTL_SEC = 60.0


def _reset_skyeye_cache() -> None:
    with _skyeye_cache_lock:
        _skyeye_cache["ts"] = 0.0
        _skyeye_cache["payload"] = None


@skyeye_router.get("/skyeye")
async def skyeye_overview():
    """天眼模式：全局态势一页纸（60s 请求内缓存，深拷贝返回）。"""
    now = time.time()
    with _skyeye_cache_lock:
        cached = _skyeye_cache["payload"]
        if cached is not None and now - _skyeye_cache["ts"] < _SKYEYE_CACHE_TTL_SEC:
            return deepcopy(cached)
    payload = _build_skyeye_overview()
    with _skyeye_cache_lock:
        _skyeye_cache["ts"] = now
        _skyeye_cache["payload"] = payload
    return deepcopy(payload)


@skyeye_router.get("/skyeye/chains")
async def skyeye_chains_detail():
    """天眼：九链详细分数与子节点。"""
    try:
        from siqqis_core.src.siqqis_core.services.kernel_orrery_service import build_capability_genome

        genome = build_capability_genome()
        return {"chains": genome}
    except Exception as e:
        return {"chains": {}, "error": str(e)}


@skyeye_router.get("/skyeye/bridges")
async def skyeye_bridges_detail():
    """天眼：六类规范桥详细状态。"""
    try:
        from siqqis_core.src.siqqis_core.services.kernel_orrery_service import (
            build_capability_genome,
            compute_ui_bridge_scores,
        )

        genome = build_capability_genome()
        bridges = compute_ui_bridge_scores(genome)
        return {"bridges": bridges}
    except Exception as e:
        return {"bridges": {}, "error": str(e)}


@skyeye_router.get("/skyeye/declaration-drift")
async def skyeye_declaration_drift():
    """声明漂移 / 假稳识别聚合（消费 pseudo_stability_report.json）。"""
    raw = _load_json(_pick_data("governance", "pseudo_stability_report.json"))
    if not isinstance(raw, dict) or raw.get("type") != "pseudo_stability_report":
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "total": 0,
            "by_category": {},
            "by_severity": {},
            "top_drifts": [],
            "note": "pseudo_stability_report.json 缺失或未生成；运行 scripts/governance/pseudo_stability_probe.py",
        }
    items = raw.get("drift_items") or []
    summary = raw.get("summary") or {}
    top_drifts = [
        {
            "id": it.get("drift_id"),
            "severity": it.get("severity"),
            "category": it.get("category"),
        }
        for it in items[:8]
        if isinstance(it, dict)
    ]
    return {
        "timestamp": raw.get("generated_at") or datetime.now(timezone.utc).isoformat(),
        "total": summary.get("total", len(items)),
        "by_category": summary.get("by_category", {}),
        "by_severity": summary.get("by_severity", {}),
        "top_drifts": top_drifts,
    }


@skyeye_router.get("/skyeye/diagnostics")
async def skyeye_diagnostics():
    """天眼：综合诊断信号（解耦/日志/覆盖率/711/收件箱）。"""
    raw_decoupling = _load_json(_pick_data("governance", "decoupling_metrics.json"))
    raw_system_state = _load_json(_pick_data("agent_inbox", "system_state.json"))
    raw_maturity = _load_json(_pick_data("governance", "711_maturity_scores.json"))
    raw_self_desc = _load_json(_pick_data("governance", "self_description_coverage.json"))
    decoupling = raw_decoupling or {}
    system_state = raw_system_state or {}
    maturity = raw_maturity or {}
    self_desc = raw_self_desc or {}

    signals = []

    reverse_deps = decoupling.get("reverse_dependency_violations", [])
    if reverse_deps:
        signals.append(
            {
                "id": "reverse_deps",
                "severity": "warning" if len(reverse_deps) <= 10 else "high",
                "label": f"{len(reverse_deps)} 条反向依赖违规",
                "details": reverse_deps[:5],
            }
        )

    log_warnings = system_state.get("log_warnings", [])
    if log_warnings:
        signals.append(
            {
                "id": "log_health",
                "severity": "warning",
                "label": f"{len(log_warnings)} 个日志告警",
                "details": log_warnings[:5],
            }
        )

    modules = maturity.get("modules", [])
    low_score_modules = [m for m in modules if m.get("percentage", 100) < 80]
    if low_score_modules:
        signals.append(
            {
                "id": "low_maturity",
                "severity": "warning",
                "label": f"{len(low_score_modules)} 个模块 711 成熟度 < 80%",
                "details": [{"module": m["module_id"], "pct": m["percentage"]} for m in low_score_modules],
            }
        )

    desc_missing = self_desc.get("missing_count", 0)
    if desc_missing > 20:
        signals.append(
            {
                "id": "self_desc_gap",
                "severity": "info",
                "label": f"{desc_missing} 个文件缺失 docstring",
            }
        )

    sources = {
        "decoupling_metrics.json": raw_decoupling is not None,
        "system_state.json": raw_system_state is not None,
        "711_maturity_scores.json": raw_maturity is not None,
        "self_description_coverage.json": raw_self_desc is not None,
    }
    if not signals:
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "signal_count": 0,
            "signals": [],
            "sources_available": sources,
            "empty_reason": "no_data_yet" if not any(sources.values()) else "not_applicable",
        }
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "signal_count": len(signals),
        "signals": signals,
        "sources_available": sources,
    }


@skyeye_router.get("/skyeye/blast")
async def skyeye_blast(
    target: str = "",
    direction: str = "downstream",
    depth: int = 3,
):
    """天眼爆炸半径：改一行代码，立刻看到影响全貌。

    Query params:
      target   - 文件路径 / 关键词
      direction - downstream（默认）/ upstream / both
      depth    - BFS 最大跳数，默认 3
    """
    if not target:
        return {"error": "缺少 target 参数", "usage": "/skyeye/blast?target=<path>&direction=downstream&depth=3"}

    if direction not in ("downstream", "upstream", "both"):
        direction = "downstream"
    depth = max(1, min(depth, 6))

    try:
        from scripts.search.knowledge_graph_query import load_graph, GraphEngine

        data = load_graph()
        if not data:
            return {"error": "知识图谱不存在或为空，请先运行 build_all_indexes.py --only graph"}

        engine = GraphEngine(data)
        result = engine.blast_radius(target, direction=direction, max_depth=depth)

        if "error" in result:
            return result

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "target": result["root"],
            "target_meta": result["root_meta"],
            "direction": result["direction"],
            "max_depth": result["max_depth"],
            "total_affected": result["total_affected"],
            "by_depth": result["by_depth"],
            "dimension_summary": result["dimension_summary"],
            "module_summary": result["module_summary"],
        }
    except Exception as e:
        logger.exception("skyeye blast 查询失败")
        return {"error": str(e)}
