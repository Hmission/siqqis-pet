"""
E1: Return Checkpoint 钩子 — 每次 return 自动保存变更 diff 快照，支持回滚。
通过 agent_router_hooks 注册，不直接修改 cmd_return()。
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_BASE = Path(__file__).resolve().parent.parent.parent
CHECKPOINT_DIR = _BASE / "data" / "checkpoints"
MAX_CHECKPOINTS = 30


def _save_diff(trace_id: str, base_hash: str | None) -> dict:
    """保存当前变更的 diff 到文件。"""
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)

    diff_ref = base_hash if base_hash else "HEAD"
    try:
        diff_output = subprocess.check_output(
            ["git", "diff", diff_ref],
            cwd=str(_BASE),
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except Exception as e:
        return {"saved": False, "error": str(e)}

    if not diff_output.strip():
        return {"saved": False, "reason": "no_changes"}

    diff_file = CHECKPOINT_DIR / f"{trace_id}.diff"
    diff_file.write_text(diff_output, encoding="utf-8")

    # 清理旧 checkpoint
    _cleanup_old_checkpoints()

    return {
        "saved": True,
        "file": str(diff_file.relative_to(_BASE)),
        "size_bytes": len(diff_output.encode("utf-8")),
    }


def _cleanup_old_checkpoints() -> None:
    """保留最近 MAX_CHECKPOINTS 个文件，删除旧的。"""
    diffs = sorted(CHECKPOINT_DIR.glob("*.diff"), key=lambda p: p.stat().st_mtime)
    while len(diffs) > MAX_CHECKPOINTS:
        oldest = diffs.pop(0)
        oldest.unlink(missing_ok=True)


def rollback(trace_id: str) -> dict:
    """回滚指定 trace_id 的变更。"""
    diff_file = CHECKPOINT_DIR / f"{trace_id}.diff"
    if not diff_file.exists():
        return {"ok": False, "error": f"Checkpoint not found: {trace_id}"}

    try:
        subprocess.check_output(
            ["git", "apply", "-R", str(diff_file)],
            cwd=str(_BASE),
            text=True,
            stderr=subprocess.STDOUT,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        return {"ok": True, "rolled_back": trace_id}
    except subprocess.CalledProcessError as e:
        return {"ok": False, "error": e.output}


def checkpoint_hook(ctx: dict) -> dict | None:
    """Return 钩子：保存 checkpoint diff。"""
    if ctx.get("source") == "governance":
        return None
    trace_id = ctx.get("trace_id", "unknown")
    base_hash = ctx.get("base_hash")
    return _save_diff(trace_id, base_hash)


def list_checkpoints() -> list[dict]:
    """列出所有可用 checkpoint。"""
    if not CHECKPOINT_DIR.exists():
        return []
    results = []
    for f in sorted(CHECKPOINT_DIR.glob("*.diff"), key=lambda p: p.stat().st_mtime, reverse=True):
        results.append(
            {
                "trace_id": f.stem,
                "size_bytes": f.stat().st_size,
                "created": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
            }
        )
    return results
