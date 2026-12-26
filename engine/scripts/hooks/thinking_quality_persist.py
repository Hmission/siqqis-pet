# D-FORMAT:v1
"""
思维链质检结果落盘 — 将 6 维度审计结果持久化到 feedback_events。

Usage:
    from scripts.hooks.thinking_quality_persist import persist_thinking_quality
    rid = persist_thinking_quality(trace_id, agent_id, quality_score, dimensions, duration_s=0)

修改前置条件:
- feedback_events 表已存在
- SiqqisCoreDataService.save_feedback 可用

修改约束:
- feedback_type 固定为 "thinking_quality"
- severity 由 quality_score 推导，采集失败不阻塞主流程
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _derive_severity(quality_score: float) -> str:
    """根据 quality_score 推导 severity。"""
    if quality_score < 0.4:
        return "critical"
    if quality_score < 0.6:
        return "warning"
    return "info"


def persist_thinking_quality(
    trace_id: str,
    agent_id: str,
    quality_score: float,
    dimensions: dict,
    duration_s: float = 0,
    findings_count: int = 0,
) -> int:
    """将思维链质检结果写入 feedback_events。返回记录 id。

    Args:
        trace_id: 链路 trace_id
        agent_id: 被质检的专工 id
        quality_score: 思维链总分 (0.0-1.0)
        dimensions: 各维度得分 D1-D6
        duration_s: 执行耗时（秒）
        findings_count: 发现数量

    Returns:
        写入的 feedback_events.id
    """
    from utils.env_bootstrap import bootstrap

    bootstrap()
    from siqqis_core.data_service import SiqqisCoreDataService

    severity = _derive_severity(quality_score)
    data = {
        "quality_score": quality_score,
        "dimensions": dimensions,
        "duration_s": duration_s,
        "findings_count": findings_count,
    }

    svc = SiqqisCoreDataService()
    return svc.save_feedback(
        trace_id=trace_id,
        agent_id=agent_id,
        feedback_type="thinking_quality",
        severity=severity,
        data=data,
    )
