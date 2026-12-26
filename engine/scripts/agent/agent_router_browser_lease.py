"""Browser MCP lease brief for agent_router gate/route/return outputs.

Derived from `BROWSER_MCP_LEASE_SOP.md` §三 W2. Surfaces the current owner_session
browser lease state into router packets so AI 自检 can see the bound slot before
calling any `mcp_chrome-devtools-session-*` tool.

Contract:
- compute_browser_lease(owner_session, owner_activation_id=None) returns a dict
  describing the slot owned by this session, or None if no lease / pool unavailable.
- inject_browser_lease(packet, owner_session=None) mutates packet in place; safe
  to call repeatedly (idempotent) and never raises (best-effort observation).

The helper deliberately depends only on browser_session_pool.status_command;
it never acquires/releases a slot. Acquisition stays gated by orchestrator.begin.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

DWS_SESSION_ENV = "DWS_SESSION"


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _expires_in_seconds(slot: dict, ttl_default: int = 300) -> int | None:
    last_hb = _parse_iso(slot.get("last_heartbeat"))
    if not last_hb:
        return None
    ttl = slot.get("lease_ttl_seconds") or ttl_default
    elapsed = (datetime.now(timezone.utc) - last_hb).total_seconds()
    remaining = int(ttl - elapsed)
    return remaining


def compute_browser_lease(
    owner_session: str | None,
    owner_activation_id: str | None = None,
) -> dict | None:
    """Return brief lease info for `owner_session`, or None when not held.

    Returns shape (when held):
        {
            "ok": True,
            "slot_id": "session-c",
            "lease_id": "lease-xxx",
            "mcp_server": "chrome-devtools-session-c",
            "port": 9225,
            "state": "leased",
            "owner_session": "<owner>",
            "owner_activation_id": "<act-id or None>",
            "purpose": "...",
            "healthy": True,
            "stale": False,
            "stale_reason": None,
            "expires_in_s": 280,
            "last_heartbeat": "2026-05-06T12:00:00+00:00",
            "browser_url": "http://127.0.0.1:9225",
            "locked_for_human_input": True,
        }

    Returns None when:
    - owner_session is empty / whitespace
    - pool config or registry unavailable
    - no slot is leased to this owner
    """
    if not owner_session or not str(owner_session).strip():
        return None
    try:
        from scripts.browser import browser_session_pool as _pool
    except Exception:
        return None
    try:
        report = _pool.status_command(None, None)
    except Exception:
        return None
    if not isinstance(report, dict) or not report.get("ok"):
        return None
    ttl_default = 300
    try:
        cfg = _pool.load_config()
        ttl_default = int(cfg.get("lease_ttl_seconds", ttl_default))
    except Exception:
        pass
    target = str(owner_session).strip()
    matches = [
        slot for slot in report.get("slots", []) if slot.get("owner_session") == target and slot.get("state") != "idle"
    ]
    if not matches:
        return None
    if owner_activation_id:
        prefer = [s for s in matches if s.get("owner_activation_id") == owner_activation_id]
        if prefer:
            matches = prefer
    healthy_first = sorted(
        matches,
        key=lambda s: (bool(s.get("stale")), s.get("slot_id") or ""),
    )
    slot = healthy_first[0]
    expires_in_s = _expires_in_seconds(slot, ttl_default=ttl_default)
    healthy = (not bool(slot.get("stale"))) and slot.get("state") == "leased"
    return {
        "ok": True,
        "slot_id": slot.get("slot_id"),
        "lease_id": slot.get("lease_id"),
        "mcp_server": slot.get("mcp_server"),
        "port": slot.get("port"),
        "state": slot.get("state"),
        "owner_session": slot.get("owner_session"),
        "owner_activation_id": slot.get("owner_activation_id"),
        "purpose": slot.get("purpose"),
        "healthy": healthy,
        "stale": bool(slot.get("stale")),
        "stale_reason": slot.get("stale_reason"),
        "expires_in_s": expires_in_s,
        "last_heartbeat": slot.get("last_heartbeat"),
        "browser_url": slot.get("browser_url"),
        "locked_for_human_input": slot.get("locked_for_human_input"),
        "tool_prefix": f"mcp_{slot.get('mcp_server')}_",
        "extra_owned_count": max(0, len(matches) - 1),
    }


def _resolve_owner_session(packet: dict, fallback: str | None) -> str | None:
    if fallback and str(fallback).strip():
        return str(fallback).strip()
    obs = packet.get("observability_identity")
    if isinstance(obs, dict):
        for k in ("resolved_session_id", "session_id"):
            v = obs.get(k)
            if v and str(v).strip():
                return str(v).strip()
    for k in ("session_id", "owner_session"):
        v = packet.get(k)
        if v and str(v).strip():
            return str(v).strip()
    sov = packet.get("task_handle", {})
    if isinstance(sov, dict):
        sov = sov.get("sovereignty") or {}
        if isinstance(sov, dict):
            v = sov.get("owner_session") or sov.get("session_id")
            if v and str(v).strip():
                return str(v).strip()
    env_v = os.environ.get(DWS_SESSION_ENV)
    if env_v and env_v.strip():
        return env_v.strip()
    return None


def _resolve_owner_activation(packet: dict) -> str | None:
    th = packet.get("task_handle")
    if isinstance(th, dict):
        act = th.get("activation") or {}
        if isinstance(act, dict):
            v = act.get("activation_id")
            if v and str(v).strip():
                return str(v).strip()
        sov = th.get("sovereignty") or {}
        if isinstance(sov, dict):
            v = sov.get("current_activation_id")
            if v and str(v).strip():
                return str(v).strip()
    for k in ("activation_id", "current_activation_id"):
        v = packet.get(k)
        if v and str(v).strip():
            return str(v).strip()
    return None


def inject_browser_lease(packet: Any, owner_session: str | None = None) -> None:
    """Mutate `packet` in place to add `browser_lease` field.

    Safe to call repeatedly. Never raises. If lease cannot be computed (no owner,
    pool unavailable, no slot held), the field is set to None to signal "未持有".
    """
    if not isinstance(packet, dict):
        return
    try:
        owner = _resolve_owner_session(packet, owner_session)
        if not owner:
            packet.setdefault("browser_lease", None)
            return
        activation = _resolve_owner_activation(packet)
        brief = compute_browser_lease(owner, owner_activation_id=activation)
        packet["browser_lease"] = brief
    except Exception:
        packet.setdefault("browser_lease", None)


__all__ = [
    "compute_browser_lease",
    "inject_browser_lease",
    "DWS_SESSION_ENV",
]
