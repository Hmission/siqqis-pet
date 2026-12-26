# D-FORMAT:v1
"""
Spot-check 结果落盘 — 将 Opus 质检结果持久化到 feedback_events。

Usage:
    # 程序化调用
    from scripts.hooks.spot_check_persist import persist_spot_check
    rid = persist_spot_check(trace_id, agent_id, results, details)

    # 命令行
    python scripts/hooks/spot_check_persist.py '{"trace_id":"x","agent_id":"y","results":{"T1":"pass","T2":"pass"}}'

修改前置条件:
- feedback_events 表已存在
- SiqqisCoreDataService.save_feedback 可用

修改约束:
- feedback_type 固定为 "spot_check"
- severity 由 results 自动推导
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "spot_check_persist",
            "type": "function",
            "tier": "core",
            "health_probe": {
                "method": "function_exists",
                "target": "persist_spot_check",
                "file": "scripts/hooks/spot_check_persist.py",
            },
            "upstream": ["scripts/hooks/spot_check_persist.py"],
            "downstream": ["feedback_events"],
        }
    ],
}

logger = logging.getLogger(__name__)

# 确保项目根在 path 中
_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _derive_severity(results: dict) -> str:
    """根据 results 推导 severity：全 pass=info，有 fixed/warn=warning，有 fail=critical。"""
    vals = [str(v).lower() for v in results.values() if v]
    if any(v == "fail" for v in vals):
        return "critical"
    if any(v in ("fixed", "warn") for v in vals):
        return "warning"
    return "info"


def _derive_overall(results: dict) -> str:
    """推导 overall：pass | partial | fail（warn 视为 partial，便于周统计，不改变 pass/fail 门禁）。"""
    vals = [str(v).lower() for v in results.values() if v]
    if any(v == "fail" for v in vals):
        return "fail"
    if any(v == "fixed" for v in vals):
        return "partial"
    if any(v == "warn" for v in vals):
        return "partial"
    return "pass"


def persist_spot_check(
    trace_id: str,
    agent_id: str,
    results: dict,
    details: str = "",
) -> int:
    """将 spot-check 结果写入 feedback_events。返回记录 id。

    Args:
        trace_id: 链路 trace_id
        agent_id: 被质检的专工 id
        results: {"T1": "pass"|"fail", "T2": "pass"|"fail"|"fixed", "T2_5": "pass"|"fail"|"skip", "T3": "pass"|"fail"|"skip"}
        details: 可选说明

    Returns:
        写入的 feedback_events.id
    """
    from utils.env_bootstrap import bootstrap

    bootstrap()
    from siqqis_core.data_service import SiqqisCoreDataService

    severity = _derive_severity(results)
    overall = _derive_overall(results)
    data = {"results": results, "details": details, "overall": overall}

    svc = SiqqisCoreDataService()
    record_id = svc.save_feedback(
        trace_id=trace_id,
        agent_id=agent_id,
        feedback_type="spot_check",
        severity=severity,
        data=data,
    )

    # Wave 66-9: 自动生成 ThinkingAuditRecord
    try:
        from scripts.hooks.thinking_audit import build_thinking_audit_from_spot_check, persist_thinking_audit

        audit = build_thinking_audit_from_spot_check(trace_id, agent_id, results, details)
        persist_thinking_audit(audit)
    except Exception as _ta_err:
        logger.debug("thinking_audit 生成失败: %s", _ta_err)

    return record_id


def _main() -> None:
    """命令行入口：接受 JSON 字符串参数。"""
    if len(sys.argv) < 2:
        print("Usage: python spot_check_persist.py '<json>'", file=sys.stderr)
        sys.exit(1)
    raw = sys.argv[1]
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"Invalid JSON: {e}", file=sys.stderr)
        sys.exit(2)
    trace_id = payload.get("trace_id", "unknown")
    agent_id = payload.get("agent_id", "unknown")
    results = payload.get("results", {})
    details = payload.get("details", "")
    rid = persist_spot_check(trace_id, agent_id, results, details)
    print(json.dumps({"id": rid, "trace_id": trace_id, "agent_id": agent_id}))


if __name__ == "__main__":
    _main()
