# D-FORMAT:v1
"""
反馈聚合分析器 — 从 feedback_events 读取数据，计算趋势、统计、健康分、幻觉率、规则有效性。

Usage:
    # 程序化调用
    from siqqis_core.scripts.feedback_analyzer import FeedbackAnalyzer
    analyzer = FeedbackAnalyzer()
    agg = analyzer.aggregate(days=7)
    health = analyzer.get_health_score(days=7)
    halluc = analyzer.hallucination_stats(days=30)
    rules = analyzer.rule_effectiveness(days=30)

    # 命令行（项目根目录执行）
    python siqqis_core/src/siqqis_core/scripts/feedback_analyzer.py aggregate --days 7
    python siqqis_core/src/siqqis_core/scripts/feedback_analyzer.py hallucination --days 30
    python siqqis_core/src/siqqis_core/scripts/feedback_analyzer.py rule-effectiveness --days 30
    python siqqis_core/src/siqqis_core/scripts/feedback_analyzer.py suggestions --days 30
    python siqqis_core/src/siqqis_core/scripts/feedback_analyzer.py suggestions --days 30 --submit
    # 或（若 siqqis_core 已安装）: python -m siqqis_core.scripts.feedback_analyzer aggregate --days 7

修改前置条件:
- Wave 42 完成：siqqis_core.feedback_events 表 + SiqqisCoreDataService 反馈 API 可用
- 读 docs/platform/SIQQIS_SELF_PROGRAMMING_LOOP_PLAN.md

修改约束:
- 所有方法 try/except 保护，异常返回空结构
- 数据走 siqqis_core schema，使用 SiqqisCoreDataService
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# 项目根：从 siqqis_core/src/siqqis_core/scripts 向上 4 级到 OneTakeMVP
_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger(__name__)

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "feedback_analyzer_effectiveness",
            "type": "module",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/scripts/feedback_analyzer.py"},
            "upstream": ["siqqis_core.feedback_events", "SiqqisCoreDataService"],
            "downstream": [
                "data/governance/skill_effectiveness.json",
                "data/governance/rule_effectiveness.json",
            ],
        }
    ],
}

# 反馈类型与严重级别
FEEDBACK_TYPES = frozenset(["spot_check", "deviation", "thinking_quality", "pitfall"])
SEVERITIES = frozenset(["info", "warning", "critical"])

# Agent → 规则文件映射（用于将 agent_id 映射到规则路径）
AGENT_RULE_MAP: Dict[str, List[str]] = {
    "hei-xiong-jing": [".cursor/rules/database-norms.mdc", ".cursor/rules/dev-norms.mdc"],
    "ye-xiao": [".cursor/rules/git-workflow.mdc", ".cursor/rules/git-governance.mdc"],
    "qing-she-ya-tou": [".cursor/rules/workflow-studio-norms.mdc", ".cursor/rules/canvas-container-architecture.mdc"],
    "zhuo-mu-niao": [".cursor/rules/debug-recon.mdc", ".cursor/rules/debug-fix.mdc"],
    "hu-mei-ren": [".cursor/rules/ui-design-collab.mdc"],
    "hong-yan": [".cursor/rules/dev-execution.mdc"],
    "lao-gui": [".cursor/rules/cursor-session-memory.mdc", ".cursor/rules/doc-read-and-module.mdc"],
    "di-ting": [".cursor/rules/opus-spot-check.mdc"],
    "xie-zhi": [".cursor/rules/party-building-711.mdc"],
}


def _get_data_service():
    """延迟导入 SiqqisCoreDataService，避免循环依赖。"""
    from siqqis_core.data_service import SiqqisCoreDataService

    return SiqqisCoreDataService()


def write_feedback(
    feedback_type: str,
    severity: str = "info",
    agent_id: str = "system",
    summary: str = "",
    details: str = "",
    trace_id: str = "",
    source_url: str = "",
    data: Optional[Dict[str, Any]] = None,
) -> bool:
    """通用反馈写入入口。写入 siqqis_core.feedback_events 表。

    Args:
        feedback_type: FEEDBACK_TYPES 之一 (spot_check, deviation, thinking_quality, pitfall)
        severity: SEVERITIES 之一 (info, warning, critical)
        agent_id: 触发反馈的 agent 或系统组件
        summary: 摘要 (<500 字符)
        details: 详细描述
        trace_id: 追踪 ID
        source_url: 来源 URL/文件路径
        data: 额外结构化数据

    Returns: True 写入成功，False 失败
    """
    try:
        if feedback_type not in FEEDBACK_TYPES:
            feedback_type = "spot_check"
        if severity not in SEVERITIES:
            severity = "info"
        svc = _get_data_service()
        return svc.save_feedback(
            trace_id=trace_id or uuid.uuid4().hex,
            agent_id=agent_id,
            feedback_type=feedback_type,
            severity=severity,
            data={
                "summary": (summary or "")[:500],
                "details": (details or "")[:2000],
                "source_url": source_url,
                "created_at": datetime.now(timezone.utc).isoformat(),
                **(data or {}),
            },
        )
    except Exception as e:
        logger.exception("write_feedback 失败: %s", e)
        return False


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


class FeedbackAnalyzer:
    """反馈聚合分析器。从 feedback_events 读取数据，计算趋势和统计。"""

    def __init__(self, data_service=None):
        """默认使用 SiqqisCoreDataService()。"""
        self._svc = data_service if data_service is not None else _get_data_service()

    def aggregate(self, days: int = 7) -> dict:
        """聚合最近 N 天的反馈数据。

        返回: {
            "period_days": int,
            "total_events": int,
            "by_type": {"spot_check": {...}, "deviation": {...}, ...},
            "by_agent": {"hei-xiong-jing": {...}, ...},
            "by_severity": {"info": int, "warning": int, "critical": int},
            "daily_trend": [{"date": "YYYY-MM-DD", "count": int, "critical_count": int}, ...],
            "top_issues": [{"trace_id": str, "summary": str, "severity": str}, ...],  # top 5
        }
        """
        empty = {
            "period_days": days,
            "total_events": 0,
            "by_type": {},
            "by_agent": {},
            "by_severity": {"info": 0, "warning": 0, "critical": 0},
            "daily_trend": [],
            "top_issues": [],
        }
        try:
            stats = self._svc.get_feedback_stats(days=days)
            total = stats.get("total", 0)
            if total == 0:
                empty["by_type"] = {t: {"count": 0} for t in FEEDBACK_TYPES}
                empty["by_agent"] = {}
                return empty

            by_type_raw = stats.get("by_type", {})
            by_agent_raw = stats.get("by_agent", {})
            by_severity_raw = stats.get("by_severity", {})

            by_type = {t: {"count": by_type_raw.get(t, 0)} for t in FEEDBACK_TYPES}
            by_agent = {a: {"count": c} for a, c in by_agent_raw.items()}
            by_severity = {
                "info": by_severity_raw.get("info", 0),
                "warning": by_severity_raw.get("warning", 0),
                "critical": by_severity_raw.get("critical", 0),
            }

            # daily_trend: 按日期聚合（Python 侧 Counter）
            hours = days * 24
            events = self._svc.get_feedback(hours=hours, limit=2000)
            date_counter: Counter = Counter()
            critical_date_counter: Counter = Counter()
            for e in events:
                created = e.get("created_at")
                if created:
                    try:
                        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                        date_str = dt.strftime("%Y-%m-%d")
                        date_counter[date_str] += 1
                        if e.get("severity") == "critical":
                            critical_date_counter[date_str] += 1
                    except (ValueError, TypeError):
                        pass

            daily_trend = []
            for i in range(days):
                d = datetime.now(timezone.utc) - timedelta(days=i)
                date_str = d.strftime("%Y-%m-%d")
                daily_trend.append(
                    {
                        "date": date_str,
                        "count": date_counter.get(date_str, 0),
                        "critical_count": critical_date_counter.get(date_str, 0),
                    }
                )
            daily_trend.sort(key=lambda x: x["date"])

            # top_issues: severity=critical 最新 5 条
            critical_events = [e for e in events if e.get("severity") == "critical"][:5]
            top_issues = []
            for e in critical_events:
                data = e.get("data") or {}
                summary = data.get("details", data.get("overall", ""))
                if not summary and isinstance(data.get("findings"), list):
                    summary = "; ".join(str(f) for f in data["findings"][:2])
                if not summary:
                    summary = f"{e.get('feedback_type', '')} / {e.get('agent_id', '')}"
                top_issues.append(
                    {
                        "trace_id": e.get("trace_id", ""),
                        "summary": str(summary)[:200],
                        "severity": e.get("severity", "critical"),
                    }
                )

            return {
                "period_days": days,
                "total_events": total,
                "by_type": by_type,
                "by_agent": by_agent,
                "by_severity": by_severity,
                "daily_trend": daily_trend,
                "top_issues": top_issues,
            }
        except Exception as e:
            logger.exception("aggregate(days=%s) 失败: %s", days, e)
            return empty

    def get_health_score(self, days: int = 7) -> dict:
        """计算反馈系统健康分。

        返回: {
            "score": float,  # 0-100
            "factors": {"critical_rate": float, "resolution_rate": float, "trend_direction": str},
            "recommendation": str,
        }
        """
        empty = {
            "score": 50.0,
            "factors": {"critical_rate": 0.0, "resolution_rate": 0.0, "trend_direction": "unknown"},
            "recommendation": "数据不足，无法计算健康分",
        }
        try:
            agg = self.aggregate(days=days)
            total = agg.get("total_events", 0)
            used_7d_fallback = False
            if total == 0 and days == 1:
                agg7 = self.aggregate(days=7)
                total7 = agg7.get("total_events", 0)
                if total7 > 0:
                    agg, total = agg7, total7
                    used_7d_fallback = True
            if total == 0:
                empty["recommendation"] = "暂无反馈数据，建议增加质检与反馈采集"
                return empty

            critical_count = agg.get("by_severity", {}).get("critical", 0)
            critical_rate = critical_count / total if total > 0 else 0.0

            # critical_rate 评分: <5% 满分, >20% 0分, 线性插值
            if critical_rate <= 0.05:
                rate_score = 100.0
            elif critical_rate >= 0.20:
                rate_score = 0.0
            else:
                rate_score = 100.0 * (0.20 - critical_rate) / 0.15

            # 趋势方向：最近 3 天 vs 前 4 天的 critical 数量
            daily = agg.get("daily_trend", [])
            if len(daily) >= 7:
                recent_3 = sum(d.get("critical_count", 0) for d in daily[-3:])
                prior_4 = sum(d.get("critical_count", 0) for d in daily[:4])
                if recent_3 < prior_4:
                    trend_direction = "improving"
                elif recent_3 > prior_4:
                    trend_direction = "worsening"
                else:
                    trend_direction = "stable"
            else:
                trend_direction = "unknown"

            # resolution_rate: 暂无明确数据源，暂用占位
            resolution_rate = 0.0

            # 综合分：rate_score 占 70%，趋势占 30%
            trend_bonus = 0.0
            if trend_direction == "improving":
                trend_bonus = 15.0
            elif trend_direction == "stable":
                trend_bonus = 5.0
            score = min(100.0, rate_score * 0.7 + 50 * 0.3 + trend_bonus)

            if critical_rate > 0.15:
                rec = "critical 占比过高，建议优先处理 top_issues 并加强质检"
            elif trend_direction == "worsening":
                rec = "近期 critical 趋势上升，建议排查根因"
            elif score >= 80:
                rec = "反馈系统健康，保持当前质检节奏"
            else:
                rec = "建议增加 spot_check 覆盖，降低幻觉率"
            if used_7d_fallback:
                rec = f"{rec}（近1日无新反馈，基于7日数据）"

            return {
                "score": round(score, 1),
                "factors": {
                    "critical_rate": round(critical_rate, 4),
                    "resolution_rate": resolution_rate,
                    "trend_direction": trend_direction,
                },
                "recommendation": rec,
            }
        except Exception as e:
            logger.exception("get_health_score(days=%s) 失败: %s", days, e)
            return empty

    def hallucination_stats(self, days: int = 30) -> dict:
        """统计 spot_check 中的幻觉率（T1 fail = 幻觉）。

        返回: {
            "total_checks": int,
            "hallucination_count": int,
            "hallucination_rate": float,  # 0-1
            "by_agent": {"agent_id": {"checks": int, "hallucinations": int, "rate": float}, ...},
            "trend": [{"week": str, "rate": float}, ...],  # 按周趋势
        }
        """
        empty = {
            "total_checks": 0,
            "hallucination_count": 0,
            "hallucination_rate": 0.0,
            "by_agent": {},
            "trend": [],
        }
        try:
            hours = days * 24
            events = self._svc.get_feedback(
                feedback_type="spot_check",
                hours=hours,
                limit=2000,
            )

            total_checks = len(events)
            hallucination_count = 0
            by_agent: Dict[str, Dict[str, Any]] = {}
            week_halluc: Dict[str, int] = {}
            week_total: Dict[str, int] = {}

            for e in events:
                agent_id = e.get("agent_id") or "unknown"
                data = e.get("data") or {}
                results = data.get("results") or {}
                t1 = str(results.get("T1", "")).lower()
                is_halluc = t1 == "fail"

                if is_halluc:
                    hallucination_count += 1

                if agent_id not in by_agent:
                    by_agent[agent_id] = {"checks": 0, "hallucinations": 0, "rate": 0.0}
                by_agent[agent_id]["checks"] += 1
                if is_halluc:
                    by_agent[agent_id]["hallucinations"] += 1

                created = e.get("created_at")
                if created:
                    try:
                        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                        week_str = dt.strftime("%Y-W%W")
                        week_total[week_str] = week_total.get(week_str, 0) + 1
                        if is_halluc:
                            week_halluc[week_str] = week_halluc.get(week_str, 0) + 1
                    except (ValueError, TypeError):
                        pass

            for aid, v in by_agent.items():
                c = v["checks"]
                h = v["hallucinations"]
                v["rate"] = round(h / c, 4) if c > 0 else 0.0

            trend = []
            for week in sorted(week_total.keys()):
                t = week_total[week]
                h = week_halluc.get(week, 0)
                trend.append({"week": week, "rate": round(h / t, 4) if t > 0 else 0.0})
            trend.sort(key=lambda x: x["week"])

            rate = round(hallucination_count / total_checks, 4) if total_checks > 0 else 0.0

            return {
                "total_checks": total_checks,
                "hallucination_count": hallucination_count,
                "hallucination_rate": rate,
                "by_agent": by_agent,
                "trend": trend,
            }
        except Exception as e:
            logger.exception("hallucination_stats(days=%s) 失败: %s", days, e)
            return empty

    def rule_effectiveness(self, days: int = 30) -> dict:
        """评估规则文件的有效性（基于反馈数据中的重复问题）。

        返回: {
            "total_rules": int,
            "rules_with_feedback": int,
            "effectiveness_scores": [
                {"rule_file": str, "score": float, "issue_count": int, "recent_issues": list},
            ],
            "suggested_reviews": [str],  # 需要复查的规则文件列表
        }
        """
        empty = {
            "total_rules": 0,
            "rules_with_feedback": 0,
            "effectiveness_scores": [],
            "suggested_reviews": [],
        }
        try:
            rules_dir = _PROJECT_ROOT / ".cursor" / "rules"
            rule_files = list(rules_dir.glob("*.mdc")) if rules_dir.exists() else []
            total_rules = len(rule_files)

            hours = days * 24
            deviation_events = self._svc.get_feedback(
                feedback_type="deviation",
                hours=hours,
                limit=500,
            )

            # 从 deviation data 提取规则关联：rule_file / rule_path / rule / dimensions
            rule_issue_count: Dict[str, int] = {}
            rule_recent: Dict[str, List[str]] = {}

            for e in deviation_events:
                data = e.get("data") or {}
                rule_key = None
                if data.get("rule_file"):
                    rule_key = str(data["rule_file"])
                elif data.get("rule_path"):
                    rule_key = str(data["rule_path"])
                elif data.get("rule"):
                    rule_key = f"rule:{data['rule']}"

                if rule_key is None:
                    # 退化为按 agent 统计
                    agent_id = e.get("agent_id") or "unknown"
                    rule_key = f"agent:{agent_id}"

                rule_issue_count[rule_key] = rule_issue_count.get(rule_key, 0) + 1
                findings = data.get("findings") or []
                if rule_key not in rule_recent:
                    rule_recent[rule_key] = []
                for f in findings[:3]:
                    s = str(f)[:100]
                    if s and s not in rule_recent[rule_key]:
                        rule_recent[rule_key].append(s)
                        if len(rule_recent[rule_key]) >= 5:
                            break

            rules_with_feedback = len(rule_issue_count)

            # 合并 changelog：近期变更的规则
            changelog = self._svc.get_changelog(hours=hours, limit=100)
            for c in changelog:
                fp = c.get("file_path")
                if fp and fp not in rule_issue_count:
                    rule_issue_count[fp] = 0
                    rule_recent[fp] = []

            effectiveness_scores = []
            for rule_file, count in rule_issue_count.items():
                # score: 问题越少越高，10 个问题以上视为 0 分
                raw_score = max(0.0, 1.0 - min(count, 10) / 10.0)
                score = round(raw_score, 2)
                effectiveness_scores.append(
                    {
                        "rule_file": rule_file,
                        "score": score,
                        "issue_count": count,
                        "recent_issues": rule_recent.get(rule_file, [])[:5],
                    }
                )
            effectiveness_scores.sort(key=lambda x: (-x["issue_count"], x["rule_file"]))

            suggested_reviews = [
                r["rule_file"] for r in effectiveness_scores if r["issue_count"] >= 3 or r["score"] < 0.5
            ]

            return {
                "total_rules": total_rules,
                "rules_with_feedback": rules_with_feedback,
                "effectiveness_scores": effectiveness_scores,
                "suggested_reviews": suggested_reviews,
            }
        except Exception as e:
            logger.exception("rule_effectiveness(days=%s) 失败: %s", days, e)
            return empty

    def skill_effectiveness(self, days: int = 30) -> dict:
        """Evaluate skill effectiveness based on agent feedback and routing success rates.

        Returns: {
            "total_skills": int,
            "skills_with_feedback": int,
            "effectiveness_scores": [
                {"skill_path": str, "agent_id": str, "score": float,
                 "issue_count": int, "success_rate": float|None, "version": str},
            ],
            "suggested_reviews": [str],
        }
        """
        empty = {
            "total_skills": 0,
            "skills_with_feedback": 0,
            "effectiveness_scores": [],
            "suggested_reviews": [],
        }
        try:
            skills_dir = _PROJECT_ROOT / ".cursor" / "skills"
            skill_dirs = (
                [
                    d
                    for d in skills_dir.iterdir()
                    if d.is_dir() and (d / "SKILL.md").exists() and "_RETIRED" not in d.name
                ]
                if skills_dir.exists()
                else []
            )
            total_skills = len(skill_dirs)

            try:
                from scripts.agent.agent_router_registry import AGENTS

                agent_skill_map: Dict[str, str] = {}
                skill_agent_map: Dict[str, str] = {}
                for ag in AGENTS:
                    sp = ag.get("skill_path", "")
                    aid = ag.get("id", "")
                    if sp and aid:
                        agent_skill_map[aid] = sp
                        skill_agent_map[sp] = aid
            except Exception:
                agent_skill_map = {}
                skill_agent_map = {}

            hours = days * 24
            all_events = self._svc.get_feedback(hours=hours, limit=1000)
            skill_issue_count: Dict[str, int] = {}
            skill_recent: Dict[str, List[str]] = {}

            for e in all_events:
                agent_id = e.get("agent_id") or ""
                sp = agent_skill_map.get(agent_id, "")
                if not sp:
                    continue
                severity = (e.get("severity") or "").lower()
                if severity in ("warning", "critical") or e.get("feedback_type") == "deviation":
                    skill_issue_count[sp] = skill_issue_count.get(sp, 0) + 1
                    data = e.get("data") or {}
                    findings = data.get("findings") or []
                    if sp not in skill_recent:
                        skill_recent[sp] = []
                    for f in findings[:3]:
                        s = str(f)[:100]
                        if s and s not in skill_recent[sp] and len(skill_recent[sp]) < 5:
                            skill_recent[sp].append(s)

            from utils.storage_roots import get_king_evolution_root as _gk
            # P3 拆桥(2026-09-05): 热根统一寻址, 原硬编 ROOT / "data" / "king_evolution"
            routing_log = _PROJECT__gk() / "agent_routing_log.jsonl"
            agent_success: Dict[str, Tuple[int, int]] = {}
            if routing_log.exists():
                try:
                    lines = routing_log.read_text(encoding="utf-8").strip().splitlines()
                    for line in lines[-200:]:
                        try:
                            rec = json.loads(line)
                            aid = rec.get("agent_id", "")
                            if not aid:
                                continue
                            total_c, success_c = agent_success.get(aid, (0, 0))
                            total_c += 1
                            if rec.get("status") == "return_success":
                                success_c += 1
                            agent_success[aid] = (total_c, success_c)
                        except json.JSONDecodeError:
                            continue
                except OSError:
                    pass

            for sd in skill_dirs:
                sp = f".cursor/skills/{sd.name}/SKILL.md"
                if sp not in skill_issue_count:
                    skill_issue_count[sp] = 0
                    skill_recent[sp] = []

            effectiveness_scores = []
            for sp, count in skill_issue_count.items():
                raw_score = max(0.0, 1.0 - min(count, 10) / 10.0)
                agent_id = skill_agent_map.get(sp, "")
                success_rate = None
                if agent_id and agent_id in agent_success:
                    total_c, success_c = agent_success[agent_id]
                    if total_c > 0:
                        success_rate = round(success_c / total_c, 2)
                        raw_score = round(raw_score * 0.6 + success_rate * 0.4, 2)

                version = ""
                try:
                    skill_file = _PROJECT_ROOT / sp
                    if skill_file.exists():
                        head = skill_file.read_text(encoding="utf-8")[:500]
                        import re

                        m = re.search(r'version:\s*["\']?(\d+\.\d+(?:\.\d+)?)', head)
                        if m:
                            version = m.group(1)
                except Exception:
                    pass

                effectiveness_scores.append(
                    {
                        "skill_path": sp,
                        "agent_id": agent_id,
                        "score": round(raw_score, 2),
                        "issue_count": count,
                        "success_rate": success_rate,
                        "recent_issues": skill_recent.get(sp, [])[:5],
                        "version": version,
                    }
                )
            effectiveness_scores.sort(key=lambda x: (x["score"], -x["issue_count"]))

            suggested_reviews = [
                r["skill_path"] for r in effectiveness_scores if r["issue_count"] >= 3 or r["score"] < 0.5
            ]

            result = {
                "total_skills": total_skills,
                "skills_with_feedback": sum(1 for s in effectiveness_scores if s["issue_count"] > 0),
                "effectiveness_scores": effectiveness_scores,
                "suggested_reviews": suggested_reviews,
            }

            try:
                out_path = _PROJECT_ROOT / "data" / "governance" / "skill_effectiveness.json"
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

            return result
        except Exception as e:
            logger.exception("skill_effectiveness(days=%s) 失败: %s", days, e)
            return empty

    def generate_revision_suggestions(self, days: int = 30) -> List[dict]:
        """基于反馈分析，生成规则修订建议。

        返回: [
            {
                "file_path": str,           # 规则文件路径
                "suggestion_type": str,      # "strengthen" | "relax" | "clarify" | "merge" | "deprecate"
                "reason": str,               # 建议原因
                "evidence": dict,            # 支撑数据 {feedback_count, severity_distribution, ...}
                "confidence": float,         # 0-1，建议置信度
                "priority": str,              # "high" | "medium" | "low"
            },
            ...
        ]
        """
        suggestions: List[dict] = []
        seen_keys: set = set()  # (file_path, suggestion_type) 去重

        def _add_suggestion(
            file_path: str,
            suggestion_type: str,
            reason: str,
            evidence: dict,
            confidence: float,
            priority: str,
        ) -> None:
            key = (file_path, suggestion_type)
            if key in seen_keys:
                return
            seen_keys.add(key)
            suggestions.append(
                {
                    "file_path": file_path,
                    "suggestion_type": suggestion_type,
                    "reason": reason,
                    "evidence": evidence,
                    "confidence": round(confidence, 2),
                    "priority": priority,
                }
            )

        try:
            # 1. 高幻觉率 → 加强规则
            halluc = self.hallucination_stats(days=days)
            by_agent = halluc.get("by_agent", {})
            for agent_id, v in by_agent.items():
                rate = v.get("rate", 0.0)
                if rate > 0.10:  # 10% 阈值
                    rule_paths = AGENT_RULE_MAP.get(agent_id, [])
                    if not rule_paths:
                        rule_paths = [f".cursor/rules/{agent_id}.mdc"]  # 兜底
                    for fp in rule_paths:
                        _add_suggestion(
                            file_path=fp,
                            suggestion_type="strengthen",
                            reason=f"agent {agent_id} 幻觉率 {rate:.1%} 超过 10%，建议加强对应规则约束",
                            evidence={
                                "agent_id": agent_id,
                                "hallucination_rate": rate,
                                "checks": v.get("checks", 0),
                                "hallucinations": v.get("hallucinations", 0),
                            },
                            confidence=min(0.95, 0.5 + rate),
                            priority="high" if rate > 0.20 else "medium",
                        )

            # 2. 规则有效性低 → 澄清或弃用
            eff = self.rule_effectiveness(days=days)
            for r in eff.get("effectiveness_scores", []):
                score = r.get("score", 1.0)
                rule_file = r.get("rule_file", "")
                if score < 0.50:
                    target_paths: List[str] = []
                    if rule_file.startswith("agent:"):
                        aid = rule_file.replace("agent:", "")
                        target_paths = AGENT_RULE_MAP.get(aid, [f".cursor/rules/{aid}.mdc"])
                    elif rule_file.startswith(".cursor/"):
                        target_paths = [rule_file]
                    else:
                        target_paths = [
                            (
                                f".cursor/rules/{rule_file}"
                                if rule_file.endswith(".mdc")
                                else f".cursor/rules/{rule_file}.mdc"
                            )
                        ]
                    for fp in target_paths:
                        _add_suggestion(
                            file_path=fp,
                            suggestion_type="deprecate" if score < 0.30 else "clarify",
                            reason=f"规则有效性评分 {score:.0%} < 50%，建议澄清或考虑弃用",
                            evidence={
                                "effectiveness_score": score,
                                "issue_count": r.get("issue_count", 0),
                                "recent_issues": r.get("recent_issues", [])[:3],
                            },
                            confidence=0.6 if score < 0.30 else 0.5,
                            priority="medium",
                        )

            # 3. 冲突扫描 → 合并或澄清
            try:
                try:
                    from siqqis_core.scripts.rule_conflict_scanner import scan_conflicts
                except ImportError:
                    import importlib.util

                    spec = importlib.util.spec_from_file_location(
                        "rule_conflict_scanner",
                        _SCRIPT_DIR / "rule_conflict_scanner.py",
                    )
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    scan_conflicts = mod.scan_conflicts
                conflicts = scan_conflicts(".cursor/rules")
            except Exception as imp_e:
                logger.warning("scan_conflicts 导入/执行失败: %s", imp_e)
                conflicts = []

            for c in conflicts:
                ctype = c.get("type", "")
                file_a = c.get("file_a", "")
                file_b = c.get("file_b", "")
                detail = c.get("detail", "")
                fp_a = f".cursor/rules/{file_a}" if file_a and not file_a.startswith(".cursor/") else file_a
                fp_b = f".cursor/rules/{file_b}" if file_b and not file_b.startswith(".cursor/") else file_b
                if ctype == "trigger_overlap":
                    _add_suggestion(
                        file_path=fp_a,
                        suggestion_type="merge",
                        reason=f"与 {file_b} 触发词重叠，建议合并或明确分工: {detail[:80]}",
                        evidence={"conflict_type": ctype, "file_b": fp_b, "detail": detail},
                        confidence=0.6,
                        priority="low",
                    )
                elif ctype == "contradiction":
                    _add_suggestion(
                        file_path=fp_a,
                        suggestion_type="clarify",
                        reason=f"与 {file_b} 存在潜在矛盾: {detail[:80]}",
                        evidence={"conflict_type": ctype, "file_b": fp_b, "detail": detail},
                        confidence=0.7,
                        priority="high",
                    )

            # 4. critical 反馈集中 → 高优先级加强
            agg = self.aggregate(days=days)
            by_agent_agg = agg.get("by_agent", {})
            by_severity = agg.get("by_severity", {})
            critical_total = by_severity.get("critical", 0)
            if critical_total > 0:
                for agent_id, v in by_agent_agg.items():
                    count = v.get("count", 0)
                    if count >= 3:  # 该 agent 反馈较多
                        hours = days * 24
                        events = self._svc.get_feedback(agent_id=agent_id, hours=hours, limit=500)
                        critical_count = sum(1 for e in events if e.get("severity") == "critical")
                        if critical_count >= 2:  # critical 集中
                            rule_paths = AGENT_RULE_MAP.get(agent_id, [])
                            for fp in rule_paths:
                                _add_suggestion(
                                    file_path=fp,
                                    suggestion_type="strengthen",
                                    reason=f"agent {agent_id} critical 反馈集中({critical_count} 条)，建议加强相关规则",
                                    evidence={
                                        "agent_id": agent_id,
                                        "critical_count": critical_count,
                                        "total_feedback": count,
                                    },
                                    confidence=0.75,
                                    priority="high",
                                )

            return suggestions
        except Exception as e:
            logger.exception("generate_revision_suggestions(days=%s) 失败: %s", days, e)
            return []

    def trend(self, days: int = 7) -> Dict[str, Dict[str, float]]:
        """按 event_type 和 agent_id 分组计算每日计数，输出各 agent 的趋势斜率。

        返回: {agent_id: {hallucination_rate_trend, deviation_rate_trend, total_trend}}
        """
        empty: Dict[str, Dict[str, float]] = {}
        try:
            hours = days * 24
            events = self._svc.get_feedback(hours=hours, limit=5000)
            # 按 (date, agent_id) 聚合：spot_check+hallucination, deviation, total
            daily: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(
                lambda: defaultdict(lambda: {"spot_total": 0, "spot_halluc": 0, "deviation": 0, "total": 0})
            )
            for e in events:
                created = e.get("created_at")
                if not created:
                    continue
                try:
                    dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    date_str = dt.strftime("%Y-%m-%d")
                except (ValueError, TypeError):
                    continue
                agent_id = e.get("agent_id") or "unknown"
                ft = e.get("feedback_type") or "unknown"
                daily[date_str][agent_id]["total"] += 1
                if ft == "spot_check":
                    daily[date_str][agent_id]["spot_total"] += 1
                    data = e.get("data") or {}
                    results = data.get("results") or {}
                    if str(results.get("T1", "")).lower() == "fail":
                        daily[date_str][agent_id]["spot_halluc"] += 1
                elif ft == "deviation":
                    daily[date_str][agent_id]["deviation"] += 1

            agents = set()
            for d in daily.values():
                agents.update(d.keys())
            result: Dict[str, Dict[str, float]] = {}
            dates_sorted = sorted(daily.keys())
            if len(dates_sorted) < 2:
                return empty
            for agent_id in agents:
                hall_points: List[Tuple[float, float]] = []
                dev_points: List[Tuple[float, float]] = []
                total_points: List[Tuple[float, float]] = []
                for i, date_str in enumerate(dates_sorted):
                    ag = daily[date_str].get(agent_id, {"spot_total": 0, "spot_halluc": 0, "deviation": 0, "total": 0})
                    spot_tot = ag.get("spot_total", 0) or 1
                    spot_hall = ag.get("spot_halluc", 0)
                    dev = ag.get("deviation", 0)
                    tot = ag.get("total", 0) or 1
                    hall_rate = spot_hall / spot_tot if spot_tot > 0 else 0
                    dev_rate = dev / tot if tot > 0 else 0
                    hall_points.append((float(i), hall_rate))
                    dev_points.append((float(i), dev_rate))
                    total_points.append((float(i), float(tot)))
                hall_slope = _linear_regression_slope(hall_points)
                dev_slope = _linear_regression_slope(dev_points)
                total_slope = _linear_regression_slope(total_points)
                result[agent_id] = {
                    "hallucination_rate_trend": round(hall_slope, 4),
                    "deviation_rate_trend": round(dev_slope, 4),
                    "total_trend": round(total_slope, 2),
                }
            return result
        except Exception as e:
            logger.exception("trend(days=%s) 失败: %s", days, e)
            return empty

    def submit_suggestions_as_proposals(self, suggestions: List[dict]) -> List[str]:
        """将修订建议批量写入 siqqis_core.rule_proposals（status=pending）。返回提案 ID 列表。"""
        ids: List[str] = []
        try:
            for s in suggestions:
                proposal_id = uuid.uuid4().hex  # 32 chars
                file_path = s.get("file_path", "")
                proposal = {
                    "suggestion_type": s.get("suggestion_type", ""),
                    "reason": s.get("reason", ""),
                    "evidence": s.get("evidence", {}),
                    "confidence": s.get("confidence", 0),
                    "priority": s.get("priority", ""),
                }
                evidence = s.get("evidence", {})
                feedback_source = json.dumps(evidence, ensure_ascii=False)[:500]
                self._svc.save_proposal(
                    proposal_id=proposal_id,
                    file_path=file_path,
                    proposal=proposal,
                    feedback_source=feedback_source,
                )
                ids.append(proposal_id)
        except Exception as e:
            logger.exception("submit_suggestions_as_proposals 失败: %s", e)
        return ids


def _main() -> None:
    """命令行入口。"""
    import argparse

    parser = argparse.ArgumentParser(description="反馈聚合分析器")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, help_text in [
        ("aggregate", "聚合最近 N 天反馈"),
        ("hallucination", "幻觉率统计"),
        ("rule-effectiveness", "规则有效性评分"),
        ("suggestions", "生成规则修订建议"),
        ("health", "健康分与 24h critical 统计（供 PATROL 调用）"),
        ("aggregation", "7天聚合+30天建议（供 SIQQIS_CORE 反馈聚合任务调用）"),
        ("trend", "按 event_type/agent_id 分组计算每日趋势（供 predictive_governance 调用）"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument(
            "--days", type=int, default=7 if name in ("aggregate", "trend") else (1 if name == "health" else 30)
        )
        if name == "suggestions":
            p.add_argument("--submit", action="store_true", help="将建议写入 siqqis_core.rule_proposals")
    args = parser.parse_args()

    analyzer = FeedbackAnalyzer()
    try:
        if args.cmd == "aggregate":
            out = analyzer.aggregate(days=args.days)
        elif args.cmd == "health":
            health = analyzer.get_health_score(days=args.days)
            agg = analyzer.aggregate(days=args.days)
            critical_count = agg.get("by_severity", {}).get("critical", 0)
            out = {
                "score": health.get("score", 50.0),
                "critical_count": critical_count,
                "by_severity": agg.get("by_severity", {}),
                "recommendation": health.get("recommendation", ""),
            }
        elif args.cmd == "aggregation":
            agg = analyzer.aggregate(days=7)
            suggestions = analyzer.generate_revision_suggestions(days=30)
            high_priority = [s for s in suggestions if s.get("priority") == "high"]
            out = {
                "aggregate": agg,
                "suggestions": suggestions,
                "high_priority_count": len(high_priority),
                "high_priority": high_priority[:10],
            }
        elif args.cmd == "hallucination":
            out = analyzer.hallucination_stats(days=args.days)
        elif args.cmd == "rule-effectiveness":
            out = analyzer.rule_effectiveness(days=args.days)
        elif args.cmd == "suggestions":
            suggestions = analyzer.generate_revision_suggestions(days=args.days)
            if getattr(args, "submit", False):
                ids = analyzer.submit_suggestions_as_proposals(suggestions)
                out = {"suggestions": suggestions, "submitted_ids": ids, "count": len(ids)}
            else:
                out = {"suggestions": suggestions, "count": len(suggestions)}
        elif args.cmd == "trend":
            out = analyzer.trend(days=args.days)
        else:
            out = {"error": f"未知命令: {args.cmd}"}
    except Exception as e:
        out = {"error": str(e)}
        logger.exception("CLI 执行失败")

    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _main()
