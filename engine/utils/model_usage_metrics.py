"""Canonical model-usage aggregation shared by budgets and embodied hunger.

The reader consumes ``model_usage_unified.jsonl``, deduplicates repeated writer
projections, applies explicit session/host scope, and groups by Shanghai
calendar day. Consumers must surface the returned coverage instead of treating
unscoped rows as evidence for a scoped session.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _timestamp(row: dict[str, Any]) -> datetime | None:
    raw = row.get("ts") or row.get("timestamp")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _tokens(row: dict[str, Any]) -> int | None:
    total = row.get("total_tokens")
    if not isinstance(total, (int, float)):
        total = row.get("tokens")
    if isinstance(total, (int, float)):
        return max(0, int(total))
    parts = [row.get("prompt_tokens"), row.get("completion_tokens")]
    if not any(isinstance(value, (int, float)) for value in parts):
        parts = [row.get("input_tokens"), row.get("output_tokens")]
    if any(isinstance(value, (int, float)) for value in parts):
        return max(0, sum(int(value or 0) for value in parts if isinstance(value, (int, float))))
    return None


def _identity(row: dict[str, Any], parsed_at: datetime, tokens: int) -> tuple[Any, ...]:
    trace_id = row.get("trace_id")
    if trace_id:
        return ("trace", str(trace_id), str(row.get("activation_id") or ""))
    return (
        "shape",
        parsed_at.isoformat(),
        str(row.get("model") or row.get("actual_model_name") or ""),
        str(row.get("route") or row.get("source") or ""),
        str(row.get("dws_session") or row.get("session_id") or ""),
        tokens,
    )


def summarize_model_usage(
    path: Path,
    *,
    now: datetime | None = None,
    session_id: str | None = None,
    host: str | None = None,
    baseline_days: int = 7,
) -> dict[str, Any]:
    """Return scoped daily totals and the previous complete calendar-day baseline."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    today = current.astimezone(SHANGHAI).date()
    prior_days = [today - timedelta(days=offset) for offset in range(baseline_days, 0, -1)]
    totals = {day.isoformat(): 0 for day in [*prior_days, today]}
    calls = {day.isoformat(): 0 for day in [*prior_days, today]}
    seen: set[tuple[Any, ...]] = set()
    parsed_rows = 0
    deduplicated_rows = 0
    scoped_out_rows = 0
    unscoped_session_rows = 0
    unscoped_host_rows = 0

    if path.is_file():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    else:
        lines = []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        row_session = str(row.get("dws_session") or row.get("session_id") or "").strip()
        row_host = str(row.get("host") or row.get("siqqis_core_host") or "").strip()
        if session_id:
            if not row_session:
                unscoped_session_rows += 1
                continue
            if row_session != session_id:
                scoped_out_rows += 1
                continue
        if host:
            if not row_host:
                unscoped_host_rows += 1
                continue
            if row_host != host:
                scoped_out_rows += 1
                continue
        parsed_at = _timestamp(row)
        token_count = _tokens(row)
        if parsed_at is None or token_count is None:
            continue
        parsed_rows += 1
        identity = _identity(row, parsed_at, token_count)
        if identity in seen:
            deduplicated_rows += 1
            continue
        seen.add(identity)
        day = parsed_at.astimezone(SHANGHAI).date().isoformat()
        if day in totals:
            totals[day] += token_count
            calls[day] += 1

    baseline_values = [totals[day.isoformat()] for day in prior_days]
    baseline = sum(baseline_values) / len(baseline_values) if baseline_values else 0.0
    today_key = today.isoformat()
    partial_scope = bool(session_id and unscoped_session_rows) or bool(host and unscoped_host_rows)
    return {
        "today": today_key,
        "today_tokens": totals[today_key],
        "calls_today": calls[today_key],
        "baseline_avg": int(round(baseline)),
        "baseline_days": [day.isoformat() for day in prior_days],
        "daily_tokens": totals,
        "parsed_rows": parsed_rows,
        "deduplicated_rows": deduplicated_rows,
        "scope": {"session_id": session_id, "host": host},
        "coverage": {
            "status": "partial" if partial_scope else ("available" if parsed_rows else "missing"),
            "scoped_out_rows": scoped_out_rows,
            "unscoped_session_rows": unscoped_session_rows,
            "unscoped_host_rows": unscoped_host_rows,
        },
    }
