#!/usr/bin/env python
"""Qoder PreToolUse hook - Git global reset/checkout guard (ADR-0263).

Blocks dangerous global git operations that affect the ENTIRE working tree.
Only path-specific (precise) git operations are allowed.

Enforcement logic:
  - git reset --hard (no path)          -> BLOCK (global destructive reset)
  - git checkout <commit> (no -- <path>) -> BLOCK (global detached HEAD)
  - git checkout <commit> -- <path>     -> ALLOW (precise path-specific)
  - git stash                           -> ALLOW (non-destructive)
  - git log/diff/show/status            -> ALLOW (read-only)
  - Bypass: SIQQIS_ALLOW_GIT_RESET=1 env var (emergency escape)

Exit codes:
  0 = allow (tool call proceeds)
  2 = block (tool call denied with guidance message)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOG_PATH = BASE_DIR / "logs" / "git_global_reset_guard.jsonl"
BYPASS_ENV = "SIQQIS_ALLOW_GIT_RESET"

# ── DANGEROUS patterns (global, no path specifier) ──
_BLOCK_PATTERNS = [
    re.compile(r"git\s+reset\s+--hard(?!.*\s--\s)", re.IGNORECASE),
    re.compile(r"git\s+reset\s+--mixed(?!.*\s--\s)", re.IGNORECASE),
    re.compile(
        r"git\s+checkout\s+(?!.*\s--\s)"
        r"(?:[a-f0-9]{7,}|HEAD|origin/|develop|main|master|release)\b",
        re.IGNORECASE,
    ),
]

# ── SAFE patterns ──
_ALLOW_PATTERNS = [
    re.compile(r"git\s+(reset|checkout)\s+.*\s--\s+", re.IGNORECASE),
    re.compile(r"git\s+checkout\s+-[bB]", re.IGNORECASE),
    re.compile(
        r"git\s+(log|diff|show|status|stash|branch|tag|remote|cherry-pick|revert|merge|pull|fetch|add|commit|push)",
        re.IGNORECASE,
    ),
]


def _extract_tool_name(payload: dict) -> str | None:
    for k in ("tool_name", "toolName", "name", "tool", "tool_use_id"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    return None


def _extract_command(payload: dict) -> str:
    ti = payload.get("tool_input") or payload.get("toolInput") or {}
    if isinstance(ti, dict):
        cmd = ti.get("command", "") or ti.get("cmd", "")
        if isinstance(cmd, str):
            return cmd
    return ""


def _check_dangerous(cmd: str) -> str | None:
    for pat in _ALLOW_PATTERNS:
        if pat.search(cmd):
            return None
    for pat in _BLOCK_PATTERNS:
        if pat.search(cmd):
            return f"BLOCKED: Global git operation detected: {cmd[:100]}"
    return None


def _log_event(cmd: str, blocked: bool, reason: str) -> None:
    try:
        log_dir = LOG_PATH.parent
        if not log_dir.exists():
            log_dir.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": time.time(),
            "iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "cmd": cmd[:200],
            "blocked": blocked,
            "reason": reason,
        }
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main() -> int:
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return 0
        payload = json.loads(raw)
    except Exception:
        return 0

    tool_name = _extract_tool_name(payload)
    if tool_name and tool_name.lower() not in ("bash", "terminal", "shell", "run_command"):
        return 0

    cmd = _extract_command(payload)
    if not cmd or "git" not in cmd.lower():
        return 0

    if os.environ.get(BYPASS_ENV):
        _log_event(cmd, False, "bypassed")
        return 0

    reason = _check_dangerous(cmd)
    if reason:
        _log_event(cmd, True, reason)
        msg = (
            "\n" + "=" * 60 + "\n"
            "  GIT GLOBAL RESET GUARD (ADR-0263)\n"
            "=" * 60 + "\n\n"
            "  " + reason + "\n\n"
            "  Global git reset/checkout destroys ALL files.\n\n"
            "  CORRECT alternatives:\n"
            "    git checkout <commit> -- editing_center/   (precise)\n"
            "    git checkout -- path/to/file.js            (single file)\n"
            "    git stash + git checkout develop            (safe switch)\n\n"
            "  Escape: set " + BYPASS_ENV + "=1 (emergency only)\n"
            "=" * 60 + "\n"
        )
        sys.stderr.write(msg)
        return 2

    _log_event(cmd, False, "allowed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
