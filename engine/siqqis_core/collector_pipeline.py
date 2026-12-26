# D-FORMAT:v1
"""
SIQQIS_CORE 统一采集流水线 — 一次调用完成所有指标的采集+计算+入库。

用法:
    # Python
    from siqqis_core.collector_pipeline import SiqqisCoreCollectorPipeline
    pipeline = SiqqisCoreCollectorPipeline()
    results = pipeline.run()

    # CLI
    python -m siqqis_core.collector_pipeline --all
    python -m siqqis_core.collector_pipeline --stages maturity_711 efficiency
"""

import logging
import time
from datetime import datetime
from typing import Dict, List, Optional

from siqqis_core.data_service import siqqis_core_data
from siqqis_core.collectors.common import read_json_source, GOV_DIR

logger = logging.getLogger(__name__)

STAGE_TIMEOUT_SECONDS = 30


def _collect_efficiency() -> tuple[float, dict]:
    from siqqis_core.collectors.common import read_json_source, GOV_DIR

    data = read_json_source(GOV_DIR / "efficiency_scorecard.json")
    if not data:
        return 0, {}
    return data.get("overall", 0), data


def _collect_gate_stats() -> tuple[float, dict]:
    data = read_json_source(GOV_DIR / "gate_stats.json")
    if not data:
        return 0, {}
    total = data.get("total_gates", 0)
    return min(total, 100), data


def _collect_cursor_health() -> tuple[float, dict]:
    data = read_json_source(GOV_DIR / "cursor_health.json")
    if not data:
        return 0, {}
    health_score = data.get("composite_score", data.get("overall", 0))
    return health_score, data


def _collect_thinking_quality() -> tuple[float, dict]:
    data = read_json_source(GOV_DIR / "thinking_quality.json")
    if not data:
        return 0, {}
    total = data.get("total_score", data.get("overall", 0))
    return total, data


def _collect_skill_tree() -> tuple[float, dict]:
    data = read_json_source(GOV_DIR / "skill_tree_scores.json")
    if not data:
        return 0, {}
    # 2026-09-06 评分体检（ADR-0376）键名修正：写方 skill_tree_scan 输出的是
    # total_score / max_score / health_pct，本采集器始终读 overall_score / composite
    # （两个键都不存在）→ 每小时把技能树当 0 分入库，属「天体仪数据全 0」
    # 键名漂移同族。分数口径对齐其他 stage：统一用 0-100 的 health_pct。
    return float(data.get("health_pct") or 0), data


def _collect_decoupling() -> tuple[float, dict]:
    data = read_json_source(GOV_DIR / "decoupling_metrics.json")
    if not data:
        return 0, {}
    score = data.get("decoupling_score", data.get("overall", 0))
    return score, data


def _collect_event_health() -> tuple[float, dict]:
    """Wave 47: 事件系统健康采集。最近 1h 有事件且错误率<5% 得满分。"""
    try:
        from datetime import timedelta
        from events.collector import get_collector
        from events.models import EventFilter, EventLevel

        collector = get_collector()
        stats = collector.get_stats()
        total_events = stats.get("total_emitted", 0)
        by_level = stats.get("by_level") or {}
        errors = by_level.get("error", 0) + by_level.get("critical", 0)

        now = datetime.now()
        one_hour_ago = now - timedelta(hours=1)
        ev_filter = EventFilter(start_time=one_hour_ago, end_time=now)
        recent = collector.store.query(filter=ev_filter, limit=10000)
        recent_count = len(recent)
        recent_errors = sum(1 for e in recent if e.level in (EventLevel.ERROR, EventLevel.CRITICAL))
        error_rate = recent_errors / recent_count if recent_count > 0 else 0
        last_event_time = max((e.timestamp.isoformat() for e in recent), default=None)

        if recent_count > 0 and error_rate < 0.05:
            score = 100.0
        elif recent_count == 0:
            score = 0.0
        else:
            score = max(0, 100 - (error_rate - 0.05) * 500)

        data = {
            "total_events": total_events,
            "errors": errors,
            "last_event_time": last_event_time,
            "recent_1h_count": recent_count,
            "recent_1h_errors": recent_errors,
            "error_rate": round(error_rate, 4),
        }
        return score, data
    except Exception as e:
        logger.debug("event_health 采集失败: %s", e)
        return 0, {}


def _collect_predictive() -> tuple[float, dict]:
    """Wave 49: 预见性治理采集。无 declining 得满分 100，每多一个 declining 扣 20。"""
    try:
        from siqqis_core.src.siqqis_core.scripts.predictive_governance import analyze_trends
    except ImportError:
        try:
            from siqqis_core.scripts.predictive_governance import analyze_trends
        except ImportError:
            return 0, {}
    try:
        out = analyze_trends(days=7, write_inbox=False)
        declining = out.get("declining_modules", [])
        score = max(0, 100 - 20 * len(declining))
        data = {
            "declining_count": len(declining),
            "declining_modules": declining,
            "711": out.get("711", {}),
            "gate_stats": out.get("gate_stats", {}),
        }
        return float(score), data
    except Exception as e:
        logger.debug("predictive_governance 采集失败: %s", e)
        return 0, {}


