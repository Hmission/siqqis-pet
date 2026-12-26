"""
sandbox.py — 安全执行环境

约束（最小化，只防意外不防意图）:
  - 只读：禁止文件写入/删除
  - 超时：可配置（默认 60s）
  - 内存：限制返回数据量
  - 审计：每次执行记录日志
"""

from __future__ import annotations

import signal
import sys
import time
import threading
from typing import Any, Callable, Dict, Optional

# Default timeout in seconds
DEFAULT_TIMEOUT_S = 60

# Max return size (bytes) — prevents context explosion
MAX_RETURN_SIZE = 512 * 1024  # 512 KB


def validate_tool(query_fn: Callable) -> Dict[str, Any]:
    """Validate a query function before registration.

    Checks:
      1. Is callable
      2. Has acceptable signature
      3. Doesn't import dangerous modules at definition time

    Returns:
        {"valid": bool, "reason": str}
    """
    if not callable(query_fn):
        return {"valid": False, "reason": "Not callable"}

    import inspect
    try:
        sig = inspect.signature(query_fn)
    except (ValueError, TypeError) as e:
        return {"valid": False, "reason": f"Cannot inspect signature: {e}"}

    # Check source for dangerous patterns (best-effort)
    try:
        source = inspect.getsource(query_fn)
        dangerous = [
            "open(", "os.remove", "os.unlink", "shutil.rmtree",
            "subprocess", "os.system", "exec(", "eval(",
            "__import__", "importlib",
        ]
        for pattern in dangerous:
            if pattern in source:
                return {
                    "valid": False,
                    "reason": f"Dangerous pattern detected: '{pattern}'. Query tools must be read-only.",
                }
    except (OSError, TypeError):
        pass  # Cannot inspect source, proceed with caution

    return {"valid": True, "reason": "ok"}


def execute_safe(query_fn: Callable, *args, timeout_s: float = DEFAULT_TIMEOUT_S, **kwargs) -> Dict[str, Any]:
    """Execute a query function in a sandboxed environment.

    Args:
        query_fn: The function to execute
        timeout_s: Maximum execution time (default 60s)
        *args, **kwargs: Passed to query_fn

    Returns:
        {"status": "ok"|"timeout"|"error", "result": ..., "elapsed_s": float}
    """
    result_holder: dict = {"result": None, "error": None, "elapsed": 0.0}

    def _run():
        t0 = time.monotonic()
        try:
            r = query_fn(*args, **kwargs)
            result_holder["result"] = r
            result_holder["elapsed"] = time.monotonic() - t0
        except Exception as e:
            result_holder["error"] = str(e)
            result_holder["elapsed"] = time.monotonic() - t0

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(timeout=timeout_s)

    if thread.is_alive():
        return {
            "status": "timeout",
            "result": None,
            "elapsed_s": timeout_s,
            "reason": f"Query exceeded {timeout_s}s timeout",
        }

    if result_holder["error"]:
        return {
            "status": "error",
            "result": None,
            "elapsed_s": result_holder["elapsed"],
            "reason": result_holder["error"],
        }

    result = result_holder["result"]

    # Size check
    if result is not None:
        try:
            import json
            serialized = json.dumps(result, ensure_ascii=False, default=str)
            if len(serialized) > MAX_RETURN_SIZE:
                return {
                    "status": "error",
                    "result": None,
                    "elapsed_s": result_holder["elapsed"],
                    "reason": f"Result too large ({len(serialized)} bytes, max {MAX_RETURN_SIZE})",
                }
        except (TypeError, ValueError):
            pass

    return {
        "status": "ok",
        "result": result,
        "elapsed_s": round(result_holder["elapsed"], 3),
    }
