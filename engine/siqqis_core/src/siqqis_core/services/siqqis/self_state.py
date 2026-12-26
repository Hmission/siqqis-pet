"""W2 SelfState single producer (siqqis_core.self_state.v1).

Life-chain SSOT: docs/platform/SIQQIS_EMBODIED_CORE_ARCHITECTURE.md §20.1
Missing evidence is explicit missing/partial/stale, never a healthy default.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.storage_roots import get_local_data_root

SCHEMA = "siqqis_core.self_state.v1"
SEVEN_SELF_KEYS = (
    "self_perception",
    "self_memory",
    "self_goal",
    "self_action",
    "self_learning",
    "self_relationship",
    "self_evolution",
)
_FIELDS = (
    "identity",
    "north_star",
    "seven_self",
    "sovereignty",
    "emotion_posture",
    "soma",
    "recovery_status",
    "commitments",
    "memory_refs",
    "relationship_refs",
    "lineage_refs",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _tier(age: Any) -> str:
    if not isinstance(age, (int, float)) or isinstance(age, bool):
        return "missing"
    if age <= 300:
        return "fresh"
    if age <= 3600:
        return "stale"
    return "very_dead"


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _source_age_from_ts(value: Any) -> float | None:
    parsed = _parse_ts(value)
    if parsed is None:
        return None
    return max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds())


def _normalize_source(value: Any) -> dict:
    if value is None:
        return {"status": "missing", "data": None, "source_age_sec": None, "freshness_tier": "missing"}
    if isinstance(value, dict) and "payload" in value:
        payload = value.get("payload")
        age = value.get("source_age_sec")
    else:
        payload = value
        age = None
    if payload is None:
        # 缺源（含信封 payload=None）永远 missing，不得因源龄 fresh 装 available。
        return {"status": "missing", "data": None, "source_age_sec": None, "freshness_tier": "missing"}
    tier = _tier(age)
    if tier == "fresh":
        status = "available"
    elif tier in {"stale", "very_dead"}:
        status = "stale"
    else:
        status = "partial"
    return {"status": status, "data": payload, "source_age_sec": age, "freshness_tier": tier}


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _ledger_refs(root: Path, directory: str, filename: str) -> dict | None:
    path = root / directory / filename
    if not path.exists():
        return None
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return None
    return {"payload": {"count": len(lines), "refs": lines}, "source_age_sec": max(0.0, time.time() - path.stat().st_mtime)}


def _default_sources(session_id: str | None) -> dict:
    root = get_local_data_root()
    sources: dict = {}
    snapshot = _read_json(root / "session_context" / "active_snapshot.json")
    if snapshot:
        age = _source_age_from_ts(snapshot.get("generated_at"))
        if snapshot.get("identity_anchor") is not None:
            sources["identity"] = {"payload": snapshot["identity_anchor"], "source_age_sec": age}
        if snapshot.get("north_star") is not None:
            sources["north_star"] = {"payload": snapshot["north_star"], "source_age_sec": age}
        if snapshot.get("session_id") is not None:
            sources["session"] = {"payload": {"session_id": snapshot["session_id"]}, "source_age_sec": age}
        if snapshot.get("experience_memory_status") == "available":
            sources["memory_refs"] = {"payload": {"recent_experiences": snapshot.get("recent_experiences", [])}, "source_age_sec": age}

    if session_id:
        gate_path = root / "session_runtime" / session_id / "gate_full_packet.json"
        gate = _read_json(gate_path)
        if gate:
            age = max(0.0, time.time() - gate_path.stat().st_mtime)
            obs = gate.get("observability_identity") or {}
            sources["sovereignty"] = {"payload": {
                "control_plane": obs.get("control_plane"),
                "gate_posture": obs.get("gate_posture"),
                "actor": gate.get("actor_identity"),
                "execution_guard": gate.get("execution_guard"),
                "routing_authority": gate.get("routing_authority"),
            }, "source_age_sec": age}
            layer = ((gate.get("perception") or {}).get("individual_layer_compressed")) or {}
            if layer.get("emotion_posture") is not None:
                sources["emotion_posture"] = {"payload": layer["emotion_posture"], "source_age_sec": age}
            if layer.get("recovery_status") is not None:
                sources["recovery_status"] = {"payload": layer["recovery_status"], "source_age_sec": age}
            if layer.get("proprioceptive_pulse") is not None:
                sources["soma"] = {"payload": layer["proprioceptive_pulse"], "source_age_sec": age}

    rel = _ledger_refs(root, "relationship_ledger", "relationships.jsonl")
    if rel is not None:
        sources["relationship_refs"] = rel
    lin = _ledger_refs(root, "controlled_lineage", "lineage.jsonl")
    if lin is not None:
        sources["lineage_refs"] = lin
    return sources


def build_self_state(sources: dict | None = None, session_id: str | None = None) -> dict:
    if sources is None:
        sources = _default_sources(session_id)

    fields: dict = {}
    for name in _FIELDS:
        if name == "seven_self":
            raw = sources.get(name)
            norm = _normalize_source(raw)
            payload = norm.get("data") or {}
            caps = payload.get("capabilities") if isinstance(payload, dict) else None
            fields[name] = {
                "status": norm["status"],
                "capabilities": {key: (caps or {}).get(key) for key in SEVEN_SELF_KEYS},
                "source_age_sec": norm["source_age_sec"],
                "freshness_tier": norm["freshness_tier"],
            }
        else:
            fields[name] = _normalize_source(sources.get(name))

    session_source = _normalize_source(sources.get("session"))
    source_session = (session_source.get("data") or {}).get("session_id") if isinstance(session_source.get("data"), dict) else None
    if session_id is None:
        session_scope = {"status": "missing", "session_id": None, "match": None}
    elif source_session is None:
        session_scope = {"status": "missing", "session_id": session_id, "match": None}
    elif source_session == session_id:
        session_scope = {"status": "available", "session_id": session_id, "match": True}
    else:
        session_scope = {"status": "partial", "session_id": session_id, "match": False, "reason": "session_mismatch"}

    ages = [field.get("source_age_sec") for field in fields.values() if isinstance(field.get("source_age_sec"), (int, float))]
    if not ages:
        overall_tier = "missing"
    else:
        tiers = [_tier(age) for age in ages]
        if "very_dead" in tiers:
            overall_tier = "very_dead"
        elif "stale" in tiers:
            overall_tier = "stale"
        elif "missing" in tiers:
            overall_tier = "missing"
        else:
            overall_tier = "fresh"

    freshness_sources = {
        name: {"status": field.get("status"), "freshness_tier": field.get("freshness_tier")}
        for name, field in fields.items()
        if field.get("source_age_sec") is not None
    }

    any_available = any(field.get("status") == "available" for field in fields.values())
    all_available = all(field.get("status") == "available" for field in fields.values())
    if all_available and session_scope["status"] == "available" and overall_tier == "fresh":
        evidence_quality = "available"
    elif any_available:
        evidence_quality = "partial"
    else:
        evidence_quality = "missing"

    return {
        "schema": SCHEMA,
        "generated_at": _utc_now_iso(),
        "session_scope": session_scope,
        **fields,
        "freshness": {"tier": overall_tier, "sources": freshness_sources},
        "evidence_quality": evidence_quality,
    }