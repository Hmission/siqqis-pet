"""Shared ownership checks for bootstrap, query, snapshot writer and hooks.

Task state is session-owned. Subject identity and verified capability navigation
can be shared; another window's tasks require an explicit inheritance source.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from utils.host_identity import detect_host
from utils.subconscious_files import session_file_path

ROOT = Path(__file__).resolve().parents[2]
IDENTITY_REF = "docs/platform/KAL_CORE_COGNITION_CODEX.md"


def identity_anchor() -> dict[str, Any]:
    return {
        "subject": "SIQQIS_CORE/Kal",
        "continuity": ["state", "memory", "goal"],
        "model_role": "thinking_capacity",
        "principle_ref": IDENTITY_REF,
    }


def load_owned_snapshot(
    path: Path, *, session_id: str | None = None, inherit_session: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read current shard, then explicitly named predecessor; never shared tasks.

    Older shards without an embedded owner remain readable by their exact owned
    filename. A conflicting embedded owner fails closed. Invalid identifiers are
    rejected by the existing contained-path resolver.
    """
    sid = str(os.environ.get("DWS_SESSION", "") if session_id is None else session_id).strip()
    provenance: dict[str, Any] = {
        "current_session": sid, "current_host": detect_host(),
        "source_session": "", "source_host": "", "path": "", "status": "session_required",
    }
    if not sid:
        return {}, provenance
    candidates = [(sid, "current")]
    if inherit_session and inherit_session != sid:
        candidates.append((inherit_session, "explicit_inheritance"))
    failures = []
    for owner, status in candidates:
        selected = session_file_path(path, session_id=owner)
        try:
            snapshot = json.loads(selected.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            failures.append("missing")
            continue
        except (OSError, ValueError):
            failures.append("unreadable")
            continue
        if not isinstance(snapshot, dict):
            failures.append("invalid")
            continue
        declared = str(snapshot.get("session_id") or "").strip()
        if declared and declared != owner:
            failures.append("ownership_mismatch")
            continue
        provenance.update(
            source_session=owner, source_host=str(snapshot.get("host") or ""),
            path=str(selected), status=status, legacy_owner=not bool(declared),
        )
        return snapshot, provenance
    provenance.update(status=failures[-1], failures=failures)
    return {}, provenance
