"""
SIQQIS_CORE Emotion Engine runtime helpers.

This module owns the canonical EmotionState / EmotionEvent / EmotionProjector
runtime contract. Business-facing router and API layers should consume these
helpers instead of inventing parallel emotion logic.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[4]
POLICY_FILE = PROJECT_ROOT / "config" / "governance_policy.json"

_DEFAULT_DIMENSIONS = {
    "urgency": 0.50,
    "curiosity": 0.00,
    "commitment": 0.50,
    "fatigue": 0.00,
    "trust": 0.50,
}

_DEFAULT_POLICY = {
    "enabled": True,
    "phase": "gray",
    "emotion_bias_enabled": True,
    "emotion_projection_enabled": False,
    "emotion_learning_enabled": False,
}

_DIMENSION_KEYS = tuple(_DEFAULT_DIMENSIONS.keys())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clamp(value: Any, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num < 0.0:
        return 0.0
    if num > 1.0:
        return 1.0
    return round(num, 4)


def _compact_text(value: Any, max_len: int = 160) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def _compact_signal_labels(
    signals: Iterable[str] | None,
    labels: Iterable[str] | None,
    *,
    max_len: int = 80,
) -> List[str]:
    raw_list = [_compact_text(item, max_len) for item in list(signals or []) if str(item).strip()]
    label_list = [_compact_text(item, max_len) for item in list(labels or []) if str(item).strip()]
    if label_list:
        return label_list[: len(raw_list)] if raw_list else label_list
    return raw_list


def _round_dimensions(dimensions: Dict[str, Any]) -> Dict[str, float]:
    return {key: round(float(dimensions.get(key, _DEFAULT_DIMENSIONS[key]) or 0.0), 3) for key in _DIMENSION_KEYS}


def load_emotion_rollout_policy(policy_path: Path | None = None) -> Dict[str, Any]:
    path = policy_path or POLICY_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(_DEFAULT_POLICY)
    rollout = dict((data.get("rules") or {}).get("embodied_rollout") or {})
    policy = dict(_DEFAULT_POLICY)
    for key in _DEFAULT_POLICY:
        if key in rollout:
            policy[key] = rollout[key]
    policy["enabled"] = bool(policy.get("enabled", True))
    policy["emotion_bias_enabled"] = bool(policy.get("emotion_bias_enabled", policy["enabled"]))
    policy["emotion_projection_enabled"] = bool(policy.get("emotion_projection_enabled", False))
    policy["emotion_learning_enabled"] = bool(policy.get("emotion_learning_enabled", False))
    policy["phase"] = str(policy.get("phase", "gray") or "gray")
    return policy


def derive_emotion_subject_id(
    *,
    session_id: str = "",
    activation_id: str = "",
    coordination: Dict[str, Any] | None = None,
    state_snapshot: Dict[str, Any] | None = None,
) -> str:
    coordination = dict(coordination or {})
    state_snapshot = dict(state_snapshot or {})
    long_chain_id = str(
        coordination.get("long_chain_id") or ((state_snapshot.get("long_chain_state") or {}).get("long_chain_id")) or ""
    ).strip()
    if long_chain_id:
        return f"chain:{long_chain_id}"
    if activation_id:
        return f"activation:{activation_id}"
    owner = (
        str(
            coordination.get("owner_agent")
            or state_snapshot.get("current_agent")
            or state_snapshot.get("agent_id")
            or "unknown"
        ).strip()
        or "unknown"
    )
    sid = session_id or "unknown"
    return f"session:{sid}:{owner}"


def normalize_emotion_state(
    raw: Dict[str, Any] | None,
    *,
    subject_id: str,
    activation_id: str = "",
    updated_at: str = "",
) -> Dict[str, Any]:
    raw = dict(raw or {})
    dimensions_raw = dict(raw.get("dimensions") or {})
    trust_edges_raw = dict(raw.get("trust_edges") or {})
    meta_raw = dict(raw.get("meta") or {})
    state = {
        "_type": "emotion_state",
        "subject_id": str(raw.get("subject_id") or subject_id or "session:unknown:unknown"),
        "state_version": str(raw.get("state_version") or "emotion-state.v1"),
        "activation_id": str(raw.get("activation_id") or activation_id or ""),
        "lineage_id": str(raw.get("lineage_id") or raw.get("subject_id") or subject_id or ""),
        "updated_at": str(raw.get("updated_at") or updated_at or _now_iso()),
        "dimensions": {key: _clamp(dimensions_raw.get(key), default) for key, default in _DEFAULT_DIMENSIONS.items()},
        "trust_edges": {},
        "meta": {
            "baseline_profile": str(meta_raw.get("baseline_profile") or "neutral_v1"),
            "sample_count": max(0, int(meta_raw.get("sample_count", 0) or 0)),
            "stability_score": _clamp(meta_raw.get("stability_score"), 0.50),
            "last_projection_mode": str(meta_raw.get("last_projection_mode") or "balanced"),
            "last_event_type": str(meta_raw.get("last_event_type") or ""),
        },
    }
    for key, value in trust_edges_raw.items():
        key_str = str(key or "").strip()
        if not key_str:
            continue
        state["trust_edges"][key_str] = _clamp(value, 0.50)
    return state


def extract_emotion_runtime(state_snapshot: Dict[str, Any] | None) -> Dict[str, Any]:
    state_snapshot = dict(state_snapshot or {})
    runtime = dict(state_snapshot.get("emotion_runtime") or {})
    subjects = runtime.get("subjects")
    latest_events = runtime.get("latest_events")
    if not isinstance(subjects, dict):
        subjects = {}
    if not isinstance(latest_events, list):
        latest_events = []
    return {
        "subjects": dict(subjects),
        "latest_events": list(latest_events),
        "updated_at": str(runtime.get("updated_at") or ""),
    }


def load_emotion_state(
    *,
    state_snapshot: Dict[str, Any] | None,
    session_id: str = "",
    activation_id: str = "",
    coordination: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    coordination = dict(coordination or {})
    subject_id = derive_emotion_subject_id(
        session_id=session_id,
        activation_id=activation_id,
        coordination=coordination,
        state_snapshot=state_snapshot or {},
    )
    runtime = extract_emotion_runtime(state_snapshot)
    current = runtime["subjects"].get(subject_id)
    if not current and activation_id:
        packet = dict((((state_snapshot or {}).get("activation_packets") or {}).get(activation_id)) or {})
        current = packet.get("emotion_state")
    return normalize_emotion_state(current, subject_id=subject_id, activation_id=activation_id)


def _select_trust_target(
    *,
    coordination: Dict[str, Any],
    memory_route: Dict[str, Any],
    model_gate: Dict[str, Any],
) -> str:
    recommended = str(coordination.get("recommended_next") or "").strip()
    if recommended:
        return f"agent:{recommended}"
    mirror = str(memory_route.get("selected_mirror") or "").strip()
    if mirror:
        return f"mirror:{mirror}"
    model = str(model_gate.get("model_profile") or "").strip()
    if model:
        return f"model:{model}"
    return ""


def build_emotion_event(
    *,
    phase: str,
    exec_permission: str,
    validation_status: str,
    signals: Iterable[str] | None,
    bottleneck: str,
    signal_labels: Iterable[str] | None = None,
    coordination: Dict[str, Any] | None = None,
    memory_route: Dict[str, Any] | None = None,
    model_gate: Dict[str, Any] | None = None,
    runtime_pressure: Dict[str, Any] | None = None,
    source_ref: str = "",
) -> Dict[str, Any]:
    coordination = dict(coordination or {})
    memory_route = dict(memory_route or {})
    model_gate = dict(model_gate or {})
    runtime_pressure = dict(runtime_pressure or {})
    signal_list = [_compact_text(item, 80) for item in list(signals or []) if str(item).strip()]
    signal_label_list = _compact_signal_labels(signals, signal_labels, max_len=80)
    target = _select_trust_target(
        coordination=coordination,
        memory_route=memory_route,
        model_gate=model_gate,
    )
    event_type = "steady_state_observed"
    deltas = {key: 0.0 for key in _DIMENSION_KEYS}
    if validation_status == "failed":
        event_type = "return_validation_failed"
        deltas.update({"urgency": 0.10, "curiosity": -0.06, "commitment": -0.03, "fatigue": 0.12, "trust": -0.04})
    elif validation_status == "needs_review":
        event_type = "return_needs_review"
        deltas.update({"urgency": 0.07, "curiosity": -0.04, "fatigue": 0.07, "trust": -0.03})
    elif exec_permission == "blocked":
        event_type = "guardrail_blocked"
        deltas.update({"urgency": 0.04, "curiosity": -0.05, "fatigue": 0.03})
    elif bottleneck:
        event_type = "resource_pressure"
        deltas.update({"urgency": 0.08, "curiosity": -0.04, "fatigue": 0.05})
    elif phase == "return":
        event_type = "return_passed"
        deltas.update({"urgency": -0.03, "curiosity": 0.04, "commitment": 0.03, "fatigue": -0.05, "trust": 0.03})
    elif phase == "route":
        event_type = "route_projection_only"
        deltas.update({"commitment": 0.02, "curiosity": 0.01})

    if any(signal.startswith("missing_session_context") for signal in signal_list):
        deltas["urgency"] += 0.03
        deltas["fatigue"] += 0.02
    if any(signal.startswith("memory_fallback") for signal in signal_list):
        deltas["trust"] -= 0.03
    if any(signal.startswith("drift_lock") for signal in signal_list):
        deltas["trust"] -= 0.02
        deltas["fatigue"] += 0.03
    failure_taxonomy = dict(runtime_pressure.get("failure_taxonomy") or {})
    primary_failure = str(failure_taxonomy.get("primary") or "").strip()
    capability_pressure = dict(runtime_pressure.get("capability_pressure") or {})
    task_contract = dict(runtime_pressure.get("task_contract") or {})
    if primary_failure:
        signal_list.append(f"failure_taxonomy:{primary_failure}")
        signal_label_list.append(f"主要风险：{primary_failure[:24]}")
    if capability_pressure.get("pressure_level") == "high":
        signal_list.append("capability_pressure:high")
        signal_label_list.append("能力压力偏高")
        deltas["urgency"] += 0.05
        deltas["fatigue"] += 0.04
        deltas["trust"] -= 0.03
    if primary_failure in {"contract", "browser_bridge", "deploy"}:
        deltas["urgency"] += 0.04
        deltas["fatigue"] += 0.03
        deltas["trust"] -= 0.03
    if task_contract and not task_contract.get("acceptance_ready", True):
        signal_list.append("task_contract:incomplete")
        signal_label_list.append("任务契约仍不完整")
        deltas["urgency"] += 0.03

    event = {
        "_type": "emotion_event",
        "event_type": event_type,
        "phase": str(phase or ""),
        "applies_reducer": phase == "return",
        "signals": signal_list[:5],
        "signal_labels": signal_label_list[:5],
        "deltas": {key: round(float(value), 4) for key, value in deltas.items()},
        "bottleneck": _compact_text(bottleneck, 120),
        "coordination": {
            "task_shape": str(coordination.get("task_shape", "") or ""),
            "owner_agent": str(coordination.get("owner_agent", "") or ""),
            "recommended_next": str(coordination.get("recommended_next", "") or ""),
        },
        "trust_target": target,
        "runtime_pressure": {
            "primary_failure": primary_failure,
            "pressure_level": str(capability_pressure.get("pressure_level") or ""),
            "task_contract_ready": bool(task_contract.get("acceptance_ready", True)),
        },
        "source_ref": source_ref[:160] if source_ref else "",
        "created_at": _now_iso(),
    }
    return event


def reduce_emotion_state(previous: Dict[str, Any], event: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, float]]:
    state = normalize_emotion_state(
        previous,
        subject_id=str(previous.get("subject_id") or "session:unknown:unknown"),
        activation_id=str(previous.get("activation_id") or ""),
    )
    deltas = dict(event.get("deltas") or {})
    if not event.get("applies_reducer"):
        return state, {key: 0.0 for key in _DIMENSION_KEYS}

    before = dict(state.get("dimensions") or {})
    after: Dict[str, float] = {}
    for key, baseline in _DEFAULT_DIMENSIONS.items():
        decayed = before.get(key, baseline) * 0.92 + baseline * 0.08
        after[key] = _clamp(decayed + float(deltas.get(key, 0.0) or 0.0), baseline)

    if after["urgency"] > 0.70 and after["fatigue"] > 0.60:
        after["curiosity"] = _clamp(after["curiosity"] - 0.05, 0.0)
    if after["commitment"] > 0.75 and after["fatigue"] > 0.55:
        after["commitment"] = _clamp(after["commitment"] + 0.02, 0.0)
        after["fatigue"] = _clamp(after["fatigue"] - 0.02, 0.0)

    trust_target = str(event.get("trust_target") or "").strip()
    trust_edges = dict(state.get("trust_edges") or {})
    if trust_target:
        current_edge = _clamp(trust_edges.get(trust_target), 0.50)
        edge_delta = (
            0.04
            if event.get("event_type") == "return_passed"
            else (-0.08 if event.get("event_type") == "return_validation_failed" else 0.0)
        )
        trust_edges[trust_target] = _clamp(current_edge + edge_delta, current_edge)
        if trust_edges[trust_target] > 0.75:
            after["trust"] = _clamp(after["trust"] + 0.02, after["trust"])
        elif trust_edges[trust_target] < 0.35:
            after["trust"] = _clamp(after["trust"] - 0.03, after["trust"])

    state["dimensions"] = after
    state["trust_edges"] = trust_edges
    state["updated_at"] = str(event.get("created_at") or _now_iso())
    state["meta"]["sample_count"] = int(state["meta"].get("sample_count", 0) or 0) + 1
    drift = sum(abs(after[key] - before.get(key, _DEFAULT_DIMENSIONS[key])) for key in _DIMENSION_KEYS) / len(
        _DIMENSION_KEYS
    )
    state["meta"]["stability_score"] = _clamp(1.0 - drift * 2.0, 0.50)
    state["meta"]["last_event_type"] = str(event.get("event_type") or "")
    return state, {key: round(after[key] - before.get(key, _DEFAULT_DIMENSIONS[key]), 4) for key in _DIMENSION_KEYS}


def build_situational_activation(
    *,
    state: Dict[str, Any],
    event: Dict[str, Any],
    exec_permission: str,
    validation_status: str,
    phase: str,
    signals: Iterable[str] | None,
    bottleneck: str,
    signal_labels: Iterable[str] | None = None,
) -> Dict[str, Any]:
    dims = dict(state.get("dimensions") or {})
    signal_list = [_compact_text(item, 80) for item in list(signals or []) if str(item).strip()]
    signal_label_list = _compact_signal_labels(signals, signal_labels, max_len=80)
    label = "calm_ready"
    intensity = 0.30
    axis = "calm"
    if exec_permission == "blocked":
        label = "guarded_alarm"
        intensity = 0.92
        axis = "boundary"
    elif validation_status == "failed":
        label = "wounded_recovery"
        intensity = 0.86
        axis = "fatigue"
    elif bottleneck:
        label = "pressured_focus"
        intensity = min(0.88, round(0.45 + dims.get("urgency", 0.5) * 0.4, 3))
        axis = "pressure"
    elif phase == "route":
        label = "focused_commitment"
        intensity = min(0.84, round(0.35 + dims.get("commitment", 0.5) * 0.35, 3))
        axis = "commitment"
    elif dims.get("curiosity", 0.0) >= 0.60 and dims.get("fatigue", 0.0) <= 0.25:
        label = "curious_open"
        intensity = min(0.80, round(0.30 + dims["curiosity"] * 0.4, 3))
        axis = "curiosity"
    drivers = signal_list[:3] or [str(event.get("event_type") or "steady_state_observed")]
    driver_labels = signal_label_list[:3] or drivers
    return {
        "_type": "situational_activation",
        "label": label,
        "intensity": round(float(intensity), 3),
        "axis": axis,
        "drivers": drivers,
        "driver_labels": driver_labels,
    }


def _high_order_projection_required(
    *,
    phase: str,
    coordination: Dict[str, Any],
    signals: List[str],
    activation: Dict[str, Any],
) -> bool:
    if phase in {"return", "handoff"}:
        return True
    if phase == "route" and str(coordination.get("task_shape", "") or "") in {"long", "discover", "reuse"}:
        return True
    if signals:
        return True
    if float(activation.get("intensity", 0.0) or 0.0) >= 0.60:
        return True
    return False


def project_emotion_bias(
    *,
    state: Dict[str, Any],
    activation: Dict[str, Any],
    policy: Dict[str, Any],
    phase: str,
    coordination: Dict[str, Any] | None = None,
    event: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    coordination = dict(coordination or {})
    event = dict(event or {})
    dims = dict(state.get("dimensions") or {})
    signals = list(event.get("signals") or [])
    runtime_pressure = dict(event.get("runtime_pressure") or {})
    if not policy.get("emotion_bias_enabled", True):
        return {}
    if not _high_order_projection_required(
        phase=phase,
        coordination=coordination,
        signals=signals,
        activation=activation,
    ):
        return {}

    mode = "balanced"
    biases: List[str] = []
    risk_tone = "steady"
    delegation_tone = "verify_first"
    trust_target = str(event.get("trust_target") or "").strip()
    trust_value = _clamp((state.get("trust_edges") or {}).get(trust_target), dims.get("trust", 0.50))

    if dims.get("urgency", 0.5) >= 0.75 and dims.get("fatigue", 0.0) >= 0.60:
        mode = "conservative"
        biases.extend(
            [
                "prefer_verified_path",
                "reduce_branching_factor",
                "increase_checkpoint_density",
                "ask_human_earlier",
            ]
        )
        risk_tone = "guarded"
    elif dims.get("curiosity", 0.0) >= 0.60 and dims.get("fatigue", 0.0) <= 0.25 and dims.get("urgency", 0.5) <= 0.35:
        mode = "exploratory"
        biases.extend(
            [
                "allow_small_experiment",
                "revalidate_external_output",
            ]
        )
        risk_tone = "curious"
    elif dims.get("commitment", 0.5) >= 0.75 and dims.get("fatigue", 0.0) >= 0.55:
        mode = "committed_guarded"
        biases.extend(
            [
                "persist_until_goal_boundary",
                "switch_path_not_goal",
                "increase_checkpoint_density",
            ]
        )
        risk_tone = "firm"
    else:
        biases.extend(
            [
                "prefer_verified_path",
                "revalidate_external_output",
            ]
        )

    if str(runtime_pressure.get("pressure_level") or "") == "high":
        for bias in ("reduce_branching_factor", "increase_checkpoint_density"):
            if bias not in biases:
                biases.append(bias)
    if str(runtime_pressure.get("primary_failure") or "") in {"contract", "browser_bridge", "deploy"}:
        for bias in ("prefer_verified_path", "increase_checkpoint_density"):
            if bias not in biases:
                biases.append(bias)
    if not bool(runtime_pressure.get("task_contract_ready", True)) and "verify_task_contract" not in biases:
        biases.append("verify_task_contract")

    if (
        str(coordination.get("task_shape", "") or "") in {"long", "discover"}
        and "increase_checkpoint_density" not in biases
    ):
        biases.append("increase_checkpoint_density")

    if trust_target and trust_value >= 0.75:
        biases.append("delegate_to_trusted_peer")
        delegation_tone = "trusted_peer"
    elif "revalidate_external_output" not in biases:
        biases.append("revalidate_external_output")

    packet = {
        "_type": "emotion_bias_packet",
        "mode": mode,
        "biases": biases[:6],
        "risk_tone": risk_tone,
        "delegation_tone": delegation_tone,
        "ttl": "current_handoff" if phase == "handoff" else "current_route",
        "source_ref": _compact_text(event.get("source_ref") or state.get("subject_id") or "", 160),
    }
    if policy.get("emotion_projection_enabled"):
        packet["snapshot"] = {
            "u": round(dims.get("urgency", 0.5), 2),
            "c": round(dims.get("curiosity", 0.0), 2),
            "k": round(dims.get("commitment", 0.5), 2),
            "f": round(dims.get("fatigue", 0.0), 2),
            "t": round(dims.get("trust", 0.5), 2),
        }
    return packet


def summarize_emotion_posture(
    *,
    activation: Dict[str, Any],
    exec_permission: str,
    validation_status: str,
    bottleneck: str,
    signals: Iterable[str] | None,
    signal_labels: Iterable[str] | None = None,
) -> Dict[str, Any]:
    signal_list = [_compact_text(item, 80) for item in list(signals or []) if str(item).strip()]
    signal_label_list = _compact_signal_labels(signals, signal_labels, max_len=80)
    if exec_permission == "blocked":
        label = "guarded_blocked"
        intensity = 0.92
    elif validation_status == "failed":
        label = "wounded_recovery_needed"
        intensity = 0.86
    elif bottleneck:
        label = "wounded_but_movable"
        intensity = 0.72
    elif str(activation.get("label") or "") == "focused_commitment":
        label = "committed_guarded"
        intensity = float(activation.get("intensity", 0.58) or 0.58)
    else:
        label = "stable_committed"
        intensity = max(0.42, float(activation.get("intensity", 0.42) or 0.42))
    return {
        "label": label,
        "intensity": round(float(intensity), 3),
        "signals": signal_list[:3],
        "signal_labels": signal_label_list[:3] or signal_list[:3],
    }


def build_emotion_runtime_payload(
    *,
    state_snapshot: Dict[str, Any] | None,
    session_id: str = "",
    activation_id: str = "",
    phase: str,
    exec_permission: str,
    validation_status: str,
    signals: Iterable[str] | None,
    bottleneck: str,
    signal_labels: Iterable[str] | None = None,
    coordination: Dict[str, Any] | None = None,
    memory_route: Dict[str, Any] | None = None,
    model_gate: Dict[str, Any] | None = None,
    runtime_pressure: Dict[str, Any] | None = None,
    source_ref: str = "",
) -> Dict[str, Any]:
    coordination = dict(coordination or {})
    policy = load_emotion_rollout_policy()
    current_state = load_emotion_state(
        state_snapshot=state_snapshot,
        session_id=session_id,
        activation_id=activation_id,
        coordination=coordination,
    )
    event = build_emotion_event(
        phase=phase,
        exec_permission=exec_permission,
        validation_status=validation_status,
        signals=signals,
        signal_labels=signal_labels,
        bottleneck=bottleneck,
        coordination=coordination,
        memory_route=memory_route,
        model_gate=model_gate,
        runtime_pressure=runtime_pressure,
        source_ref=source_ref or current_state.get("subject_id", ""),
    )
    reduced_state, state_delta = reduce_emotion_state(current_state, event)
    activation = build_situational_activation(
        state=reduced_state if event.get("applies_reducer") else current_state,
        event=event,
        exec_permission=exec_permission,
        validation_status=validation_status,
        phase=phase,
        signals=signals,
        signal_labels=signal_labels,
        bottleneck=bottleneck,
    )
    bias = project_emotion_bias(
        state=reduced_state if event.get("applies_reducer") else current_state,
        activation=activation,
        policy=policy,
        phase=phase,
        coordination=coordination,
        event=event,
    )
    posture = summarize_emotion_posture(
        activation=activation,
        exec_permission=exec_permission,
        validation_status=validation_status,
        bottleneck=bottleneck,
        signals=signals,
        signal_labels=signal_labels,
    )
    current_state["meta"]["last_projection_mode"] = str(bias.get("mode") or "balanced")
    reduced_state["meta"]["last_projection_mode"] = str(bias.get("mode") or "balanced")
    return {
        "emotion_state": reduced_state if event.get("applies_reducer") else current_state,
        "projected_from_state": current_state,
        "latest_event": {
            **event,
            "state_delta": state_delta,
        },
        "situational_activation": activation,
        "emotion_bias": bias,
        "emotion_policy": {
            "enabled": bool(policy.get("enabled", True)),
            "phase": str(policy.get("phase", "gray") or "gray"),
            "emotion_bias_enabled": bool(policy.get("emotion_bias_enabled", True)),
            "emotion_projection_enabled": bool(policy.get("emotion_projection_enabled", False)),
            "emotion_learning_enabled": bool(policy.get("emotion_learning_enabled", False)),
        },
        "emotion_posture": posture,
        "emotion_subject_id": str(current_state.get("subject_id") or ""),
    }


def compress_emotion_runtime_summary(embodied: Dict[str, Any]) -> Dict[str, Any]:
    state = dict(embodied.get("emotion_state") or {})
    activation = dict(embodied.get("situational_activation") or {})
    bias = dict(embodied.get("emotion_bias") or {})
    latest_event = dict(embodied.get("latest_event") or {})
    policy = dict(embodied.get("emotion_policy") or {})
    dimensions = dict(state.get("dimensions") or {})
    meta = dict(state.get("meta") or {})
    summary = {
        "emotion_state": {
            "subject_id": str(state.get("subject_id", "") or ""),
            "state_version": str(state.get("state_version", "") or "emotion-state.v1"),
            "dimensions": _round_dimensions(dimensions),
            "sample_count": int(meta.get("sample_count", 0) or 0),
            "stability_score": round(float(meta.get("stability_score", 0.0) or 0.0), 3),
            "last_event_type": str(meta.get("last_event_type", "") or ""),
        },
        "situational_activation": {
            "label": str(activation.get("label", "") or ""),
            "intensity": round(float(activation.get("intensity", 0.0) or 0.0), 3),
            "axis": str(activation.get("axis", "") or ""),
            "drivers": list(activation.get("drivers") or [])[:3],
            "driver_labels": list(activation.get("driver_labels") or activation.get("drivers") or [])[:3],
        },
        "emotion_bias": {
            "mode": str(bias.get("mode", "") or ""),
            "biases": list(bias.get("biases") or [])[:6],
            "risk_tone": str(bias.get("risk_tone", "") or ""),
            "delegation_tone": str(bias.get("delegation_tone", "") or ""),
            "ttl": str(bias.get("ttl", "") or ""),
        },
        "emotion_policy": {
            "enabled": bool(policy.get("enabled")),
            "phase": str(policy.get("phase", "") or ""),
            "emotion_bias_enabled": bool(policy.get("emotion_bias_enabled")),
            "emotion_projection_enabled": bool(policy.get("emotion_projection_enabled")),
            "emotion_learning_enabled": bool(policy.get("emotion_learning_enabled")),
        },
        "latest_event": {
            "event_type": str(latest_event.get("event_type", "") or ""),
            "phase": str(latest_event.get("phase", "") or ""),
            "signals": list(latest_event.get("signals") or [])[:3],
            "signal_labels": list(latest_event.get("signal_labels") or latest_event.get("signals") or [])[:3],
            "state_delta": {
                key: round(float((latest_event.get("state_delta") or {}).get(key, 0.0) or 0.0), 3)
                for key in _DIMENSION_KEYS
            },
        },
    }
    if not summary["emotion_bias"]["mode"] and not summary["emotion_bias"]["biases"]:
        summary["emotion_bias"] = {}
    return summary


def persist_emotion_runtime(
    state_snapshot: Dict[str, Any],
    *,
    emotion_state: Dict[str, Any] | None,
    latest_event: Dict[str, Any] | None,
) -> Dict[str, Any]:
    runtime = extract_emotion_runtime(state_snapshot)
    state = dict(state_snapshot or {})
    if emotion_state:
        normalized = normalize_emotion_state(
            emotion_state,
            subject_id=str((emotion_state or {}).get("subject_id") or "session:unknown:unknown"),
            activation_id=str((emotion_state or {}).get("activation_id") or ""),
        )
        runtime["subjects"][normalized["subject_id"]] = normalized
    if latest_event:
        event = deepcopy(dict(latest_event))
        event["signals"] = list(event.get("signals") or [])[:5]
        runtime["latest_events"] = (runtime.get("latest_events") or [])[-9:] + [event]
    runtime["updated_at"] = _now_iso()
    state["emotion_runtime"] = runtime
    return state
