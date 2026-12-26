"""Session-owned subconscious paths and conservative stale-shard cleanup.

Used by body_sync, mind snapshots/query, outbox, loader, gate and closure.
A scoped reader never inherits another session's file when its own is missing.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

STALE_SHARD_SECONDS = 24 * 60 * 60
_SESSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_SHARD_RE = re.compile(r"subconscious_[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\.mdc")
_REDIRECT_RE = re.compile(r"^# 当前会话潜意识 → ([^\r\n]+)$", re.MULTILINE)


def _session_id(session_id: str | None) -> str:
    sid = (os.environ.get("DWS_SESSION", "") if session_id is None else session_id).strip()
    if sid and not _SESSION_RE.fullmatch(sid):
        raise ValueError("Invalid session identifier")
    return sid


def _contained_file(directory: Path, name: str) -> Path:
    if Path(name).name != name or "/" in name or "\\" in name:
        raise ValueError("Session file must stay in its declared directory")
    path = directory / name
    resolved = path.resolve()
    if resolved.parent != directory.resolve() or resolved.name != name:
        raise ValueError("Session file redirects outside its declared identity")
    return path


def session_file_path(path: Path, *, session_id: str | None = None) -> Path:
    """Select an existing per-session filename format, without global fallback."""
    path = Path(path)
    sid = _session_id(session_id)
    name = f"{path.stem}_{sid}{path.suffix}" if sid else path.name
    return _contained_file(path.parent, name)


def resolve_subconscious_path(main_file: Path, *, session_id: str | None = None) -> Path:
    """Prefer explicit session ownership; unscoped readers follow the shared pointer."""
    main_file = Path(main_file)
    if main_file.name != "subconscious.mdc":
        return _contained_file(main_file.parent, main_file.name)
    sid = _session_id(session_id)
    if sid:
        return session_file_path(main_file, session_id=sid)
    main_file = _contained_file(main_file.parent, main_file.name)
    if not main_file.exists():
        return main_file
    match = _REDIRECT_RE.search(main_file.read_text(encoding="utf-8-sig"))
    if match is None:
        return main_file
    name = match.group(1).strip()
    if not _SHARD_RE.fullmatch(name):
        raise ValueError("Invalid subconscious redirect target")
    return _contained_file(main_file.parent, name)



def _session_may_be_active(session_id: str) -> bool:
    """An old shard is retained while its registered owner is active or unreadable."""
    try:
        from scripts.agent.agent_router_state import get_session_state_file

        state_path = get_session_state_file(session_id)
        try:
            state = json.loads(state_path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return False
        if not isinstance(state, dict):
            return True
        return bool(state.get("active_agents") or state.get("current_activation_id") or state.get("current_agent"))
    except (OSError, ValueError, ImportError):
        return True  # Unknown ownership cannot authorize deletion.


def cleanup_stale_subconscious_files(
    rules_dir: Path, *, keep: str = "", now: float | None = None,
    stale_after_seconds: float = STALE_SHARD_SECONDS,
) -> dict:
    """Reap only expired shards; retain current, referenced and recently written files."""
    rules_dir = Path(rules_dir)
    if stale_after_seconds < 0:
        raise ValueError("Stale threshold must not be negative")
    protected = {"subconscious.mdc"}
    if keep:
        protected.add(_contained_file(rules_dir, keep).name)
    sid = _session_id(None)
    if sid:
        protected.add(session_file_path(rules_dir / "subconscious.mdc", session_id=sid).name)
    protected.add(resolve_subconscious_path(rules_dir / "subconscious.mdc", session_id="").name)
    cutoff = (time.time() if now is None else now) - stale_after_seconds
    removed = []
    for path in rules_dir.glob("subconscious_*.mdc"):
        if path.name in protected or not _SHARD_RE.fullmatch(path.name):
            continue
        path = _contained_file(rules_dir, path.name)
        try:
            if not path.is_file():
                continue
            stamp = path.stat().st_mtime_ns
            if path.stat().st_mtime >= cutoff:
                continue
            owner = path.stem[len("subconscious_"):]
            if _session_may_be_active(owner) or path.stat().st_mtime_ns != stamp:
                continue
            path.unlink()
            removed.append(path.name)
        except FileNotFoundError:
            continue
    return {"ok": True, "cleaned": len(removed), "files": removed}
