"""W4 · 有界自主生活节律（siqqis_core.life_rhythm.v1）。

生命链 SSOT: docs/platform/SIQQIS_EMBODIED_CORE_ARCHITECTURE.md §20.4
执行清单: docs/superpowers/plans/2026-11-24-life-chain-w1-w5.md (Task 4)

铁律:
- 无证据不跳脉：evidence_quality=missing / 无可用证据引用 / 鲜度非 fresh → stop，不伪造事件。
- 预算与门禁显式：budget_remaining<=0 → stop；gate_posture ∉ {idle, agent_active} → stop。
- 每次 tick 至多一个有界事件（rest 或 reflection），budget_cost=1，无无限后台动画。
- rest 需求只认 recovery_status 的显式证据，不重算脉冲评分（无第二套评分）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

SCHEMA = "siqqis_core.life_rhythm.v1"
ALLOWED_GATE_POSTURES = {"idle", "agent_active"}
EVENT_KINDS = ("rest", "reflection")
EVENT_BUDGET_COST = 1

_REST_EXEMPT_RECOVERY_STATUSES = {"stable", "current"}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _stop(reason: str, budget_remaining: Any, gate_posture: Any) -> dict:
    return {
        "schema": SCHEMA,
        "generated_at": _utc_now_iso(),
        "status": "stopped",
        "reason": reason,
        "gate_posture": gate_posture,
        "budget_remaining": budget_remaining,
        "budget_after": budget_remaining,
        "event": None,
    }


def _needs_rest(self_state: dict) -> bool:
    recovery = self_state.get("recovery_status")
    data = recovery.get("data") if isinstance(recovery, dict) else None
    if not isinstance(data, dict):
        return False  # 无恢复证据 → 不猜 rest
    if data.get("needs_recovery") is True:
        return True
    status = data.get("status")
    if isinstance(status, str) and status and status not in _REST_EXEMPT_RECOVERY_STATUSES:
        return True
    return False


def _evidence_refs(self_state: dict) -> list:
    freshness = self_state.get("freshness")
    sources = freshness.get("sources") if isinstance(freshness, dict) else None
    if not isinstance(sources, dict):
        return []
    return sorted(
        name
        for name, meta in sources.items()
        if isinstance(meta, dict) and meta.get("status") == "available"
    )


def tick(self_state: dict, budget_remaining: Any, gate_posture: Any) -> dict:
    """一次有界节律心跳：要么显式 stop（带 reason），要么恰好一个 verified 事件。"""
    quality = self_state.get("evidence_quality") if isinstance(self_state, dict) else None
    if quality not in ("partial", "available"):
        return _stop("evidence_missing", budget_remaining, gate_posture)

    if isinstance(budget_remaining, bool) or not isinstance(budget_remaining, (int, float)):
        return _stop("budget_invalid", budget_remaining, gate_posture)
    if budget_remaining <= 0:
        return _stop("budget_exhausted", budget_remaining, gate_posture)

    if gate_posture not in ALLOWED_GATE_POSTURES:
        return _stop("gate_blocked", budget_remaining, gate_posture)

    freshness = self_state.get("freshness")
    tier = freshness.get("tier") if isinstance(freshness, dict) else None
    if tier in ("stale", "very_dead"):
        return _stop("evidence_stale", budget_remaining, gate_posture)
    if tier != "fresh":
        return _stop("evidence_missing", budget_remaining, gate_posture)

    refs = _evidence_refs(self_state)
    if not refs:
        return _stop("evidence_missing", budget_remaining, gate_posture)

    identity = self_state.get("identity") or {}
    if identity.get("status") != "available" or identity.get("freshness_tier") == "missing":
        return _stop("evidence_missing", budget_remaining, gate_posture)

    kind = "rest" if _needs_rest(self_state) else "reflection"
    session_scope = self_state.get("session_scope")
    session_id = session_scope.get("session_id") if isinstance(session_scope, dict) else None
    event = {
        "event_id": f"rhythm-{uuid4().hex}",
        "kind": kind,
        "evidence_refs": refs,
        "verified": True,  # 仅当 refs 非空且鲜度 fresh（上面已强制）才可能走到这里
        "budget_cost": EVENT_BUDGET_COST,
        "session_id": session_id,
        "created_at": _utc_now_iso(),
    }
    return {
        "schema": SCHEMA,
        "generated_at": _utc_now_iso(),
        "status": "event",
        "reason": None,
        "gate_posture": gate_posture,
        "budget_remaining": budget_remaining,
        "budget_after": budget_remaining - EVENT_BUDGET_COST,
        "event": event,
    }
