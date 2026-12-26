"""Small, side-effect-free telemetry helpers for model usage records.

Prompts and results are hashed rather than persisted. ``result_changed`` is
process-scoped evidence for deciding whether a repeated purpose produced a
different result; it is not a cache or a billing metric.
"""
from __future__ import annotations

import hashlib
import threading
from typing import Any


_LOCK = threading.Lock()
_LAST_RESULT_DIGEST: dict[str, str] = {}


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:16]


def input_fingerprint(prompt: str = "", system_prompt: str = "") -> str:
    """Return a short stable fingerprint without storing prompt contents."""
    return _digest(f"system\n{system_prompt}\nuser\n{prompt}")


def result_observation(purpose: str, result: Any) -> dict[str, Any]:
    """Describe a result and its process-local change state."""
    key = str(purpose or "unspecified").strip() or "unspecified"
    digest = _digest(str(result or "")) if result is not None else ""
    with _LOCK:
        previous = _LAST_RESULT_DIGEST.get(key)
        _LAST_RESULT_DIGEST[key] = digest
    return {
        "result_digest": digest or None,
        "result_changed": None if previous is None else digest != previous,
        "result_change_scope": "process",
        "telemetry_version": 1,
    }


def reset_result_observation() -> None:
    """Clear process-local observations for isolated tests."""
    with _LOCK:
        _LAST_RESULT_DIGEST.clear()
