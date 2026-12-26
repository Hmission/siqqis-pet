# D-FORMAT:v1
"""
偏差检测结果落盘 — 将思维链质检的偏差（audit_alert/findings）持久化到 feedback_events。

Usage:
    from scripts.hooks.deviation_persist import persist_deviation
    rid = persist_deviation(trace_id, agent_id, quality_score, findings, dimensions=None)

修改前置条件:
- feedback_events 表已存在
- SiqqisCoreDataService.save_feedback 可用

修改约束:
- feedback_type 固定为 "deviation"
- severity 由 quality_score 和 findings 数量推导
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _derive_severity(quality_score: float, findings_count: int) -> str:
    """根据 quality_score 和 findings 数量推导 severity。"""
    if quality_score < 0.4 or findings_count >= 5:
        return "critical"
    if quality_score < 0.6 or findings_count >= 3:
        return "warning"
    return "info"


def persist_deviation(
    trace_id: str,
    agent_id: str,
    quality_score: float,
    findings: list[str],
    dimensions: dict | None = None,
) -> int:
    """将偏差检测结果写入 feedback_events。返回记录 id。

    Args:
        trace_id: 链路 trace_id
        agent_id: 被质检的专工 id
        quality_score: 思维链总分 (0.0-1.0)
        findings: 发现的问题列表
        dimensions: 可选，各维度得分

    Returns:
        写入的 feedback_events.id
    """
    from utils.env_bootstrap import bootstrap

    bootstrap()
    from siqqis_core.data_service import SiqqisCoreDataService

    severity = _derive_severity(quality_score, len(findings))
    data = {
        "quality_score": quality_score,
        "findings": findings[:10],
        "findings_count": len(findings),
    }
    if dimensions:
        data["dimensions"] = dimensions

    svc = SiqqisCoreDataService()
    return svc.save_feedback(
        trace_id=trace_id,
        agent_id=agent_id,
        feedback_type="deviation",
        severity=severity,
        data=data,
    )
