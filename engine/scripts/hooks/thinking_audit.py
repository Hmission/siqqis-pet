"""
ThinkingAuditRecord — 专工思维质量审计记录（Wave 66-8）

消费方：governance_health_check（统一评估面）、天观时间化
写入方：spot_check_persist（T1~T3 结果自动映射）
"""

from __future__ import annotations

import time
import json
from dataclasses import dataclass, field, asdict
from typing import List, Optional
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
_LOG_PATH = _BASE / "logs" / "thinking_audit.jsonl"


@dataclass
class DecisionPoint:
    check_id: str
    description: str
    passed: bool
    severity: str = "info"
    detail: str = ""


@dataclass
class ThinkingAuditRecord:
    trace_id: str
    agent_id: str
    decision_points: List[DecisionPoint] = field(default_factory=list)
    reasoning_quality_score: int = 0
    hallucination_flags: List[str] = field(default_factory=list)
    scope_violations: List[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ThinkingAuditRecord":
        dps = [DecisionPoint(**dp) if isinstance(dp, dict) else dp for dp in data.get("decision_points", [])]
        return cls(
            trace_id=data.get("trace_id", ""),
            agent_id=data.get("agent_id", ""),
            decision_points=dps,
            reasoning_quality_score=data.get("reasoning_quality_score", 0),
            hallucination_flags=data.get("hallucination_flags", []),
            scope_violations=data.get("scope_violations", []),
            timestamp=data.get("timestamp", time.time()),
        )

    @property
    def pass_rate(self) -> float:
        if not self.decision_points:
            return 1.0
        passed = sum(1 for dp in self.decision_points if dp.passed)
        return passed / len(self.decision_points)

    @property
    def has_hallucinations(self) -> bool:
        return len(self.hallucination_flags) > 0

    @property
    def has_scope_violations(self) -> bool:
        return len(self.scope_violations) > 0


def build_thinking_audit_from_spot_check(
    trace_id: str,
    agent_id: str,
    results: dict,
    details: str = "",
) -> ThinkingAuditRecord:
    """从 spot_check 结果自动构建 ThinkingAuditRecord。

    results 格式: {"T1": "pass"|"fail", "T2": "pass"|"fail"|"fixed", "T2_5": ..., "T3": ...}
    """
    record = ThinkingAuditRecord(trace_id=trace_id, agent_id=agent_id)

    tier_descriptions = {
        "T1": "存在性验证（代码是否真的落盘）",
        "T2": "逻辑抽检（代码逻辑正确性）",
        "T2_5": "数据层验证（数据格式与代码契约一致性）",
        "T3": "调用链验证（新依赖的定义存在性）",
    }

    for tier, desc in tier_descriptions.items():
        result = results.get(tier, "skip")
        if result == "skip":
            continue
        passed = result in ("pass", "fixed")
        record.decision_points.append(
            DecisionPoint(
                check_id=tier,
                description=desc,
                passed=passed,
                severity="high" if not passed else "info",
                detail=f"{tier}={result}",
            )
        )

    if results.get("T1") == "fail":
        record.hallucination_flags.append("T1_existence_fail: fast 声称的改动不存在")

    if results.get("T2") == "fail":
        record.scope_violations.append("T2_logic_fail: 逻辑大问题需重新路由")

    total = len(record.decision_points)
    if total > 0:
        passed_count = sum(1 for dp in record.decision_points if dp.passed)
        record.reasoning_quality_score = int(passed_count / total * 100)
    else:
        record.reasoning_quality_score = 100

    return record


def persist_thinking_audit(record: ThinkingAuditRecord) -> bool:
    """持久化 ThinkingAuditRecord 到 JSONL 日志。"""
    try:
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


def load_recent_audits(n: int = 20) -> List[ThinkingAuditRecord]:
    """加载最近 N 条审计记录。"""
    records = []
    try:
        if not _LOG_PATH.exists():
            return records
        lines = _LOG_PATH.read_text(encoding="utf-8").strip().split("\n")
        for line in lines[-n:]:
            if line.strip():
                records.append(ThinkingAuditRecord.from_dict(json.loads(line)))
    except Exception:
        pass
    return records
