"""
E5: 异常模式学习钩子 — failed return 时自动检测是否为新异常模式。
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_BASE = Path(__file__).resolve().parent.parent.parent


def exception_learn_hook(ctx: dict) -> dict | None:
    """仅在 status=failed 且 trace 含 error_message 时触发。"""
    if ctx.get("status") != "failed":
        return None

    trace = ctx.get("trace")
    if not trace or not isinstance(trace, dict):
        return None

    error_msg = trace.get("error_message") or trace.get("error") or trace.get("summary", "")
    if not error_msg:
        return None

    try:
        from scripts.agent.exception_handler import check_new_pattern

        result = check_new_pattern(str(error_msg))

        if result.get("is_new"):
            # 写入 inbox 建议大王录入
            _suggest_to_inbox(result, error_msg)

        return result
    except Exception as e:
        logger.warning("exception_learn_hook failed: %s", e)
        return {"error": str(e)}


def _suggest_to_inbox(result: dict, error_msg: str) -> None:
    """将新异常模式建议写入 agent_inbox。"""
    import json
    from datetime import datetime, timezone

    inbox_dir = _BASE / "data" / "agent_inbox" / "pending"
    inbox_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    msg = {
        "type": "exception_pattern_suggestion",
        "error_type": result.get("error_type", "unknown"),
        "error_sample": str(error_msg)[:200],
        "suggestion": result.get("suggestion", ""),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
    }

    path = inbox_dir / f"{ts}_exception_pattern.json"
    path.write_text(json.dumps(msg, ensure_ascii=False, indent=2), encoding="utf-8")
