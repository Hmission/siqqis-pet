"""Resolve the active host from runtime signals before repository directories.

Used by the router and session-mind recovery. This identifies the host, not the
model or the persistent SIQQIS_CORE subject. Explicit SIQQIS_HOST remains authoritative.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping


def detect_host(*, env: Mapping[str, str] | None = None, repo_root: Path | None = None) -> str:
    env = os.environ if env is None else env
    explicit = str(env.get("SIQQIS_HOST") or "").strip().lower()
    if explicit:
        return explicit
    for signals, host in (
        (("DSH_SESSION_ID",), "dsh"),
        (("QODERCNCLI_INTEGRATION_MODE",), "qoder"),
        (("CODEX_THREAD_ID", "CODEX_SESSION_ID"), "codex"),
    ):
        if any(str(env.get(signal) or "").strip() for signal in signals):
            return host
    root = repo_root or Path(__file__).resolve().parents[1]
    return "qoder" if (root / ".qoder").is_dir() else "cursor"
