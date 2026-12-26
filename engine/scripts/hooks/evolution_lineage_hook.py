"""D8 演化谱系钩子：return 时记录执行谱系到 lineage.jsonl。"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("hooks.evolution_lineage")

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def evolution_lineage_hook(ctx: dict) -> dict:
    """Return 钩子：将本次执行记录追加到演化谱系。

    仅在 status=success 且有 changed_files 时触发，避免噪声。
    异步写入，不阻塞 return。
    """
    result = {"hook": "evolution_lineage", "status": "skipped"}

    if ctx.get("status") != "success":
        return result
    if not ctx.get("changed_files"):
        return result

    try:
        from scripts.agent.evolution_lineage import _append as _lineage_append
        import uuid
        from datetime import datetime, timezone

        entry = {
            "id": str(uuid.uuid4())[:8],
            "type": "execution_record",
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "trace_id": ctx.get("trace_id", "unknown"),
            "agent_id": ctx.get("agent_id", "unknown"),
            "status": ctx.get("status"),
            "files_changed": len(ctx.get("changed_files", [])),
            "duration": ctx.get("duration"),
            "phase": ctx.get("trace", {}).get("phase", "exec"),
        }
        hook_results = ctx.get("hook_results") if isinstance(ctx.get("hook_results"), dict) else {}
        blocking_results = ctx.get("blocking_results") if isinstance(ctx.get("blocking_results"), dict) else {}
        framework_usage = hook_results.get("framework_usage") if isinstance(hook_results, dict) else {}
        if not framework_usage and isinstance(blocking_results, dict):
            framework_usage = blocking_results.get("framework_usage") or {}
        trace = ctx.get("trace") if isinstance(ctx.get("trace"), dict) else {}
        framework_tag = (
            (framework_usage or {}).get("framework_tag") or trace.get("framework_tag") or ctx.get("framework_tag")
        )
        framework_lifecycle_event = (
            (framework_usage or {}).get("framework_lifecycle_event")
            or trace.get("framework_lifecycle_event")
            or ctx.get("framework_lifecycle_event")
        )
        framework_adoption_token = (
            (framework_usage or {}).get("framework_adoption_token")
            or trace.get("framework_adoption_token")
            or trace.get("adoption_token")
            or ctx.get("framework_adoption_token")
        )
        if framework_tag:
            entry["framework_tag"] = framework_tag
        if framework_lifecycle_event:
            entry["framework_lifecycle_event"] = framework_lifecycle_event
        if framework_adoption_token:
            entry["framework_adoption_token"] = framework_adoption_token

        _lineage_append(entry)

        result["status"] = "recorded"
        result["lineage_id"] = entry["id"]

    except Exception as e:
        logger.warning("evolution_lineage_hook 写入失败: %s", e)
        result["status"] = "error"
        result["error"] = str(e)

    return result
