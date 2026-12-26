# D-FORMAT:v1
"""
SIQQIS_CORE 全维度数据统一服务层。

所有 SIQQIS_CORE 指标消费者的唯一入口。SQL 唯一真相源，无 JSON 降级。

Usage:
    from siqqis_core.data_service import siqqis_core_data

    # 读取最新 711 成熟度
    data_711 = siqqis_core_data.get_latest_711()

    # 读取前端友好的 711 数据（含聚合、字段映射）
    frontend = siqqis_core_data.get_711_for_frontend()

    # 写入新快照
    siqqis_core_data.save_711(calc_result)

修改前置条件:
- 读 docs/platform/SIQQIS_DATA_GOVERNANCE_DESIGN.md
- siqqis_core schema 已迁移

修改约束:
- 禁止添加 JSON 降级
- 所有方法失败时抛 SiqqisCoreDataError
"""

import logging
from typing import Any, Dict, List, Optional

from siqqis_core.exceptions import SiqqisCoreDataError

logger = logging.getLogger(__name__)

_FIELD_MAP_711 = {
    "self_describe": "self_desc",
    "self_verify": "self_verify",
    "self_diagnose": "self_diagnose",
    "self_heal": "self_heal",
    "self_evolve": "self_evolve",
    "self_organize": "self_organize",
    "self_program": "self_code",
}


