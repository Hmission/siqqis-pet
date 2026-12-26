"""
E10: Debug 时长追踪钩子 — 啄木鸟(zhuo-mu-niao) return 时自动记录 debug 时长。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def debug_track_hook(ctx: dict) -> dict | None:
    """仅在啄木鸟 return 时触发。"""
    agent_id = ctx.get("agent_id")
    if agent_id != "zhuo-mu-niao":
        return None

    duration = ctx.get("duration")
    status = ctx.get("status", "unknown")
    trace = ctx.get("trace") or {}

    try:
        from scripts.session.debug_session_tracker import end_session, ACTIVE_FILE

        # 如果有活跃 debug 会话，自动结束它
        if ACTIVE_FILE.exists():
            result_msg = trace.get("summary", f"Debug {status}")
            success = status == "success"
            result = end_session(result_msg, success)
            return {
                "auto_ended_session": True,
                "session_id": result.get("session_id"),
                "duration": result.get("duration_seconds"),
            }
        else:
            return {
                "tracked": True,
                "agent": agent_id,
                "duration_seconds": duration,
                "status": status,
            }
    except Exception as e:
        logger.debug("debug_track_hook: %s", e)
        return None
