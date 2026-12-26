# D-FORMAT:v1
"""
Return 时的反馈写入钩子 — 将 spot_check、deviation、pitfall 汇总写入 feedback_events。

Usage:
    from scripts.hooks.feedback_persist import on_return
    on_return(trace_id, agent_id, status, trace_data=...)

作为 return 钩子注册到 agent_router_hooks，在 cmd_return 时自动执行。

修改前置条件:
- feedback_events 表已存在
- SiqqisCoreDataService.save_feedback 可用

修改约束:
- 钩子失败不阻塞 return 主流程
- Wave 45.5: 写入 severity=critical 时触发 pitfall_collector
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "feedback_persist",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/hooks/feedback_persist.py"},
            "upstream": ["scripts/agent/agent_router_hooks.py"],
            "downstream": ["feedback_events"],
        }
    ],
}


def _trigger_pitfall_collector() -> None:
    """Wave 45.5: 写入 critical 反馈后触发 pitfall_collector 扫描。"""
    try:
        subprocess.run(
            [sys.executable, str(_ROOT / "scripts" / "agent" / "pitfall_collector.py")],
            cwd=str(_ROOT),
            timeout=30,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except Exception as e:
        logger.debug("pitfall_collector 触发失败（忽略）: %s", e)


def on_return(
    trace_id: str,
    agent_id: str,
    status: str,
    trace_data: dict | None = None,
) -> None:
    """return 时的反馈写入钩子。

    若 trace_data 中有 spot_check 信息，写入 feedback_events；
    若 trace_data 中有 deviation 信息，写入 feedback_events；
    若 status 为 failed/partial，写入 pitfall 类型反馈。
    """
    trace_data = trace_data or {}
    wrote_critical = False
    try:
        from utils.env_bootstrap import bootstrap

        bootstrap()
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()

        # spot_check: trace 中显式传入的质检结果
        spot_check = trace_data.get("spot_check") or trace_data.get("spot_check_results")
        if spot_check and isinstance(spot_check, dict):
            results = spot_check.get("results", spot_check)
            if isinstance(results, dict):
                sev = "critical" if any(str(v).lower() == "fail" for v in results.values()) else "warning"
                svc.save_feedback(
                    trace_id=trace_id,
                    agent_id=agent_id,
                    feedback_type="spot_check",
                    severity=sev,
                    data={"results": results, "details": spot_check.get("details", "")},
                )
                if sev == "critical":
                    wrote_critical = True

        # deviation: trace 中显式传入的偏差数据（与 thinking_chain_audit 内 persist 互补）
        deviation = trace_data.get("deviation") or trace_data.get("deviation_data")
        if deviation and isinstance(deviation, dict):
            quality_score = deviation.get("quality_score", 0.5)
            sev = "critical" if quality_score < 0.4 else ("warning" if quality_score < 0.6 else "info")
            svc.save_feedback(
                trace_id=trace_id,
                agent_id=agent_id,
                feedback_type="deviation",
                severity=sev,
                data=deviation,
            )
            if sev == "critical":
                wrote_critical = True

        # pitfall: status 为 failed/partial 时记录执行日志
        if status in ("failed", "partial"):
            sev = "critical" if status == "failed" else "warning"
            svc.save_feedback(
                trace_id=trace_id,
                agent_id=agent_id,
                feedback_type="pitfall",
                severity=sev,
                data={
                    "status": status,
                    "phase": trace_data.get("phase"),
                    "errors": trace_data.get("errors", []),
                    "findings": trace_data.get("findings", []),
                },
            )
            if sev == "critical":
                wrote_critical = True

        # Wave 45.5: 写入 critical 反馈后触发 pitfall_collector
        if wrote_critical:
            _trigger_pitfall_collector()
    except Exception as e:
        logger.warning("feedback_persist on_return: %s", e)


def _feedback_persist_hook(ctx: dict) -> dict | None:
    """Return 钩子实现：从 ctx 提取参数调用 on_return。"""
    trace_id = ctx.get("trace_id", "unknown")
    agent_id = ctx.get("agent_id", "unknown")
    status = ctx.get("status", "success")
    trace = ctx.get("trace") or {}
    on_return(trace_id, agent_id, status, trace_data=trace)
    return None
