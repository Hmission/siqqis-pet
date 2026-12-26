"""siqqis observation projection — audience-gated status lines (siqqis.observation.v1).

O1: a non-empty conclusion requires evidence (feed + freshness); missing is null + reason.
King channels carry internal governance/vitals (C, local only).
Community carries only frozen self/growth values; the envelope adds no new data fields.
Synthetic/warming sources never emit liveness numbers.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

from utils.storage_roots import PROJECT_ROOT, get_data_root

SCHEMA = "siqqis.observation.v1"
CONFIG_SCHEMA = "siqqis.observation.config.v1"
CONFIG_PATH = PROJECT_ROOT / "config" / "siqqis_observation.json"
AUDIENCES = ("king", "community")
_CACHE_TTL_SEC = 10.0

observation_router = APIRouter(tags=["siqqis"])

__siqqis_core_manifest__ = {
    "dimension": "execution",
    "domain": "siqqis",
    "capabilities": [
        {
            "id": "siqqis_observation_projection",
            "file": "siqqis_core/src/siqqis_core/services/siqqis/observation_projection.py",
            "type": "service",
            "tier": "core",
            "health_probe": {
                "method": "function_exists",
                "file": "siqqis_core/src/siqqis_core/services/siqqis/observation_projection.py",
                "target": "observation_router",
            },
            "upstream": [
                "services/siqqis_snapshot_cache.py",
                "siqqis_core/src/siqqis_core/api/mother_projection_router.py",
                "siqqis_core/src/siqqis_core/services/siqqis/vitals_body.py",
                "data/governance/evolution_loop_health.json",
                "siqqis_core/src/siqqis_core/services/siqqis/self_state.py",
                "siqqis_core/src/siqqis_core/services/siqqis/growth_projection.py",
            ],
            "downstream": ["/api/siqqis/observation"],
            "related_routes": ["/api/siqqis/observation"],
            "observability_surface": {
                "siqqis_panel": "siqqis_observation_rain",
                "api_endpoint": "/api/siqqis/observation",
                "rationale_if_none": None,
            },
            "adr_trace": ["ADR-0409", "ADR-0410", "ADR-0413"],
            "notes": "对外唯一观测口：king 六通道 / community 仅冻结 self+growth；缺测 null+empty_reason，"
                     "synthetic/warming 不出活性数值。health_probe 检查 observation_router 导出符号；"
                     "711 证据见 config/capability_711_evidence.json。",
        }
    ],
}

_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, dict]] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _age_sec(ts: Any) -> int | None:
    if not isinstance(ts, str) or not ts:
        return None
    try:
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - parsed).total_seconds()))


def _fresh(age_sec: int | None, tier: str = "unknown") -> dict:
    return {"tier": tier, "age_sec": age_sec}


def _channel(
    channel_id: str,
    label: str,
    status: str,
    value: dict | None,
    empty_reason: str | None,
    freshness: dict,
    feed: str,
) -> dict:
    return {
        "id": channel_id,
        "label": label,
        "status": status,
        "value": value,
        "empty_reason": empty_reason,
        "freshness": freshness,
        "feed": feed,
    }


def resolve_audience() -> str:
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if data.get("schema") != CONFIG_SCHEMA:
        raise ValueError(f"unsupported observation config schema: {data.get('schema')!r}")
    audience = data.get("audience")
    if audience not in AUDIENCES:
        raise ValueError(f"invalid observation audience: {audience!r}")
    return audience


def _governance_channel(situation: dict | None, patrol: dict | None) -> dict:
    offline = situation is None
    warming = bool((situation or {}).get("warming"))
    orrery = (situation or {}).get("orrery_live") or {}
    summary = ((patrol or {}).get("data") or {}).get("checks_summary") or {}
    score = None
    if not offline and not warming:
        score = orrery.get("governanceScore")
        if score is None:
            score = ((situation or {}).get("governance") or {}).get("score")
    if offline:
        status, reason = "offline", "situation_unavailable"
    elif warming:
        status, reason = "warming", "warming"
    elif score is None:
        status, reason = "missing", "score_missing"
    else:
        status, reason = "measured", None
    value = None
    if score is not None:
        value = {
            "score": score,
            "passed": summary.get("passed"),
            "failed": summary.get("failed"),
            "checks_total": summary.get("total"),
        }
    tier = "fresh" if status == "measured" else "unknown"
    return _channel(
        "governance", "治理", status, value, reason,
        _fresh(_age_sec((situation or {}).get("generated_at")), tier),
        "situation.orrery_live",
    )


def _patrol_channel(patrol: dict | None) -> dict:
    data = (patrol or {}).get("data") or {}
    if (patrol or {}).get("status") == "ok" and data:
        items = data.get("patrol_items") or []
        warn = sum(1 for item in items if str(item.get("status", "")).lower() == "warn")
        summary = data.get("checks_summary") or {}
        value = {
            "checks_total": summary.get("total"),
            "warn_count": warn,
            "fail_count": summary.get("failed"),
            "last_check": data.get("last_check"),
        }
        return _channel(
            "patrol", "巡检", "measured", value, None,
            _fresh(_age_sec(data.get("last_check")), "fresh"),
            "patrol.status",
        )
    reason = (patrol or {}).get("reason") or "patrol_unavailable"
    return _channel("patrol", "巡检", "missing", None, reason, _fresh(None), "patrol.status")


def _vitals_channel(vitals: dict | None) -> dict:
    ecg = (vitals or {}).get("ecg") or {}
    feed = ecg.get("data_source")
    if vitals is None:
        status, value, reason = "missing", None, "vitals_unavailable"
    elif feed in (None, "synthetic", "error"):
        status = "missing"
        value = None
        reason = "synthetic_source" if feed == "synthetic" else "vitals_unavailable"
    else:
        status = "measured"
        value = {
            "bpm": ecg.get("bpm"),
            "rhythm": ecg.get("rhythm"),
            "eeg_mode": ((vitals or {}).get("eeg") or {}).get("mode"),
            "alerts_count": ((vitals or {}).get("ultrasound") or {}).get("alerts_count"),
            "liveness_feed": feed,
        }
        reason = None
    return _channel(
        "vitals", "体征", status, value, reason,
        _fresh(ecg.get("source_age_sec"), ecg.get("freshness_tier") or "unknown"),
        "vitals.ecg",
    )


def _loop_channel(loop: dict | None) -> dict:
    health = (loop or {}).get("loop_health") or {}
    if loop is None:
        return _channel("loop", "演化", "missing", None, "loop_unavailable", _fresh(None), "evolution.loop_health")
    if not health:
        return _channel("loop", "演化", "missing", None, "no_data_yet", _fresh(None), "evolution.loop_health")
    value = {
        "stages_total": health.get("total_stages"),
        "active_count": health.get("active_count"),
        "weak_count": health.get("weak_count"),
        "broken_count": len(health.get("broken_stages") or []),
        "overall": health.get("overall"),
    }
    return _channel("loop", "演化", "measured", value, None, _fresh(None), "evolution.loop_health")


def _self_channel(self_state: dict | None) -> dict:
    state = self_state or {}
    quality = state.get("evidence_quality")
    freshness = state.get("freshness") if isinstance(state.get("freshness"), dict) else {}
    value = None
    if quality in (None, "missing"):
        status, reason = "missing", "self_missing"
    else:
        status, reason = "measured", None
        value = {"evidence_quality": quality, "freshness_tier": freshness.get("tier")}
    return _channel("self", "自我", status, value, reason, _fresh(None, freshness.get("tier") or "unknown"), "self_state")


def _growth_channel(growth: dict | None) -> dict:
    sections = {
        key: growth.get(key)
        for key in ("skill_tree", "thinking", "context_gain", "evolution")
        if isinstance((growth or {}).get(key), dict)
    }
    if not sections or not any(block.get("status") == "available" for block in sections.values()):
        return _channel("growth", "成长", "missing", None, "growth_missing", _fresh(None), "growth_projection")
    return _channel("growth", "成长", "measured", sections, None, _fresh(None), "growth_projection")


def _headline(channels: list[dict]) -> dict:
    for channel in channels:
        if channel["status"] != "measured":
            severity = "warn" if channel["status"] in ("missing", "offline") else "info"
            return {"text": f"{channel['label']}·{channel['status']}", "severity": severity}
    return {"text": "观测就绪", "severity": "info"}


def assemble_observation(
    audience: str,
    *,
    situation: dict | None = None,
    patrol: dict | None = None,
    vitals: dict | None = None,
    loop: dict | None = None,
    self_state: dict | None = None,
    growth: dict | None = None,
    generated_at: str | None = None,
) -> dict:
    if audience not in AUDIENCES:
        raise ValueError(f"invalid observation audience: {audience!r}")
    self_channel = _self_channel(self_state)
    growth_channel = _growth_channel(growth)
    if audience == "community":
        channels = [self_channel, growth_channel]
    else:
        channels = [
            _governance_channel(situation, patrol),
            _patrol_channel(patrol),
            _vitals_channel(vitals),
            _loop_channel(loop),
            self_channel,
            growth_channel,
        ]
    return {
        "schema": SCHEMA,
        "audience": audience,
        "generated_at": generated_at or _now_iso(),
        "headline": _headline(channels),
        "channels": channels,
    }


def _read_situation() -> dict | None:
    try:
        from services.siqqis_snapshot_cache import get_siqqis_snapshot_cache

        return get_siqqis_snapshot_cache().get_snapshot(refresh=False)
    except Exception:
        return None


def _read_patrol() -> dict | None:
    try:
        from siqqis_core.api.mother_projection_router import get_patrol_status

        return get_patrol_status()
    except Exception:
        return None


async def _read_vitals() -> dict | None:
    try:
        from siqqis_core.services.siqqis.vitals_body import siqqis_vitals

        return await siqqis_vitals()
    except Exception:
        return None


def _read_loop() -> dict | None:
    try:
        loop_path = get_data_root() / "governance" / "evolution_loop_health.json"
        return json.loads(loop_path.read_text(encoding="utf-8")) if loop_path.exists() else None
    except Exception:
        return None


def _read_self() -> dict | None:
    try:
        from siqqis_core.services.siqqis.self_state import build_self_state

        return build_self_state()
    except Exception:
        return None


def _read_growth() -> dict | None:
    try:
        from siqqis_core.services.siqqis.growth_projection import build_growth_projection

        return build_growth_projection()
    except Exception:
        return None


async def _gather(audience: str) -> dict:
    self_state = _read_self()
    growth = _read_growth()
    if audience == "community":
        return assemble_observation(audience, self_state=self_state, growth=growth)
    situation = _read_situation()
    patrol = _read_patrol()
    vitals = await _read_vitals()
    loop = _read_loop()
    return assemble_observation(
        audience,
        situation=situation,
        patrol=patrol,
        vitals=vitals,
        loop=loop,
        self_state=self_state,
        growth=growth,
    )


async def build_observation(audience: str | None = None) -> dict:
    resolved = audience or resolve_audience()
    if resolved not in AUDIENCES:
        raise ValueError(f"invalid observation audience: {resolved!r}")
    now = time.time()
    with _cache_lock:
        cached = _cache.get(resolved)
        if cached and now - cached[0] < _CACHE_TTL_SEC:
            return cached[1]
    payload = await _gather(resolved)
    with _cache_lock:
        _cache[resolved] = (now, payload)
    return payload


@observation_router.get("/observation")
async def observation() -> dict:
    return await build_observation()