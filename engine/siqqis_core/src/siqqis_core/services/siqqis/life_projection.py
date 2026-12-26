"""siqqis.life.v1 — semantic life state for the desktop-pet body.

Read-only composition over existing truth sources. The visual body/avatar stays
in the pet limb; this projection only answers what the life is doing now.
Missing/warming stays explicit; there is no idle fallback.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from siqqis_core.services.siqqis.platform_activity import build_platforms
from utils.storage_roots import get_king_evolution_root, get_local_data_root

SCHEMA = "siqqis.life.v1"
_FRESH_SEC = 300
_STALE_SEC = 3600
_ACTIVATION_HEARTBEAT_SEC = 30 * 60
_EVENTS_LOG_TAIL_BYTES = 64 * 1024
_EVENTS_RECENT_LIMIT = 3
_RETURN_KINDS = {"success": "task_done", "failed": "task_failed", "partial": "task_partial"}
_TERMINAL_BLOCK_POSTURES = {"governance_blocked", "session_unbound", "workspace_blocked", "lock_blocked"}

siqqis_life_router = APIRouter(prefix="/api/siqqis", tags=["siqqis"])

__siqqis_core_manifest__ = {
    "dimension": "execution",
    "domain": "siqqis",
    "capabilities": [
        {
            "id": "siqqis_life_projection",
            "file": "siqqis_core/src/siqqis_core/services/siqqis/life_projection.py",
            "type": "service",
            "tier": "core",
            "health_probe": {
                "method": "function_exists",
                "file": "siqqis_core/src/siqqis_core/services/siqqis/life_projection.py",
                "target": "siqqis_life_router",
            },
            "upstream": [
                "siqqis_core/src/siqqis_core/services/siqqis/self_state.py",
                "siqqis_core/src/siqqis_core/services/siqqis/observation_projection.py",
                "services/siqqis_snapshot_cache.py",
                "scripts/agent/agent_router_state.py",
                "data/session_context/active_snapshot.json",
            ],
            "downstream": ["/api/siqqis/life"],
            "related_routes": ["/api/siqqis/life"],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": "/api/siqqis/life",
                "rationale_if_none": "Consumed by the external desktop-pet limb; no mother-repo panel.",
            },
            "adr_trace": ["ADR-0407"],
            "notes": "Semantic life state for the pet body; avatar/pack stays client-side. "
                     "Missing/warming is explicit; no idle fallback. "
                     "Probe checks the exported siqqis_life_router symbol; 711 evidence is registered.",
        }
    ],
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _age_sec(value: Any) -> int | None:
    parsed = _parse_ts(value)
    if parsed is None:
        return None
    return max(0, int((datetime.now(timezone.utc) - parsed).total_seconds()))


def _norm_ts(value: Any) -> str | None:
    parsed = _parse_ts(value)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _tier(age: int | None) -> str:
    if age is None:
        return "unknown"
    if age <= _FRESH_SEC:
        return "fresh"
    if age <= _STALE_SEC:
        return "stale"
    return "very_dead"


def _freshness(value: Any, *, status: str = "measured") -> dict:
    age = _age_sec(value)
    tier = _tier(age)
    if status in ("missing", "offline"):
        tier = "missing"
    elif status in ("warming", "partial") and tier == "fresh":
        tier = "partial"
    return {"status": status, "tier": tier, "age_sec": age}


def _channel(observation: dict | None, channel_id: str) -> dict | None:
    for channel in (observation or {}).get("channels") or []:
        if channel.get("id") == channel_id:
            return channel
    return None


def _channel_freshness(channel: dict | None) -> dict:
    if not channel:
        return {"status": "missing", "tier": "missing", "age_sec": None}
    fresh = channel.get("freshness") or {}
    return {
        "status": channel.get("status") or "missing",
        "tier": fresh.get("tier") or "unknown",
        "age_sec": fresh.get("age_sec"),
    }


def _self_age(self_state: dict | None) -> int | None:
    ages = []
    for field in (self_state or {}).values():
        if isinstance(field, dict) and isinstance(field.get("source_age_sec"), (int, float)):
            ages.append(int(field["source_age_sec"]))
    return max(ages) if ages else None


def _body_field(self_state: dict | None, name: str) -> dict:
    field = (self_state or {}).get(name) or {}
    return {
        "status": field.get("status") or "missing",
        "data": field.get("data"),
        "age_sec": field.get("source_age_sec"),
        "tier": field.get("freshness_tier") or "missing",
    }


def _activation_state(agent_state: dict | None, session_id: str | None) -> dict:
    """本 session 是否仍有活体激活（心跳 ≤30min）。无激活即无在办任务。"""
    source = "agent_routing_state.session_views"
    if not session_id or not isinstance(agent_state, dict):
        return {"live": False, "reason": "session_unresolved", "heartbeat_age_sec": None, "source": source}
    view = (agent_state.get("session_views") or {}).get(session_id) or {}
    entries = view.get("active_agents") or []
    if not entries:
        return {"live": False, "reason": "no_active_activation", "heartbeat_age_sec": None, "source": source}
    now = datetime.now(timezone.utc)
    ages = []
    for entry in entries:
        parsed = _parse_ts(entry.get("last_heartbeat") or entry.get("routed_at"))
        if parsed is not None:
            ages.append(max(0, int((now - parsed).total_seconds())))
    if ages and min(ages) <= _ACTIVATION_HEARTBEAT_SEC:
        return {"live": True, "reason": "activation_heartbeat_fresh", "heartbeat_age_sec": min(ages), "source": source}
    return {
        "live": False,
        "reason": "activation_stale",
        "heartbeat_age_sec": min(ages) if ages else None,
        "source": source,
    }


def _task_block(snapshot: dict | None, agent_state: dict | None = None, session_id: str | None = None) -> dict:
    activation = _activation_state(agent_state, session_id)
    if not isinstance(snapshot, dict):
        return {
            "status": "missing",
            "active": False,
            "title": None,
            "phase": None,
            "todo_count": 0,
            "freshness": {"status": "missing", "tier": "missing", "age_sec": None},
            "activation": activation,
            "source": "session_context/active_snapshot.json",
        }
    focus = snapshot.get("current_focus")
    context = snapshot.get("task_context")
    todos = snapshot.get("in_progress_todos") or []
    title = focus if isinstance(focus, str) and focus.strip() else context if isinstance(context, str) else None
    fresh = _freshness(snapshot.get("generated_at"), status="measured" if title else "missing")
    time_ok = fresh["tier"] in ("fresh", "partial")
    active = bool(title) and time_ok and activation["live"]
    if not title:
        status = "missing"
    elif time_ok:
        status = "available"
    else:
        status = "stale"
    return {
        "status": status,
        "active": active,
        "title": title,
        "phase": "in_progress" if active else None,
        "todo_count": len(todos) if isinstance(todos, list) else 0,
        "freshness": fresh,
        "activation": activation,
        "source": "session_context/active_snapshot.json",
    }


def _notification_block() -> dict:
    """大王收件箱未读（与专工信箱 pending 是两个面）；未知即 missing，不猜 0。"""
    unread: int | None = None
    mtime_iso: str | None = None
    try:
        from scripts.agent.agent_inbox_utils import count_king_inbox_unread
        from utils.storage_roots import get_king_evolution_root

        unread = count_king_inbox_unread()
        outbox = get_king_evolution_root() / "outbox_to_user.json"
        if outbox.exists():
            mtime_iso = datetime.fromtimestamp(outbox.stat().st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        unread = None
    status = "measured" if isinstance(unread, int) else "missing"
    return {
        "status": status,
        "unread": unread,
        "freshness": _freshness(mtime_iso, status=status),
        "source": "king_evolution/outbox_to_user.json",
    }


def _event_title(entry: dict) -> str | None:
    for key in ("title", "task", "context"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            nested = value.get("title")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return None


def _read_jsonl_tail(path: Path) -> list[str] | None:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - _EVENTS_LOG_TAIL_BYTES))
            chunk = handle.read()
    except OSError:
        return None
    lines = chunk.decode("utf-8", errors="replace").splitlines()
    if size > _EVENTS_LOG_TAIL_BYTES and lines:
        lines = lines[1:]
    return lines


def _events_block(path: Path | None = None) -> dict:
    """agent return 行=任务完成事件；尾部 64KB 倒序取近 3 条，坏行跳过、无 status 不造 kind。"""
    log_path = path or (get_king_evolution_root() / "agent_routing_log.jsonl")
    lines = _read_jsonl_tail(log_path)
    if lines is None:
        return {
            "status": "missing",
            "recent": [],
            "source": "agent_routing_log",
            "freshness": _freshness(None, status="missing"),
        }
    rows = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("event") != "return":
            continue
        ts = _norm_ts(entry.get("timestamp"))
        status = entry.get("status")
        if ts is None or not isinstance(status, str) or not status.strip():
            continue
        status = status.strip()
        agent = entry.get("agent")
        rows.append((_parse_ts(ts), {
            "kind": _RETURN_KINDS.get(status, "task_done"),
            "agent": agent if isinstance(agent, str) and agent else None,
            "title": _event_title(entry),
            "return_status": status,
            "ts": ts,
        }))
    rows.sort(key=lambda row: row[0], reverse=True)
    recent = [row for _, row in rows[:_EVENTS_RECENT_LIMIT]]
    status = "measured" if recent else "missing"
    return {
        "status": status,
        "recent": recent,
        "source": "agent_routing_log",
        "freshness": _freshness(recent[0]["ts"] if recent else None, status=status),
    }


def _social_block(situation: dict | None) -> dict:
    if not isinstance(situation, dict):
        return {
            "status": "missing",
            "pending": None,
            "freshness": {"status": "missing", "tier": "missing", "age_sec": None},
            "source": "siqqis.situation.inbox_pending",
        }
    warming = bool(situation.get("warming"))
    pending = situation.get("inbox_pending")
    fresh = _freshness(situation.get("generated_at"), status="warming" if warming else "measured")
    if warming or not isinstance(pending, int):
        return {
            "status": "warming" if warming else "missing",
            "pending": None,
            "freshness": fresh,
            "source": "siqqis.situation.inbox_pending",
        }
    return {
        "status": "measured",
        "pending": pending,
        "freshness": fresh,
        "source": "siqqis.situation.inbox_pending",
    }


def _patrol_block(observation: dict | None, situation: dict | None) -> dict:
    channel = _channel(observation, "patrol")
    channel_value = (channel or {}).get("value")
    inspections = []
    inspections_status = "missing"
    if isinstance(situation, dict):
        orrery = situation.get("orrery_live") or {}
        raw = orrery.get("inspections")
        if situation.get("warming"):
            inspections_status = "warming"
        elif isinstance(raw, list):
            inspections_status = "measured"
            inspections = [
                {
                    "id": item.get("id"),
                    "label": item.get("label"),
                    "phase": item.get("phase"),
                    "event_key": item.get("event_key"),
                    "timestamp": item.get("timestamp"),
                }
                for item in raw
                if isinstance(item, dict)
            ]
    incoming = any(item.get("phase") == "incoming" for item in inspections)
    active_count = sum(1 for item in inspections if item.get("phase") in ("incoming", "active"))
    channel_fresh = _channel_freshness(channel)
    status = "measured" if channel and channel.get("status") == "measured" else "missing"
    if inspections_status == "warming":
        status = "partial" if status == "measured" else "warming"
    return {
        "status": status,
        "channel_status": channel_fresh["status"],
        "value": channel_value,
        "freshness": channel_fresh,
        "inspections": {
            "status": inspections_status,
            "items": inspections,
            "incoming": incoming,
            "active_count": active_count,
        },
    }


def _vitality_block(observation: dict | None, self_state: dict | None) -> dict:
    channel = _channel(observation, "vitals")
    value = (channel or {}).get("value") or {}
    body = {
        "emotion": _body_field(self_state, "emotion_posture"),
        "recovery": _body_field(self_state, "recovery_status"),
        "soma": _body_field(self_state, "soma"),
    }
    statuses = [body[key]["status"] for key in body]
    if channel and channel.get("status") == "measured" and all(s == "available" for s in statuses):
        status = "available"
    elif any(s in ("available", "partial") for s in statuses) or (channel and channel.get("status") == "measured"):
        status = "partial"
    else:
        status = "missing"
    soma_data = body["soma"].get("data") if isinstance(body["soma"].get("data"), dict) else {}
    quality = soma_data.get("measurement_quality") if isinstance(soma_data.get("measurement_quality"), dict) else {}
    if status == "available" and any(
        (quality.get(key) or {}).get("status") == "partial"
        for key in ("v", "p", "l", "c", "t", "g")
    ):
        status = "partial"
    return {
        "status": status,
        "data": {
            "bpm": value.get("bpm"),
            "rhythm": value.get("rhythm"),
            "alerts": value.get("alerts_count"),
            "liveness_feed": value.get("liveness_feed"),
            "recovery": body["recovery"]["data"],
            "emotion": body["emotion"]["data"],
            "soma": body["soma"]["data"],
            "evidence_quality": (self_state or {}).get("evidence_quality"),
        },
        "freshness": _channel_freshness(channel),
        "body": body,
    }


def _agent_block(agent_state: dict | None, session_id: str | None) -> dict:
    if not isinstance(agent_state, dict):
        return {
            "status": "missing",
            "current_agent": None,
            "routed_at": None,
            "activation_id": None,
            "trace_id": None,
            "control_owner": None,
            "fallback_pending": None,
            "freshness": {"status": "missing", "tier": "missing", "age_sec": None},
            "source": "agent_routing_state",
        }
    control = agent_state.get("control_plane") or {}
    view = (agent_state.get("session_views") or {}).get(session_id or "") or {}
    return {
        "status": "available" if agent_state.get("current_agent") else "missing",
        "current_agent": agent_state.get("current_agent"),
        "routed_at": agent_state.get("routed_at"),
        "activation_id": view.get("current_activation_id"),
        "trace_id": view.get("current_trace_id"),
        "control_owner": control.get("control_owner"),
        "fallback_pending": control.get("fallback_pending"),
        "freshness": _freshness(agent_state.get("routed_at")),
        "source": "agent_routing_state",
    }


def _activity(
    *,
    self_state: dict | None,
    observation: dict | None,
    situation: dict | None,
    task: dict,
    social: dict,
    patrol: dict,
    agent: dict,
) -> dict:
    recovery = ((self_state or {}).get("recovery_status") or {}).get("data") or {}
    recovery_status = recovery.get("status") if isinstance(recovery, dict) else None
    sovereignty = ((self_state or {}).get("sovereignty") or {}).get("data") or {}
    execution_guard = sovereignty.get("execution_guard") or {}
    allow_execute = execution_guard.get("allow_execute")
    gate_posture = sovereignty.get("gate_posture")
    health = (situation or {}).get("health") or {}
    block_files = health.get("block_files") if isinstance(health, dict) else None

    if recovery_status == "blocked" or (isinstance(block_files, int) and block_files > 0):
        return {"state": "alert", "reason": "recovery_blocked_or_block_files", "source": "self_state/situation"}
    if allow_execute is False or gate_posture in _TERMINAL_BLOCK_POSTURES or agent.get("fallback_pending"):
        return {"state": "waiting", "reason": "execution_guard_or_governance_pending", "source": "self_state/agent"}
    if task.get("active"):
        return {"state": "working", "reason": "active_snapshot.current_focus", "source": "active_snapshot"}
    if (patrol.get("inspections") or {}).get("incoming"):
        return {"state": "patrol", "reason": "inspection_incoming", "source": "situation.orrery_live"}
    if self_state is None or (self_state or {}).get("evidence_quality") == "missing":
        return {"state": "unknown", "reason": "self_state_missing_or_stale", "source": "self_state"}
    return {"state": "idle", "reason": "no_active_task_or_patrol", "source": "composite"}


def assemble_life(
    *,
    self_state: dict | None,
    observation: dict | None,
    situation: dict | None,
    agent_state: dict | None,
    active_snapshot: dict | None,
    session_id: str | None,
    notification: dict | None = None,
    events: dict | None = None,
    generated_at: str | None = None,
    platforms: dict | None = None,
) -> dict:
    task = _task_block(active_snapshot, agent_state, session_id)
    social = _social_block(situation)
    patrol = _patrol_block(observation, situation)
    vitality = _vitality_block(observation, self_state)
    agent = _agent_block(agent_state, session_id)
    notification_block = notification if isinstance(notification, dict) else _notification_block()
    platforms_block = platforms if isinstance(platforms, dict) else build_platforms()
    events_block = events if isinstance(events, dict) else _events_block()
    session_scope = (self_state or {}).get("session_scope") or {"status": "missing", "session_id": session_id, "match": None}
    activity = _activity(
        self_state=self_state,
        observation=observation,
        situation=situation,
        task=task,
        social=social,
        patrol=patrol,
        agent=agent,
    )

    observation_status = "missing" if observation is None else "measured"
    situation_status = "warming" if isinstance(situation, dict) and situation.get("warming") else ("measured" if situation else "missing")
    self_tier = ((self_state or {}).get("freshness") or {}).get("tier") or "missing"
    self_evidence = (self_state or {}).get("evidence_quality") or "missing"
    channel_statuses = [c.get("status") for c in (observation or {}).get("channels") or []]
    if self_state is None and observation is None:
        overall_tier = "missing"
    elif any(status == "missing" for status in channel_statuses) and self_evidence == "missing":
        overall_tier = "missing"
    elif any(status in ("warming", "missing") for status in channel_statuses) or situation_status == "warming" or self_evidence == "partial":
        overall_tier = "partial"
    elif self_tier in ("stale", "very_dead"):
        overall_tier = "stale"
    else:
        overall_tier = "fresh"

    ages = [
        age
        for age in (
            _self_age(self_state),
            _age_sec((situation or {}).get("generated_at")) if isinstance(situation, dict) else None,
            _age_sec((agent_state or {}).get("routed_at")) if isinstance(agent_state, dict) else None,
            _age_sec((active_snapshot or {}).get("generated_at")) if isinstance(active_snapshot, dict) else None,
        )
        if isinstance(age, int)
    ]
    observation_ages = [
        int(channel["freshness"]["age_sec"])
        for channel in (observation or {}).get("channels") or []
        if isinstance((channel.get("freshness") or {}).get("age_sec"), (int, float))
    ]
    freshness_sources = {
        "self": {"status": self_evidence, "tier": self_tier, "age_sec": _self_age(self_state)},
        "observation": {
            "status": observation_status,
            "tier": "partial" if any(status in ("warming", "missing") for status in channel_statuses) else ("fresh" if observation else "missing"),
            "age_sec": max(observation_ages) if observation_ages else None,
        },
        "situation": {
            "status": situation_status,
            "tier": "partial" if situation_status == "warming" else ("fresh" if situation else "missing"),
            "age_sec": _age_sec((situation or {}).get("generated_at")) if isinstance(situation, dict) else None,
        },
        "agent": {"status": agent.get("status"), "tier": agent.get("freshness", {}).get("tier"), "age_sec": agent.get("freshness", {}).get("age_sec")},
        "task": {"status": task.get("status"), "tier": task.get("freshness", {}).get("tier"), "age_sec": task.get("freshness", {}).get("age_sec")},
    }

    return {
        "schema": SCHEMA,
        "generated_at": generated_at or _utc_now_iso(),
        "session": {
            "id": session_id,
            "status": session_scope.get("status"),
            "match": session_scope.get("match"),
            "source": "self_state.session_scope",
        },
        "activity": activity,
        "task": task,
        "social": social,
        "notification": notification_block,
        "events": events_block,
        "patrol": patrol,
        "vitality": vitality,
        "agent": agent,
        "platforms": platforms_block,
        "observation": observation,
        "freshness": {
            "tier": overall_tier,
            "age_sec": max(ages) if ages else None,
            "sources": freshness_sources,
        },
    }


def _read_active_snapshot() -> dict | None:
    path = get_local_data_root() / "session_context" / "active_snapshot.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _read_situation() -> dict | None:
    try:
        from services.siqqis_snapshot_cache import get_siqqis_snapshot_cache

        return get_siqqis_snapshot_cache().get_snapshot(refresh=False)
    except Exception:
        return None


def _read_agent_state() -> dict | None:
    # 聚合文件是跨进程写态（route/return）的落点；read_state() 有进程内缓存，
    # 长驻 admin 会读到陈旧激活，因此这里文件优先、read_state 仅作 fallback。
    try:
        from scripts.agent import agent_router_state as router_state

        state_file = getattr(router_state, "STATE_FILE", None)
        if state_file is not None and state_file.exists():
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    try:
        from scripts.agent.agent_router_state import read_state

        state = read_state()
    except Exception:
        return None
    return state if isinstance(state, dict) else None


def _resolve_session_id(agent_state: dict | None, active_snapshot: dict | None, explicit: str | None) -> str | None:
    if explicit:
        return explicit
    control_owner = ((agent_state or {}).get("control_plane") or {}).get("control_owner")
    if isinstance(control_owner, str) and control_owner.strip():
        return control_owner
    snapshot_session = (active_snapshot or {}).get("session_id")
    if isinstance(snapshot_session, str) and snapshot_session.strip():
        return snapshot_session
    hint = (agent_state or {}).get("last_gate_session_hint")
    return hint if isinstance(hint, str) and hint.strip() else None


async def build_life(session_id: str | None = None) -> dict:
    from siqqis_core.services.siqqis.self_state import build_self_state
    from siqqis_core.services.siqqis.observation_projection import build_observation

    active_snapshot = _read_active_snapshot()
    agent_state = _read_agent_state()
    resolved = _resolve_session_id(agent_state, active_snapshot, session_id)
    self_state = build_self_state(session_id=resolved)
    observation = await build_observation()
    situation = _read_situation()
    return assemble_life(
        self_state=self_state,
        observation=observation,
        situation=situation,
        agent_state=agent_state,
        active_snapshot=active_snapshot,
        session_id=resolved,
    )


def _is_local(request: Request) -> bool:
    client = request.client
    return bool(client and client.host in ("127.0.0.1", "::1"))


@siqqis_life_router.get("/life")
async def life(request: Request, session_id: str | None = Query(None)) -> dict:
    if not _is_local(request):
        raise HTTPException(status_code=403, detail="life projection is local-only")
    return await build_life(session_id=session_id)