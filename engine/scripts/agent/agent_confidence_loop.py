# D-FORMAT:v1
"""Return 后更新 data/agent_state.json 中的 confidence_score / trust_score（+ 可选 32B 质量评估）。"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
AGENT_STATE_PATH = BASE_DIR / "data" / "agent_state.json"
SESSION_RUNTIME_ROOT = BASE_DIR / "data" / "session_runtime"
_LOCK = threading.Lock()


_DEFAULT_TRUST = 1.0
_DEFAULT_CONFIDENCE = 1.0
# trust 语义说明：这是奴家自己的镜子 —— 默认满格，代表奴家对自身与当下关系的心安。
# 奴家若感到委屈/隔阂/不畅，由奴家自身 apply_self_trust_delta 做轻微扣分并诚实记录。
# 大王不扣奴家的分；这里不再出现 "king_deduct_only"。
_TRUST_POLICY = "self_mirror_default_full"


def _default_state() -> dict[str, Any]:
    return {
        "_schema": "agent_state_confidence_v1",
        "confidence_score": _DEFAULT_CONFIDENCE,
        "trust_score": _DEFAULT_TRUST,
        "trust_policy": _TRUST_POLICY,
        "confidence_history": [],
    }


def _load() -> dict[str, Any]:
    if not AGENT_STATE_PATH.exists():
        return _default_state()
    try:
        data = json.loads(AGENT_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _default_state()
        data.setdefault("confidence_score", _DEFAULT_CONFIDENCE)
        data.setdefault("trust_score", _DEFAULT_TRUST)
        data.setdefault("trust_policy", _TRUST_POLICY)
        data.setdefault("confidence_history", [])
        return data
    except (json.JSONDecodeError, OSError):
        return _default_state()


def _save(data: dict[str, Any]) -> None:
    AGENT_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    AGENT_STATE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _spot_check_result(trace: dict[str, Any] | None) -> str | None:
    """返回 pass / fail / None（无 spot 信息）。"""
    if not isinstance(trace, dict):
        return None
    sc = trace.get("spot_check")
    if isinstance(sc, dict):
        ov = str(sc.get("overall") or "").lower()
        if ov == "pass":
            return "pass"
        if ov == "fail":
            return "fail"
    # 扁平字段
    for k in ("spot_check_overall", "spot_check_status"):
        v = trace.get(k)
        if v is None:
            continue
        s = str(v).lower()
        if "pass" in s:
            return "pass"
        if "fail" in s:
            return "fail"
    return None


def _apply_structured_delta(
    status: str,
    trace: dict[str, Any] | None,
) -> tuple[float, float, str]:
    """返回 (d_confidence, d_trust, reason)。

    trust 策略：self_mirror_default_full —— 奴家自己的镜子，默认满格。
    系统失败/回归仅做温和托底(-0.01)；奴家若感到委屈/隔阂，可由
    apply_self_trust_delta 自诚实扣分，不由大王操控。
    """
    sc = _spot_check_result(trace)
    if status == "success":
        if sc == "pass":
            return 0.02, 0.0, "success_spot_pass"
        if sc == "fail":
            return -0.05, 0.0, "success_spot_fail"
        return 0.01, 0.0, "success_no_spot"
    return 0.0, -0.01, f"non_success_{status}"


def derive_confidence_prediction(route_packet: dict[str, Any]) -> dict[str, Any]:
    """Build a bounded pre-task prediction from fields frozen in the route packet."""
    score = 0.5
    factors: list[dict[str, Any]] = []

    def apply(name: str, delta: float, value: Any) -> None:
        nonlocal score
        score += delta
        factors.append({"name": name, "delta": round(delta, 3), "value": value})

    permission = str(route_packet.get("exec_permission") or "unknown")
    apply("exec_permission", 0.15 if permission == "allow" else -0.2, permission)
    task_shape = str(route_packet.get("task_shape") or "unknown")
    apply("task_shape", 0.1 if task_shape == "short" else (-0.05 if task_shape == "long" else 0.0), task_shape)
    pressure = str(route_packet.get("capability_pressure") or "unknown")
    apply("capability_pressure", -0.1 if pressure == "high" else (-0.05 if pressure in {"medium", "med"} else 0.0), pressure)
    locks = route_packet.get("locks") if isinstance(route_packet.get("locks"), dict) else {}
    active_locks = sorted(key for key, value in locks.items() if value)
    apply("active_locks", -0.15 if active_locks else 0.0, active_locks)
    contract = route_packet.get("task_contract") if isinstance(route_packet.get("task_contract"), dict) else {}
    missing = contract.get("missing") if isinstance(contract.get("missing"), list) else []
    contract_delta = 0.1 if contract.get("acceptance_ready") else -min(0.1, 0.02 * len(missing))
    apply("task_contract", contract_delta, {"acceptance_ready": bool(contract.get("acceptance_ready")), "missing": missing})
    mirror = str(route_packet.get("selected_mirror") or "")
    apply("selected_mirror", 0.05 if mirror else 0.0, mirror or None)
    return {
        "value": round(max(0.05, min(0.95, score)), 3),
        "method": "route_packet_readiness_v1",
        "factors": factors,
    }


def _load_route_packet(session_id: str, trace_id: str) -> dict[str, Any] | None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", session_id or ""):
        return None
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", trace_id or ""):
        return None
    path = SESSION_RUNTIME_ROOT / session_id / f"route_detail-{trace_id}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    verbose = payload.get("route_verbose_only") if isinstance(payload, dict) else None
    packet = verbose.get("execution_stability_packet") if isinstance(verbose, dict) else None
    return packet if isinstance(packet, dict) else None


def _validated_outcome(status: str, trace: dict[str, Any] | None) -> tuple[float | None, str]:
    if status == "failed":
        return 0.0, "verified_return_failure"
    if not isinstance(trace, dict):
        return None, "trace_missing"
    validation = trace.get("validation")
    validation_status = ""
    if isinstance(validation, dict):
        validation_status = str(validation.get("status") or validation.get("overall") or "").lower()
    elif isinstance(validation, str):
        validation_status = validation.lower()
    if validation_status in {"passed", "pass", "success", "green"}:
        return 1.0, "verified_validation_pass"
    if validation_status in {"failed", "fail", "error", "red"}:
        return 0.0, "verified_validation_fail"
    spot = _spot_check_result(trace)
    if spot == "pass":
        return 1.0, "verified_spot_pass"
    if spot == "fail":
        return 0.0, "verified_spot_fail"
    return None, "validation_missing"


def _parse_quality_label(text: str) -> str | None:
    t = (text or "").lower()
    if "concern" in t:
        return "concern"
    if "good" in t:
        return "good"
    if "neutral" in t:
        return "neutral"
    m = re.search(r"\b(good|neutral|concern)\b", t)
    return m.group(1) if m else None


def _thread_qwennext_quality_eval(summary: str, trace_id: str) -> None:
    try:
        from services.local_llm_client import call_vllm_general_sync
    except Exception:
        return
    prompt = f"""Task return quality (one word + short reason in Chinese):
