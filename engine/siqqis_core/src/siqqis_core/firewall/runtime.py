from __future__ import annotations

import datetime as dt
from typing import Any, Mapping

STATE_ORDER = ("configured", "implemented", "mounted", "running", "observed")


def _parse_ts(value: str) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except (AttributeError, TypeError, ValueError):
        return None


def freshness(observation: Mapping[str, Any], *, now_ts: str | None = None, max_age_sec: int = 900) -> dict[str, Any]:
    now_ts = now_ts or dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    if observation.get("status") == "paused":
        return {"state": "paused", "reason": str(observation.get("reason") or "unspecified"), "age_sec": None}
    timestamp = observation.get("ts")
    parsed = _parse_ts(timestamp) if isinstance(timestamp, str) else None
    now = _parse_ts(now_ts)
    if parsed is None or now is None:
        return {"state": "unknown", "reason": "timestamp_missing_or_invalid", "age_sec": None}
    age = max(0, int((now - parsed).total_seconds()))
    state = "fresh" if age <= max_age_sec else "stale"
    return {"state": state, "age_sec": age, "max_age_sec": max_age_sec}


def assess_capabilities(
    states: Mapping[str, Mapping[str, Any]],
    *,
    observations: Mapping[str, Mapping[str, Any]] | None = None,
    source_status: Mapping[str, str] | None = None,
    now_ts: str | None = None,
    max_age_sec: int = 900,
) -> dict[str, Any]:
    now_ts = now_ts or dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    observations = observations or {}
    source_status = source_status or {}
    result: dict[str, Any] = {}
    effective_on = 0
    observed_on = 0
    for name, raw in states.items():
        configured = raw.get("configured") is True
        implemented = raw.get("implemented") is True
        mounted = raw.get("mounted") is True
        running = raw.get("running") is True
        observation = observations.get(name)
        state = "configured"
        if implemented:
            state = "implemented"
        if mounted:
            state = "mounted"
        if running:
            state = "running"
        if running and isinstance(observation, Mapping):
            state = "observed"
        quality = source_status.get(name, "ok" if isinstance(observation, Mapping) else "unknown")
        fresh = freshness(observation, now_ts=now_ts, max_age_sec=max_age_sec) if observation else freshness({}, now_ts=now_ts)
        effective = bool(configured and implemented and mounted and running and quality == "ok")
        if effective:
            effective_on += 1
        if effective and fresh["state"] == "fresh":
            observed_on += 1
        verdict = "unknown"
        if effective and fresh["state"] == "fresh":
            verdict = str(observation.get("verdict") or "unknown")
        result[name] = {
            "state": state,
            "configured": configured,
            "implemented": implemented,
            "mounted": mounted,
            "running": running,
            "observed": isinstance(observation, Mapping),
            "effective_enabled": effective,
            "data_quality": quality,
            "freshness": fresh,
            "security_verdict": verdict,
        }
    total = len(result)
    posture = "all_disabled" if effective_on == 0 else "full" if effective_on == total else "partial"
    security_values = {item["security_verdict"] for item in result.values()}
    security_verdict = "unknown" if "unknown" in security_values or not security_values else "alert" if security_values & {"alert", "engage"} else "quiet"
    return {
        "capabilities": result,
        "effective_on": effective_on,
        "observed_fresh_on": observed_on,
        "total": total,
        "posture": posture,
        "security_verdict": security_verdict,
    }
