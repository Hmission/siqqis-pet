"""Persist only validated, explicitly evidenced growth events from task returns."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from scripts.agent._ledger_io import append_jsonl_atomic
from utils.file_mutex import FileMutexTimeout, file_mutex

ALLOWED_CATEGORIES = {"deposition", "reuse", "correction", "integration"}


def default_verified_growth_path() -> Path:
    from utils.siqqis_data_sources import hot_data_pick_root

    return hot_data_pick_root() / "governance" / "verified_growth_events.jsonl"


def _validation_passed(trace: dict[str, Any] | None) -> bool:
    if not isinstance(trace, dict):
        return False
    validation = trace.get("validation")
    if isinstance(validation, dict):
        status = str(validation.get("status") or validation.get("overall") or "").lower()
    else:
        status = str(validation or "").lower()
    return status in {"passed", "pass", "success", "green"}


def _valid_method_identity(value: object) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"source_repo_id", "method_id", "content_sha256"}
        and isinstance(value.get("source_repo_id"), str)
        and bool(value["source_repo_id"])
        and isinstance(value.get("method_id"), str)
        and re.fullmatch(r"[a-z0-9._-]{1,80}", value["method_id"]) is not None
        and isinstance(value.get("content_sha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", value["content_sha256"]) is not None
    )


def _credited_methods(rows: list[dict[str, Any]]) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    keys: set[tuple[str, str]] = set()
    hashes: set[tuple[str, str]] = set()
    for row in rows:
        if not _validation_passed({"validation": row.get("validation")}):
            continue
        identity = row.get("method_identity")
        if not _valid_method_identity(identity):
            continue
        repo_id = str(identity["source_repo_id"])
        keys.add((repo_id, str(identity["method_id"])))
        hashes.add((repo_id, str(identity["content_sha256"])))
    return keys, hashes


def _record_method_growth(
    *, evidence: dict[str, Any], trace: dict[str, Any], changed_files: list[str],
    trace_id: str, session_id: str, activation_id: str, target: Path,
    method_path: Path, rows: list[dict[str, Any]],
) -> dict[str, Any]:
    from scripts.agent.method_absorption import (
        read_method_absorption_observation,
        transition_method_after_return,
    )

    observation = read_method_absorption_observation(method_path)
    if observation.get("status") not in {"available", "missing"}:
        return {"recorded": 0, "reason": "method_ledger_unavailable"}
    current_methods = observation.get("methods") or {}
    credited_keys, credited_hashes = _credited_methods(rows)
    return_refs = {str(ref).strip() for ref in evidence.get("evidence_refs", []) if str(ref).strip()}
    events: list[dict[str, Any]] = []
    duplicates = 0
    rejected: list[dict[str, str]] = []
    allowed = {"source_repo_id", "method_id", "content_sha256", "reuse_evidence_ref"}
    for claim in evidence.get("methods", []):
        if not isinstance(claim, dict) or set(claim) != allowed:
            rejected.append({"reason": "invalid_method_claim"})
            continue
        repo_id = str(claim.get("source_repo_id") or "")
        method_id = str(claim.get("method_id") or "")
        digest = str(claim.get("content_sha256") or "")
        reuse_ref = str(claim.get("reuse_evidence_ref") or "").strip()
        if (
            not repo_id or re.fullmatch(r"[a-z0-9._-]{1,80}", method_id) is None
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or not reuse_ref or len(reuse_ref) > 120 or reuse_ref not in return_refs
        ):
            rejected.append({"reason": "invalid_method_claim"})
            continue
        row = current_methods.get(f"{repo_id}:{method_id}")
        if not isinstance(row, dict) or row.get("source_repo_id") != repo_id or row.get("content_sha256") != digest:
            rejected.append({"reason": "method_identity_mismatch"})
            continue
        state = str(row.get("state") or "")
        key = (repo_id, method_id)
        already_credited = key in credited_keys or (repo_id, digest) in credited_hashes
        reuse_event = None
        if state in {"reuse_verified", "retired"}:
            reuse_event = (observation.get("reuse_evidence") or {}).get(f"{repo_id}:{method_id}")
            if not isinstance(reuse_event, dict):
                rejected.append({"reason": "method_not_creditable"})
                continue
        elif state == "integrated":
            transition = transition_method_after_return(
                repo_id,
                method_id,
                evidence_ref=reuse_ref,
                return_trace_id=trace_id,
                return_activation_id=activation_id,
                content_sha256=digest,
                path=method_path,
            )
            if not transition.get("changed"):
                if transition.get("state") == "reuse_verified":
                    refreshed = read_method_absorption_observation(method_path)
                    reuse_event = (refreshed.get("reuse_evidence") or {}).get(f"{repo_id}:{method_id}")
                    row = (refreshed.get("methods") or {}).get(f"{repo_id}:{method_id}") or row
                    if not isinstance(reuse_event, dict):
                        rejected.append({"reason": "method_not_creditable"})
                        continue
                else:
                    rejected.append({"reason": str(transition.get("error") or "method_transition_rejected")})
                    continue
            else:
                reuse_event = transition.get("event")
                row = reuse_event
        else:
            rejected.append({"reason": "method_not_creditable"})
            continue
        if already_credited:
            duplicates += 1
            continue
        if (
            not isinstance(reuse_event, dict)
            or reuse_event.get("content_sha256") != digest
            or reuse_event.get("evidence_refs") != [reuse_ref]
            or not reuse_event.get("return_trace_id")
            or not reuse_event.get("return_activation_id")
        ):
            rejected.append({"reason": "method_not_creditable"})
            continue
        credited_keys.add(key)
        credited_hashes.add((repo_id, digest))
        events.append({
            "ts": str(reuse_event.get("ts") or row.get("ts") or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")),
            "trace_id": str(reuse_event["return_trace_id"]),
            "session_id": session_id,
            "activation_id": str(reuse_event["return_activation_id"]),
            "categories": ["integration", "reuse"],
            "evidence_refs": [reuse_ref],
            "summary": str(row.get("summary") or evidence.get("summary") or trace.get("summary") or "")[:300],
            "changed_files": [str(item)[:240] for item in changed_files[:40]],
            "validation": "passed",
            "method_identity": {
                "source_repo_id": repo_id, "method_id": method_id, "content_sha256": digest,
            },
        })
    try:
        append_jsonl_atomic(target, events)
    except OSError:
        return {
            "recorded": 0, "reason": "growth_ledger_write_failed",
            "recovery_required": True, "events": [], "rejected": rejected,
        }
    result: dict[str, Any] = {"recorded": len(events), "events": events, "rejected": rejected}
    if not events:
        result["reason"] = "duplicate_method_credit" if duplicates and not rejected else "method_not_creditable"
    return result


def record_verified_growth_after_return(
    *,
    status: str,
    trace: dict[str, Any] | None,
    changed_files: list[str],
    trace_id: str,
    session_id: str,
    activation_id: str,
    path: Path | None = None,
    method_absorption_path: Path | None = None,
) -> dict[str, Any]:
    """在成长账本锁内串行读取、去重与追加。"""
    target = path or default_verified_growth_path()
    try:
        with file_mutex(Path(f"{target}.lock")):
            return _record_verified_growth_locked(
                status=status, trace=trace, changed_files=changed_files,
                trace_id=trace_id, session_id=session_id, activation_id=activation_id,
                target=target, method_absorption_path=method_absorption_path,
            )
    except FileMutexTimeout:
        return {"recorded": False, "reason": "growth_ledger_lock_timeout"}


def _record_verified_growth_locked(
    *,
    status: str,
    trace: dict[str, Any] | None,
    changed_files: list[str],
    trace_id: str,
    session_id: str,
    activation_id: str,
    target: Path,
    method_absorption_path: Path | None,
) -> dict[str, Any]:
    if status != "success" or not _validation_passed(trace):
        return {"recorded": False, "reason": "return_not_verified"}
    evidence = trace.get("growth_evidence") if isinstance(trace, dict) else None
    if not isinstance(evidence, dict):
        return {"recorded": False, "reason": "growth_evidence_missing"}
    categories = sorted(
        {str(item).strip().lower() for item in evidence.get("categories", []) if str(item).strip().lower() in ALLOWED_CATEGORIES}
    )
    evidence_refs = [str(item).strip()[:240] for item in evidence.get("evidence_refs", []) if str(item).strip()]
    if not categories or not evidence_refs:
        return {"recorded": False, "reason": "growth_evidence_incomplete"}

    rows: list[dict[str, Any]] = []
    if target.is_file():
        for line in target.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    if "methods" in evidence:
        from scripts.agent.method_absorption import default_method_absorption_path

        claims = evidence.get("methods")
        if not isinstance(claims, list):
            return {"recorded": 0, "reason": "method_not_creditable"}
        return _record_method_growth(
            evidence=evidence, trace=trace, changed_files=changed_files,
            trace_id=trace_id, session_id=session_id, activation_id=activation_id,
            target=target, method_path=method_absorption_path or default_method_absorption_path(),
            rows=rows,
        )

    if any(
        str(row.get("trace_id") or "") == trace_id
        and str(row.get("activation_id") or "") == activation_id
        for row in rows
    ):
        return {"recorded": False, "reason": "duplicate"}

    event = {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "trace_id": trace_id,
        "session_id": session_id,
        "activation_id": activation_id,
        "categories": categories,
        "evidence_refs": evidence_refs[:12],
        "summary": str(evidence.get("summary") or trace.get("summary") or "")[:300],
        "changed_files": [str(item)[:240] for item in changed_files[:40]],
        "validation": "passed",
    }
    from scripts.agent.capability_navigation import normalize_capabilities

    capabilities = normalize_capabilities(evidence.get("capabilities"))
    if capabilities:
        event["capabilities"] = capabilities
    try:
        append_jsonl_atomic(target, [event])
    except OSError:
        return {"recorded": False, "reason": "growth_ledger_write_failed"}
    return {"recorded": True, "event": event}


def count_verified_growth_today(path: Path, today: str) -> dict[str, int]:
    """Count validated events by Shanghai calendar day; categories are not events."""
    return read_verified_growth_observation(path, today)["counts"]


def read_verified_growth_observation(path: Path, today: str, *, window_days: int = 7) -> dict[str, Any]:
    """Read a dated observation for gate/pulse consumers without writing the ledger.

    A quiet day is different from missing evidence, and neither establishes a
    lifetime growth trend. Keep today's event count, recent history, and source
    quality separate so callers cannot mistake category counts for task counts.
    """
    from utils.model_usage_metrics import SHANGHAI

    period_day = date.fromisoformat(today)
    if window_days < 1:
        raise ValueError("window_days must be positive")
    first_day = period_day - timedelta(days=window_days - 1)
    counts = {category: 0 for category in sorted(ALLOWED_CATEGORIES)}
    observation: dict[str, Any] = {
        "status": "missing",
        "reason": "ledger_missing",
        "measurement_kind": "derived",
        "scope": {"global": True},
        "period_day": today,
        "timezone": "Asia/Shanghai",
        "window_days": window_days,
        "counts": counts,
        "event_count": 0,
        "window_event_count": 0,
        "history_event_count": 0,
        "last_verified_at": None,
        "source_path": str(path),
    }
    if not path.is_file():
        return observation
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        observation["status"] = "partial"
        observation["reason"] = "ledger_unreadable"
        return observation
    seen: set[tuple[str, str]] = set()
    invalid_rows = 0
    last_verified: datetime | None = None
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            invalid_rows += 1
            continue
        if not isinstance(row, dict):
            invalid_rows += 1
            continue
        method_identity = row.get("method_identity")
        if _valid_method_identity(method_identity):
            identity = (
                "method",
                str(method_identity["source_repo_id"]),
                str(method_identity["method_id"]),
            )
        else:
            identity = (
                "return",
                str(row.get("trace_id") or ""),
                str(row.get("activation_id") or ""),
            )
        categories = row.get("categories")
        refs = row.get("evidence_refs")
        if (
            not all(identity)
            or (method_identity is not None and not _valid_method_identity(method_identity))
            or not _validation_passed({"validation": row.get("validation")})
            or not isinstance(categories, list)
            or not any(category in ALLOWED_CATEGORIES for category in categories if isinstance(category, str))
            or not isinstance(refs, list)
            or not any(isinstance(ref, str) and ref.strip() for ref in refs)
        ):
            invalid_rows += 1
            continue
        try:
            stamp = datetime.fromisoformat(str(row.get("ts") or "").replace("Z", "+00:00"))
        except ValueError:
            invalid_rows += 1
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        day = stamp.astimezone(SHANGHAI).date()
        if day > period_day:
            continue
        if identity in seen:
            continue
        seen.add(identity)
        observation["history_event_count"] += 1
        if last_verified is None or stamp > last_verified:
            last_verified = stamp
        if first_day <= day <= period_day:
            observation["window_event_count"] += 1
        if day == period_day:
            observation["event_count"] += 1
            for category in set(category for category in categories if isinstance(category, str)):
                if category in counts:
                    counts[category] += 1
    observation["last_verified_at"] = last_verified.isoformat() if last_verified else None
    if observation["history_event_count"]:
        observation["status"] = "partial" if invalid_rows else "available"
        observation["reason"] = "invalid_ledger_rows" if invalid_rows else "validated_event_history"
    elif invalid_rows:
        observation["status"] = "partial"
        observation["reason"] = "invalid_ledger_rows"
    else:
        observation["reason"] = "no_validated_event_history"
    observation["invalid_rows"] = invalid_rows
    return observation