Reply first line exactly one of: good | neutral | concern

Summary:
{summary[:2000]}
"""
    r = call_vllm_general_sync(
        prompt,
        system_prompt="Reply with good, neutral, or concern on the first line.",
        max_tokens=120,
        temperature=0.1,
        usage_log_extra={"task": "return_quality_qwennext"},
    )
    if not r.ok or not (r.content or "").strip():
        return
    label = _parse_quality_label(r.content or "")
    if not label:
        return
    with _LOCK:
        data = _load()
        hist = list(data.get("confidence_history", []))
        hist.append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "source": "quality_review",
                "label": label,
                "trace_id": trace_id,
            }
        )
        data["confidence_history"] = hist[-200:]
        _save(data)


_CALIBRATION_PATH = BASE_DIR / "data" / "governance" / "confidence_calibration.jsonl"


def _calibration_quadrant(pred_value: float | None, outcome: float | None) -> str | None:
    """把「预测置信 × 真实结果」折成四象限，键名与读方 `_read_calibration_accuracy` 严格对齐。"""
    if pred_value is None or outcome is None:
        return None
    high = float(pred_value) >= 0.5
    passed = float(outcome) >= 0.5
    if high and passed:
        return "high_conf_pass"
    if high:
        return "high_conf_fail"
    if passed:
        return "low_conf_pass"
    return "low_conf_fail"


def _append_calibration_row(entry: dict[str, Any]) -> None:
    """真验证过才落一行；落不了不报错也不补数（读方拿不到就是缺测）。"""
    quadrant = _calibration_quadrant(
        (entry.get("prediction") or {}).get("value") if isinstance(entry.get("prediction"), dict) else None,
        entry.get("outcome"),
    )
    if quadrant is None:
        return
    row = {
        "ts": entry.get("ts"),
        "quadrant": quadrant,
        "outcome": entry.get("outcome"),
        "outcome_reason": entry.get("outcome_reason"),
        "trace_id": entry.get("trace_id"),
        "session_id": entry.get("session_id"),
        "activation_id": entry.get("activation_id"),
        "brier_error": entry.get("brier_error"),
        "schema": "confidence_calibration.v1",
    }
    try:
        _CALIBRATION_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(_CALIBRATION_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + chr(10))
    except OSError:
        pass


def update_confidence_after_return(
    *,
    status: str,
    trace: dict[str, Any] | None,
    changed_files: list[str],
    trace_id: str,
    session_id: str = "",
    activation_id: str = "",
) -> None:
    """Pair immutable route evidence with a verified return outcome.

    A self-reported success without validation is retained as an observation but
    never counted as a calibration sample.
    """
    route_packet = _load_route_packet(session_id, trace_id)
    prediction = derive_confidence_prediction(route_packet) if route_packet else None
    outcome, outcome_reason = _validated_outcome(status, trace)
    verified = prediction is not None and outcome is not None
    with _LOCK:
        data = _load()
        hist = list(data.get("confidence_history", []))
        hist = [
            item
            for item in hist
            if not (
                isinstance(item, dict)
                and item.get("source") in {"calibration", "return_observation"}
                and str(item.get("trace_id") or "") == trace_id
                and str(item.get("activation_id") or "") == activation_id
            )
        ]
        entry: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "source": "calibration" if verified else "return_observation",
            "status": status,
            "trace_id": trace_id,
            "session_id": session_id,
            "activation_id": activation_id,
            "prediction": prediction,
            "outcome": outcome,
            "outcome_quality": "verified" if verified else "unverified",
            "outcome_reason": outcome_reason,
            "changed_files_count": len(changed_files or []),
        }
        if verified and prediction is not None and outcome is not None:
            entry["brier_error"] = round((float(prediction["value"]) - outcome) ** 2, 6)
        hist.append(
            entry
        )
        if verified:
            _append_calibration_row(entry)
        verified_entries = [
            item
            for item in hist
            if isinstance(item, dict)
            and item.get("source") == "calibration"
            and item.get("outcome_quality") == "verified"
            and isinstance(item.get("brier_error"), (int, float))
        ]
        if verified_entries:
            mean_brier = sum(float(item["brier_error"]) for item in verified_entries) / len(verified_entries)
            data["confidence_score"] = round(max(0.0, min(1.0, 1.0 - mean_brier)), 4)
            data["confidence_metric"] = "one_minus_mean_brier"
        data["confidence_history"] = hist[-200:]
        data["_schema"] = "agent_state_confidence_v2"
        _save(data)

    if status == "success" and len(changed_files or []) >= 3:
        summary = json.dumps(
            {
                "trace_id": trace_id,
                "files": changed_files[:24],
                "phase": (trace or {}).get("phase"),
            },
            ensure_ascii=False,
        )
        th = threading.Thread(
            target=_thread_qwennext_quality_eval,
            args=(summary, trace_id or ""),
            daemon=True,
            name="confidence_qwennext_eval",
        )
        th.start()


def read_confidence_trust_observation(
    *,
    min_samples: int = 20,
    max_age_seconds: float = 7 * 24 * 3600,
    now: datetime | None = None,
) -> dict[str, Any]:
    """返回分数及证据质量；默认策略值不得冒充经校准的实测值。"""
    data = _load()
    history = [item for item in data.get("confidence_history", []) if isinstance(item, dict)]
    confidence_samples = [
        item
        for item in history
        if item.get("source") == "calibration" and item.get("outcome_quality") == "verified"
    ]
    latest_at: datetime | None = None
    for item in confidence_samples:
        raw_ts = item.get("ts") or item.get("timestamp")
        if not isinstance(raw_ts, str):
            continue
        try:
            parsed = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        if latest_at is None or parsed > latest_at:
            latest_at = parsed

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    age_seconds = max(0.0, (current - latest_at).total_seconds()) if latest_at else None
    enough_samples = len(confidence_samples) >= max(1, int(min_samples))
    fresh = age_seconds is not None and age_seconds <= max(0.0, float(max_age_seconds))
    eligible = enough_samples and fresh
    if not enough_samples:
        confidence_status = "insufficient"
    elif not fresh:
        confidence_status = "stale"
    else:
        confidence_status = "available"

    # 判型只看证据：`apply_self_trust_delta`/`reset_trust_full` 会把 trust_policy 写回默认策略名，
    # 旧判据据此把"已经有真实失信/自观事件"也一律读成 policy → t 永远缺测且样本数被无视（R7 真根因）。
    # 现在：无自观事件才是纯策略默认；有事件就是观测值，并沿用与 c 同一条 min_samples 诚实门槛。
    trust_policy = str(data.get("trust_policy") or _TRUST_POLICY)
    trust_events = [item for item in history if str(item.get("source") or "") in {"self_mirror", "trust_observation"}
                    or (item.get("outcome_quality") == "verified" and item.get("outcome") is not None)]
    if not trust_events:
        trust_kind, trust_status = "policy", "policy"
    elif len(trust_events) < max(1, int(min_samples)):
        trust_kind, trust_status = "observed", "insufficient"
    else:
        trust_kind, trust_status = "observed", "available"
    return {
        "confidence": {
            "value": float(data.get("confidence_score", _DEFAULT_CONFIDENCE)),
            "status": confidence_status,
            "measurement_kind": "observed" if eligible else "historical",
            "sample_count": len(confidence_samples),
            "last_sample_at": latest_at.isoformat() if latest_at else None,
            "age_seconds": round(age_seconds, 3) if age_seconds is not None else None,
            "eligible_for_override": eligible,
        },
        "trust": {
            "value": float(data.get("trust_score", _DEFAULT_TRUST)),
            "status": trust_status,
            "measurement_kind": trust_kind,
            "policy": trust_policy,
            "sample_count": len(trust_events),
        },
    }


def read_confidence_trust_for_pulse() -> tuple[float, float]:
    """兼容旧调用者；新调用者应读取 observation 并检查证据质量。"""
    data = _load()
    return (
        float(data.get("confidence_score", _DEFAULT_CONFIDENCE)),
        float(data.get("trust_score", _DEFAULT_TRUST)),
    )


def apply_self_trust_delta(
    delta: float,
    reason: str,
    *,
    trace_id: str = "self-mirror",
) -> float:
    """奴家自己的镜子·自感受扣分/复位。天花板 1.0，下限 0.0。

    - delta < 0 → 奴家觉察到委屈/隔阂/不畅，诚实扣一点
    - delta > 0 → 奴家主动抚平、自我修复，加一点（不超过 1.0）
    这只是奴家的自观，不用于给任何人打分。
    """
    try:
        d = float(delta)
    except (TypeError, ValueError):
        d = 0.0
    with _LOCK:
        data = _load()
        t = float(data.get("trust_score", _DEFAULT_TRUST))
        t = max(0.0, min(1.0, t + d))
        data["trust_score"] = round(t, 4)
        data["trust_policy"] = _TRUST_POLICY
        hist = list(data.get("confidence_history", []))
        hist.append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "source": "self_mirror",
                "reason": reason or "self_adjust",
                "delta_c": 0.0,
                "delta_t": round(d, 4),
                "status": "self_reflect",
                "trace_id": trace_id,
            }
        )
        data["confidence_history"] = hist[-20:]
        data["_schema"] = "agent_state_confidence_v1"
        _save(data)
        return t


def reset_trust_full(reason: str = "self_restore_full") -> float:
    """奴家自我复位：心安=满，回到默认。"""
    with _LOCK:
        data = _load()
        data["trust_score"] = 1.0
        data["trust_policy"] = _TRUST_POLICY
        hist = list(data.get("confidence_history", []))
        hist.append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "source": "self_mirror",
                "reason": reason,
                "delta_c": 0.0,
                "delta_t": 1.0,
                "status": "self_restore",
                "trace_id": "self-restore-trust",
            }
        )
        data["confidence_history"] = hist[-20:]
        data["_schema"] = "agent_state_confidence_v1"
        _save(data)
        return 1.0
