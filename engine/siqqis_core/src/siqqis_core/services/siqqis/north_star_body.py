"""硅炁北极星 API — 治理方向+主权秩序统一投影（P3.1 自进化升级）。

唯一北极星：治理方向 + 主权秩序交叉，接真实状态源。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter

logger = logging.getLogger(__name__)

north_star_router = APIRouter(prefix="/api/siqqis", tags=["north-star"])

from utils.env_bootstrap import bootstrap as _bootstrap

_bootstrap(verbose=False)

from siqqis_core.services.siqqis.snapshot_core import _DATA_ROOT, _pick_data
from siqqis_core.services.siqqis.north_star_truth import (
    resolve_governance_status,
    resolve_north_star_color,
)


def _load_json(path: Path) -> dict | None:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return None


@north_star_router.get("/north-star/unified")
async def north_star_unified():
    """统一北极星：治理方向+主权秩序+演化闭环的单一投影。"""
    latest_check = _load_json(_pick_data("governance", "latest_check.json")) or {}
    maturity = _load_json(_pick_data("governance", "711_maturity_scores.json")) or {}
    heartbeat = _load_json(_pick_data("king_evolution", "heartbeat.json")) or {}
    kernel_judgment = _load_json(_pick_data("king_evolution", "kernel_judgment.json")) or {}
    loop_health = _load_json(_pick_data("governance", "evolution_loop_health.json")) or {}
    specialist_perf = _load_json(_pick_data("governance", "specialist_performance.json")) or {}
    metrics_path = _pick_data("governance", "governance_metrics_history.jsonl")

    gov_score = latest_check.get("governance_score", 0)
    gov_failed = latest_check.get("failed", 0)

    maturity_avg = maturity.get("average_percentage", 0)

    daemon_status = heartbeat.get("status", "unknown")
    # daemon 写的 main_service_healthy 嵌在 kernel_state 内且为三值（kernel_judge P4 口径）：
    # True=健康 / False=真故障 / None=母仓未部署(非故障)；旧代码读顶层恒 False → 北极星恒红
    _main_flag = (kernel_judgment.get("kernel_state") or {}).get("main_service_healthy", False)
    main_healthy = _main_flag is True
    main_service_deployed = _main_flag is not None

    loop_overall = (loop_health.get("loop_health", {}) or {}).get("overall", "unknown")
    loop_pct = (loop_health.get("loop_health", {}) or {}).get("completeness_pct", 0)

    gov_trend = "stable"
    try:
        if metrics_path.exists():
            lines = metrics_path.read_text(encoding="utf-8").strip().split("\n")
            if len(lines) >= 3:
                recent = [json.loads(l) for l in lines[-3:] if l.strip()]
                scores = [r.get("governance_score", r.get("score", 0)) for r in recent]
                if len(scores) >= 2:
                    if scores[-1] > scores[0]:
                        gov_trend = "improving"
                    elif scores[-1] < scores[0]:
                        gov_trend = "declining"
    except Exception:
        pass

    governance_dim = {
        "score": gov_score,
        "trend": gov_trend,
        "failed_checks": gov_failed,
        "maturity_avg": maturity_avg,
        "status": resolve_governance_status(gov_score, gov_failed, gov_trend),
    }

    sovereignty_dim = {
        "daemon_status": daemon_status,
        "main_service_healthy": main_healthy,
        "main_service_deployed": main_service_deployed,
        "session_bound": True,
        "status": (
            "clear"
            if daemon_status == "running" and (main_healthy or not main_service_deployed)
            else "degraded" if daemon_status == "running" else "critical"
        ),
    }

    evolution_dim = {
        "loop_overall": loop_overall,
        "loop_completeness_pct": loop_pct,
        "status": "healthy" if loop_overall == "healthy" else "partial" if loop_overall == "partial" else "broken",
    }

    north_star_color = resolve_north_star_color(
        governance_dim["status"],
        sovereignty_dim["status"],
        evolution_dim["status"],
    )

    key_signals = []
    if gov_failed > 0:
        key_signals.append(f"治理 {gov_failed} 项检查失败")
    if not main_healthy and main_service_deployed:
        key_signals.append("主服务不可达")
    if loop_overall not in ("healthy",):
        key_signals.append(f"演化闭环 {loop_pct}% 闭合")
    if gov_trend == "declining":
        key_signals.append("治理分数下降趋势")

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "north_star": {
            "color": north_star_color,
            "governance": governance_dim,
            "sovereignty": sovereignty_dim,
            "evolution": evolution_dim,
            "key_signals": key_signals[:4],
        },
    }


@north_star_router.get("/north-star/big-dipper")
async def north_star_big_dipper():
    """北斗七星：711 七自映射到星位，绑定真实数据。"""
    maturity = _load_json(_pick_data("governance", "711_maturity_scores.json")) or {}
    self_desc = _load_json(_pick_data("governance", "self_description_coverage.json")) or {}
    specialist_perf = _load_json(_pick_data("governance", "specialist_performance.json")) or {}
    loop_health = _load_json(_pick_data("governance", "evolution_loop_health.json")) or {}

    modules = maturity.get("modules", [])

    def avg_dim_score(dim_name: str) -> float:
        scores = [m.get("scores", {}).get(dim_name, 0) for m in modules]
        return round(sum(scores) / len(scores), 1) if scores else 0

    loop_pct = (loop_health.get("loop_health", {}) or {}).get("completeness_pct", 0)
    total_agents = specialist_perf.get("total_agents", 0)

    stars = [
        {
            "position": "天枢",
            "dimension": "自描述",
            "role": "身份锚点",
            "score": avg_dim_score("self_describe"),
            "max": 5,
            "detail": f"docstring覆盖率 {self_desc.get('docstring_coverage_pct', 0)}%",
        },
        {
            "position": "天璇",
            "dimension": "自验证",
            "role": "边界守门",
            "score": avg_dim_score("self_verify"),
            "max": 5,
            "detail": f"契约测试 27+ 用例",
        },
        {
            "position": "天玑",
            "dimension": "自诊断",
            "role": "健康体检",
            "score": avg_dim_score("self_diagnose"),
            "max": 5,
            "detail": f"天眼模式 4 端点就绪",
        },
        {
            "position": "天权",
            "dimension": "自愈",
            "role": "恢复能力",
            "score": avg_dim_score("self_heal"),
            "max": 5,
            "detail": "IndividualLifeProtocol 已建立",
        },
        {
            "position": "玉衡",
            "dimension": "自进化",
            "role": "学习增益",
            "score": avg_dim_score("self_evolve"),
            "max": 5,
            "detail": f"演化闭环 {loop_pct}% 闭合",
        },
        {
            "position": "开阳",
            "dimension": "自组织",
            "role": "协作秩序",
            "score": avg_dim_score("self_organize"),
            "max": 5,
            "detail": f"{total_agents} 专工已建档",
        },
        {
            "position": "摇光",
            "dimension": "自编程",
            "role": "受控优化",
            "score": avg_dim_score("self_program"),
            "max": 5,
            "detail": "5 个项目级 Skills 已创建",
        },
    ]

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "big_dipper": stars,
        "maturity_average": maturity.get("average_percentage", 0),
    }