def _collect_memory_utilization() -> tuple[float, dict]:
    """采集九维记忆利用率。utilization≥0.5 得满分 100，<0.2 得 0，线性插值。"""
    try:
        from scripts.agent.memory_bus import assemble_memory_package

        pkg = assemble_memory_package("collector", "patrol", env="cursor")
        stats = pkg.get("_stats") or {}
        utilization = stats.get("utilization", 0)
        if utilization >= 0.5:
            score = 100.0
        elif utilization < 0.2:
            score = 0.0
        else:
            score = (utilization - 0.2) / 0.3 * 100
        data = {
            "utilization": utilization,
            "empty_dimensions": stats.get("empty_dimensions", 0),
            "total_tokens": stats.get("total_tokens", 0),
            "budget": stats.get("budget", 0),
            "dimensions": stats.get("dimensions", {}),
        }
        return score, data
    except Exception as e:
        logger.debug("memory_utilization 采集失败: %s", e)
        return 0, {}


STAGES = {
    "maturity_711": None,  # 特殊处理：调用 calc_711_maturity
    "efficiency": _collect_efficiency,
    "gate_stats": _collect_gate_stats,
    "cursor_health": _collect_cursor_health,
    "thinking_quality": _collect_thinking_quality,
    "skill_tree": _collect_skill_tree,
    "decoupling": _collect_decoupling,
    "event_health": _collect_event_health,
    "memory_utilization": _collect_memory_utilization,
    "predictive_governance": _collect_predictive,
}


class SiqqisCoreCollectorPipeline:
    """SIQQIS_CORE 全维度指标统一采集流水线。"""

    def run(self, stages: Optional[List[str]] = None, fail_fast: bool = False) -> Dict:
        """执行采集。stages=None 时跑全部。返回 {stage: {ok, score, ts, error?}}。"""
        target_stages = stages or list(STAGES.keys())
        results = {}

        for stage_name in target_stages:
            if stage_name not in STAGES:
                results[stage_name] = {"ok": False, "error": f"未知阶段: {stage_name}"}
                continue

            t0 = time.time()
            try:
                if stage_name == "maturity_711":
                    score, data = self._collect_711()
                else:
                    collector = STAGES[stage_name]
                    score, data = collector()

                if not data:
                    results[stage_name] = {
                        "ok": True,
                        "score": 0,
                        "skipped": True,
                        "reason": "源数据为空",
                        "ts": datetime.now().isoformat(),
                    }
                    continue

                snap_id = siqqis_core_data.save_metric(stage_name, score, data)
                elapsed = round(time.time() - t0, 2)
                results[stage_name] = {
                    "ok": True,
                    "score": score,
                    "snap_id": snap_id,
                    "elapsed_s": elapsed,
                    "ts": datetime.now().isoformat(),
                }
                logger.info("[siqqis_core] %s: score=%.1f, id=%d, %.2fs", stage_name, score, snap_id, elapsed)

            except Exception as e:
                elapsed = round(time.time() - t0, 2)
                results[stage_name] = {
                    "ok": False,
                    "error": str(e),
                    "elapsed_s": elapsed,
                    "ts": datetime.now().isoformat(),
                }
                logger.error("[siqqis_core] %s 采集失败: %s", stage_name, e)
                if fail_fast:
                    break

        return results

    def run_single(self, metric_type: str) -> Dict:
        return self.run(stages=[metric_type])

    def _collect_711(self) -> tuple[float, dict]:
        try:
            from siqqis_core.collectors.maturity_711 import collect

            return collect()
        except Exception:
            data = read_json_source(GOV_DIR / "711_maturity_scores.json")
            if not data:
                return 0, {}
            return data.get("average_percentage", 0), data


def main():
    import argparse
    import sys
    import os

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from utils.env_bootstrap import bootstrap

    bootstrap()

    parser = argparse.ArgumentParser(description="SIQQIS_CORE 统一采集流水线")
    parser.add_argument("--all", action="store_true", help="执行全部采集")
    parser.add_argument("--stages", nargs="+", help="指定采集阶段")
    parser.add_argument("--fail-fast", action="store_true", help="遇错即停")
    parser.add_argument("--aggregate-hourly", action="store_true", help="执行小时聚合")
    parser.add_argument("--aggregate-daily", action="store_true", help="执行日聚合")
    parser.add_argument("--cleanup", action="store_true", help="清理过期数据")
    args = parser.parse_args()

    if args.aggregate_hourly:
        siqqis_core_data.run_hourly_aggregation()
        print("[siqqis_core] 小时聚合完成")
        return
    if args.aggregate_daily:
        siqqis_core_data.run_daily_aggregation()
        print("[siqqis_core] 日聚合完成")
        return
    if args.cleanup:
        siqqis_core_data.run_cleanup()
        print("[siqqis_core] 过期数据清理完成")
        return

    pipeline = SiqqisCoreCollectorPipeline()
    stages = args.stages if args.stages else None
    results = pipeline.run(stages=stages, fail_fast=args.fail_fast)

    import json

    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))

    ok_count = sum(1 for r in results.values() if r.get("ok"))
    total = len(results)
    print(f"\n[siqqis_core] 采集完成: {ok_count}/{total} 成功")


if __name__ == "__main__":
    main()
