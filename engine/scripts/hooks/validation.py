"""
E3: 变更校验钩子 — return 时自动对变更文件做 import/lint 检查。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def _is_smoke_only_exec(ctx: dict) -> bool:
    """识别“只验不改”的 smoke 执行回合，避免被代码校验误伤。"""
    trace = ctx.get("trace") if isinstance(ctx.get("trace"), dict) else {}
    phase = str(trace.get("phase") or ctx.get("phase") or "").strip().lower()
    text_parts = [
        str(ctx.get("task_context") or ""),
        str(ctx.get("feedback") or ""),
        str(trace.get("summary") or ""),
        str(trace.get("conclusion") or ""),
    ]
    haystack = " ".join(text_parts).lower()
    smoke_hit = any(k in haystack for k in ("smoke", "活检", "验收", "端到端"))
    return phase == "exec" and smoke_hit


def validation_hook(ctx: dict) -> dict | None:
    """仅在非治理 return 且有变更文件时触发。"""
    if ctx.get("source") == "governance":
        return None
    if _is_smoke_only_exec(ctx):
        return {"skipped": True, "reason": "smoke_only_exec"}

    changed_files = ctx.get("changed_files")
    if not changed_files:
        return None

    # 只检查 Python 文件
    py_files = [f for f in changed_files if f.endswith(".py")]
    if not py_files:
        return {"skipped": True, "reason": "no_python_files"}

    try:
        from scripts.governance.validate_changes import validate_files

        result = validate_files(py_files)
        return result
    except Exception as e:
        logger.warning("validation_hook failed: %s", e)
        return {"error": str(e)}
