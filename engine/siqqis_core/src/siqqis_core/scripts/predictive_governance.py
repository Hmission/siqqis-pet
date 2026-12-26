# D-FORMAT:v1
"""
预见性治理引擎 — Wave 49

从 711 历史、feedback_events、gate_stats 计算趋势，识别 declining 模块并写入 agent_inbox。

Usage:
    python -m siqqis_core.src.siqqis_core.scripts.predictive_governance --days 7
    # 或（若 siqqis_core 已安装）: python -m siqqis_core.scripts.predictive_governance --days 7

修改前置条件:
- Wave 49.3: SiqqisCoreDataService.get_711_history 可用
- Wave 49.2: feedback_analyzer trend 子命令可用
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger(__name__)


def _linear_regression_slope(points: List[Tuple[float, float]]) -> float:
    """线性回归斜率。points = [(x, y), ...]，返回 slope。"""
    n = len(points)
    if n < 2:
        return 0.0
    sum_x = sum(p[0] for p in points)
    sum_y = sum(p[1] for p in points)
    sum_xy = sum(p[0] * p[1] for p in points)
    sum_x2 = sum(p[0] ** 2 for p in points)
    denom = n * sum_x2 - sum_x * sum_x
    if abs(denom) < 1e-10:
        return 0.0
    return (n * sum_xy - sum_x * sum_y) / denom


def _get_data_service():
    from siqqis_core.data_service import SiqqisCoreDataService

    return SiqqisCoreDataService()


def _get_feedback_trends(days: int) -> Dict[str, Dict[str, float]]:
    """调用 feedback_analyzer trend，返回 {agent_id: {hallucination_rate_trend, deviation_rate_trend, total_trend}}。"""
    try:
        from siqqis_core.scripts.feedback_analyzer import FeedbackAnalyzer

        analyzer = FeedbackAnalyzer()
        return analyzer.trend(days=days)
    except Exception as e:
        logger.debug("feedback trend 不可用: %s", e)
        return {}


def analyze_trends(days: int = 7, write_inbox: bool = True) -> dict:
    """分析 711、feedback、gate_stats 的 7 日趋势，识别 declining 模块。

    返回: {
        "period_days": int,
        "711": {"modules": {module_id: {"slope": float, "status": "stable"|"declining"}}, "declining": [str]},
        "feedback": {agent_id: {...}},
        "gate_stats": {"slope": float, "status": str},
        "declining_modules": [str],  # 所有 declining 的 module/agent 列表
    }
    """
    result: Dict[str, Any] = {
        "period_days": days,
        "711": {"modules": {}, "declining": []},
        "feedback": {},
        "gate_stats": {"slope": 0.0, "status": "stable"},
        "declining_modules": [],
    }
    try:
        svc = _get_data_service()

        # 1. 711 历史
        history_711 = svc.get_711_history(days=days)
        if history_711:
            module_scores: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
            for i, day_data in enumerate(history_711):
                x = float(i)
                for m in day_data.get("modules", []):
                    mid = m.get("module_id") or "unknown"
                    scores = m.get("scores") or {}
                    vals = [
                        scores.get(k, 0)
                        for k in [
                            "self_describe",
                            "self_verify",
                            "self_diagnose",
                            "self_heal",
                            "self_evolve",
                            "self_organize",
                            "self_program",
                        ]
                    ]
                    score = sum(vals) / 7 * 20 if vals else 0  # 0-100
                    module_scores[mid].append((x, score))
            for mid, points in module_scores.items():
                slope = _linear_regression_slope(points)
                status = "declining" if slope < -2 else "stable"
                result["711"]["modules"][mid] = {"slope": round(slope, 2), "status": status}
                if status == "declining":
                    result["711"]["declining"].append(mid)
                    result["declining_modules"].append(f"711:{mid}")

        # 2. feedback 趋势（来自 feedback_analyzer.trend）
        fb_trends = _get_feedback_trends(days)
        result["feedback"] = fb_trends
        for agent_id, trends in fb_trends.items():
            hall_slope = trends.get("hallucination_rate_trend", 0)
            dev_slope = trends.get("deviation_rate_trend", 0)
            if hall_slope > 0.02 or dev_slope > 0.02:  # 幻觉率/偏差率上升趋势
                result["declining_modules"].append(f"feedback:{agent_id}")

        # 3. gate_stats 历史
        try:
            gate_history = svc.get_history("gate_stats", hours=days * 24)
            if gate_history:
                points = []
                for i, row in enumerate(gate_history):
                    data = row.get("data") or {}
                    total = data.get("total_gates", 0) or 1
                    blocked = data.get("blocked", 0)
                    pass_rate = (total - blocked) / total * 100 if total > 0 else 100
                    points.append((float(i), pass_rate))
                slope = _linear_regression_slope(points)
                result["gate_stats"] = {
                    "slope": round(slope, 2),
                    "status": "declining" if slope < -2 else "stable",
                }
                if slope < -2:
                    result["declining_modules"].append("gate_stats")
        except Exception as e:
            logger.debug("gate_stats 历史不可用: %s", e)

        if write_inbox and result.get("declining_modules"):
            _write_inbox_alerts(result["declining_modules"])
        return result
    except Exception as e:
        logger.exception("analyze_trends 失败: %s", e)
        result["error"] = str(e)
        return result


def _write_inbox_alerts(declining_modules: List[str]) -> None:
    """对 declining 模块写入 agent_inbox 预警。"""
    if not declining_modules:
        return
    try:
        from scripts.agent.agent_inbox_utils import write_message
    except ImportError:
        from scripts.agent.agent_inbox_utils import write_message
    for mod in declining_modules:
        try:
            write_message(
                source="predictive_governance",
                title=f"预见性治理：{mod} 趋势下降",
                body=f"模块 {mod} 近 7 日趋势为 declining，建议关注并排查根因。",
                priority="high",
                dedup_key=f"predictive_{mod.replace(':', '_')}",
            )
        except Exception as e:
            logger.warning("写入 inbox 失败 %s: %s", mod, e)


def _main() -> None:
    parser = argparse.ArgumentParser(description="预见性治理引擎")
    parser.add_argument("--days", type=int, default=7, help="分析天数")
    parser.add_argument("--no-inbox", action="store_true", help="不写入 agent_inbox")
    args = parser.parse_args()

    out = analyze_trends(days=args.days, write_inbox=not args.no_inbox)
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    _main()