class SiqqisCoreDataService:
    """SIQQIS_CORE 全维度数据统一服务层。SQL 唯一真相源，无 JSON 降级。"""

    def __init__(self):
        self._bridge = None
        self._feedback_bridge = None
        self._rules_bridge = None

    def _get_bridge(self):
        if self._bridge is None:
            from database.bridges.metrics_bridge import _SiqqisCoreMetricsBridge

            self._bridge = _SiqqisCoreMetricsBridge()
        return self._bridge

    def _get_feedback_bridge(self):
        if self._feedback_bridge is None:
            from database.bridges.feedback_bridge import _SiqqisCoreFeedbackBridge

            self._feedback_bridge = _SiqqisCoreFeedbackBridge()
        return self._feedback_bridge

    def _get_rules_bridge(self):
        if self._rules_bridge is None:
            from database.bridges.rules_bridge import _SiqqisCoreRulesBridge

            self._rules_bridge = _SiqqisCoreRulesBridge()
        return self._rules_bridge

    # ── 写入接口（collector 调用）──

    def save_metric(self, metric_type: str, score: float, data: dict) -> int:
        try:
            return self._get_bridge().save_snapshot(metric_type, score, data)
        except Exception as e:
            raise SiqqisCoreDataError(f"save_metric({metric_type}) 失败: {e}") from e

    def save_711(self, calc_result: dict) -> int:
        score = calc_result.get("average_percentage", 0)
        return self.save_metric("maturity_711", score, calc_result)

    def save_efficiency(self, scorecard: dict) -> int:
        score = scorecard.get("overall", 0)
        return self.save_metric("efficiency", score, scorecard)

    # ── 读取接口（消费者调用）──

    def get_latest(self, metric_type: str) -> Optional[Dict[str, Any]]:
        try:
            return self._get_bridge().get_latest(metric_type)
        except Exception as e:
            raise SiqqisCoreDataError(f"get_latest({metric_type}) 失败: {e}") from e

    def get_latest_711(self) -> Optional[Dict[str, Any]]:
        """获取最新 711 成熟度快照的 data 字段。无数据返回 None。"""
        snap = self.get_latest("maturity_711")
        if snap is None:
            return None
        return snap.get("data")

    def get_latest_efficiency(self) -> Optional[Dict[str, Any]]:
        snap = self.get_latest("efficiency")
        if snap is None:
            return None
        return snap.get("data")

    def get_latest_all(self) -> Dict[str, Dict[str, Any]]:
        try:
            return self._get_bridge().get_latest_all()
        except Exception as e:
            raise SiqqisCoreDataError(f"get_latest_all 失败: {e}") from e

    def get_711_for_frontend(self) -> dict:
        """聚合 711 模块数据为前端 settings_governance.html 期望的格式。

        前端期望结构:
        - capabilities: {self_desc: 0-10, self_verify: 0-10, ...}
        - human_in_loop: {pending_approvals: int, today_approvals: int}
        - party_guidance: {political: 0-10, ideology: 0-10, organization: 0-10, style: 0-10}
        """
        raw = self.get_latest_711()
        if raw is None:
            return {
                "average_percentage": 0,
                "module_count": 0,
                "capabilities": {v: 0 for v in _FIELD_MAP_711.values()},
                "human_in_loop": {"pending_approvals": 0, "today_approvals": 0},
                "party_guidance": {"political": 0, "ideology": 0, "organization": 0, "style": 0},
                "modules": [],
                "rating_distribution": {},
            }

        modules = raw.get("modules", [])
        module_count = len(modules)

        capabilities = {}
        if module_count > 0:
            for be_key, fe_key in _FIELD_MAP_711.items():
                scores = [m.get("scores", {}).get(be_key, 0) for m in modules]
                capabilities[fe_key] = round(sum(scores) / module_count * 2, 1)
        else:
            capabilities = {v: 0 for v in _FIELD_MAP_711.values()}

        hi_loop = {"pending_approvals": 0, "today_approvals": 0}
        if module_count > 0:
            total_hil = sum(m.get("bonus", {}).get("human_in_loop", 0) for m in modules)
            hi_loop["score"] = round(total_hil / module_count * 2, 1)

        party = {"political": 0, "ideology": 0, "organization": 0, "style": 0}
        if module_count > 0:
            total_pg = sum(m.get("bonus", {}).get("party_guidance", 0) for m in modules)
            avg_pg = round(total_pg / module_count * 2, 1)
            party = {
                "political": avg_pg,
                "ideology": avg_pg,
                "organization": avg_pg,
                "style": avg_pg,
            }

        return {
            "average_percentage": raw.get("average_percentage", 0),
            "module_count": raw.get("module_count", module_count),
            "capabilities": capabilities,
            "human_in_loop": hi_loop,
            "party_guidance": party,
            "modules": modules,
            "rating_distribution": raw.get("rating_distribution", {}),
        }

    def get_711_module(self, module_id: str) -> Optional[dict]:
        raw = self.get_latest_711()
        if raw is None:
            return None
        for m in raw.get("modules", []):
            if m.get("module_id") == module_id:
                return m
        return None

    # ── 时序接口 ──

    def get_history(self, metric_type: str, hours: int = 24) -> List[Dict[str, Any]]:
        try:
            return self._get_bridge().get_history(metric_type, hours)
        except Exception as e:
            raise SiqqisCoreDataError(f"get_history({metric_type}) 失败: {e}") from e

    def get_trend(self, metric_type: str, days: int = 7) -> List[Dict[str, Any]]:
        try:
            return self._get_bridge().get_daily_trend(metric_type, days)
        except Exception as e:
            raise SiqqisCoreDataError(f"get_trend({metric_type}) 失败: {e}") from e

    def get_711_history(self, days: int = 7) -> List[Dict[str, Any]]:
        """获取 711 成熟度历史，按日期分组，每日取最新快照的模块评分。

        返回: [{"date": "YYYY-MM-DD", "average_percentage": float, "modules": [...]}, ...]
        """
        try:
            hours = days * 24
            rows = self._get_bridge().get_history("maturity_711", hours)
            if not rows:
                return []
            from collections import defaultdict

            by_date: Dict[str, list] = defaultdict(list)
            for r in rows:
                ts = r.get("ts")
                if ts:
                    try:
                        from datetime import datetime

                        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        date_str = dt.strftime("%Y-%m-%d")
                        by_date[date_str].append(r)
                    except (ValueError, TypeError):
                        pass
            result = []
            for date_str in sorted(by_date.keys()):
                day_rows = by_date[date_str]
                latest = max(day_rows, key=lambda x: x.get("ts", ""))
                data = latest.get("data") or {}
                result.append(
                    {
                        "date": date_str,
                        "average_percentage": data.get("average_percentage", 0),
                        "modules": data.get("modules", []),
                    }
                )
            return sorted(result, key=lambda x: x["date"])
        except Exception as e:
            raise SiqqisCoreDataError(f"get_711_history 失败: {e}") from e

    # ── 运维接口 ──

    def run_hourly_aggregation(self) -> None:
        try:
            self._get_bridge().aggregate_hourly()
        except Exception as e:
            raise SiqqisCoreDataError(f"hourly aggregation 失败: {e}") from e

    def run_daily_aggregation(self) -> None:
        try:
            self._get_bridge().aggregate_daily()
        except Exception as e:
            raise SiqqisCoreDataError(f"daily aggregation 失败: {e}") from e

    def run_cleanup(self) -> None:
        """清理过期数据：metric_snapshots + rules + feedback_events（保留 90 天）。"""
        try:
            self._get_bridge().cleanup_expired()
            self._get_rules_bridge().cleanup()
            self._get_feedback_bridge().cleanup(days=90)
        except Exception as e:
            raise SiqqisCoreDataError(f"cleanup 失败: {e}") from e

    # ── 规则变更接口 ──

    def save_changelog(
        self,
        file_path: str,
        old_version: str,
        new_version: str,
        changes_summary: str,
        author: str,
        proposal_id: Optional[str] = None,
    ) -> int:
        """写入一条规则变更记录，返回 id。"""
        try:
            return self._get_rules_bridge().save_changelog(
                file_path, old_version, new_version, changes_summary, author, proposal_id
            )
        except Exception as e:
            raise SiqqisCoreDataError(f"save_changelog 失败: {e}") from e

    def get_changelog(
        self,
        file_path: Optional[str] = None,
        hours: int = 168,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """查询规则变更历史。"""
        try:
            return self._get_rules_bridge().get_changelog(file_path, hours, limit)
        except Exception as e:
            raise SiqqisCoreDataError(f"get_changelog 失败: {e}") from e

    def save_proposal(
        self,
        proposal_id: str,
        file_path: str,
        proposal: dict,
        feedback_source: str = "",
    ) -> None:
        """写入一条规则修订提案。"""
        try:
            self._get_rules_bridge().save_proposal(proposal_id, file_path, proposal, feedback_source)
        except Exception as e:
            raise SiqqisCoreDataError(f"save_proposal 失败: {e}") from e

    def update_proposal_status(self, proposal_id: str, status: str) -> None:
        """更新提案状态（pending/approved/rejected）。"""
        try:
            self._get_rules_bridge().update_proposal_status(proposal_id, status)
        except ValueError:
            raise
        except Exception as e:
            raise SiqqisCoreDataError(f"update_proposal_status 失败: {e}") from e

    def get_proposals(
        self,
        status: Optional[str] = None,
        file_path: Optional[str] = None,
        proposal_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """查询规则提案。"""
        try:
            return self._get_rules_bridge().get_proposals(status, file_path, proposal_id, limit)
        except Exception as e:
            raise SiqqisCoreDataError(f"get_proposals 失败: {e}") from e

    # ── 反馈事件接口 ──

    def save_feedback(
        self,
        trace_id: str,
        agent_id: str,
        feedback_type: str,
        severity: str = "info",
        data: Optional[dict] = None,
    ) -> int:
        """写入一条反馈事件，返回 id。"""
        try:
            return self._get_feedback_bridge().save_feedback(trace_id, agent_id, feedback_type, severity, data)
        except ValueError:
            raise
        except Exception as e:
            raise SiqqisCoreDataError(f"save_feedback 失败: {e}") from e

    def get_feedback(
        self,
        trace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        feedback_type: Optional[str] = None,
        severity: Optional[str] = None,
        hours: int = 24,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """查询反馈事件，支持多条件过滤。"""
        try:
            return self._get_feedback_bridge().get_feedback(trace_id, agent_id, feedback_type, severity, hours, limit)
        except Exception as e:
            raise SiqqisCoreDataError(f"get_feedback 失败: {e}") from e

    def get_feedback_stats(self, days: int = 7) -> dict:
        """获取反馈统计摘要。"""
        try:
            return self._get_feedback_bridge().get_feedback_stats(days)
        except Exception as e:
            raise SiqqisCoreDataError(f"get_feedback_stats 失败: {e}") from e

    def health_check(self) -> dict:
        try:
            bridge = self._get_bridge()
            from database.bridges.common import _get_conn

            conn = _get_conn()
            try:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM siqqis_core.metric_snapshots").fetchone()
                types_row = conn.execute(
                    "SELECT COUNT(DISTINCT metric_type) AS cnt FROM siqqis_core.metric_snapshots"
                ).fetchone()
                return {
                    "status": "healthy",
                    "total_snapshots": row["cnt"],
                    "metric_types": types_row["cnt"],
                }
            finally:
                conn.close()
        except Exception as e:
            return {"status": "unhealthy", "error": str(e)}


siqqis_core_data = SiqqisCoreDataService()
