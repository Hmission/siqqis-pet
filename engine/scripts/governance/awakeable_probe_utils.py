#!/usr/bin/env python3
"""Awakeable probe report helpers.

SSOT: docs/engine/subsystems/awakeable_registry/30_design_deltas/20260425_design_mechanism_verification.md
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional

from utils.storage_paths import DATA_ROOT

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_REGISTRY_DIR = DATA_ROOT / "review" / "awakeable_registry"
DEFAULT_PROBE_DIR = DATA_ROOT / "_governance" / "awakeable_probe_events"

LEDGER_PROJECTION_NAME = "_ledger_projection.json"
LEDGER_PROJECTION_SCHEMA_V1 = "review_awakeable_ledger_projection.v1"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_mode(env_name: str, explicit: str = "") -> str:
    raw = (explicit or os.environ.get(env_name) or "warn").strip().lower()
    return raw if raw in {"off", "warn", "hard"} else "warn"


def iter_jsonl(path: Path) -> Iterator[Dict[str, Any]]:
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            yield obj


def iter_jsonl_dir(root: Path, *, include_miss: bool = False) -> Iterator[Dict[str, Any]]:
    if not root.is_dir():
        return
    for path in sorted(root.glob("*.jsonl")):
        if not include_miss and path.name.startswith("miss_"):
            continue
        yield from iter_jsonl(path)


def ledger_projection_enabled() -> bool:
    """Env SIQQIS_AWAKEABLE_LEDGER_PROJECTION=off disables read-side cache (always full scan)."""
    raw = (os.environ.get("SIQQIS_AWAKEABLE_LEDGER_PROJECTION") or "on").strip().lower()
    return raw not in {"off", "0", "false", "no"}


def max_source_jsonl_mtime_ns(root: Path) -> int:
    """Latest mtime among `*.jsonl` sources (excludes projection and non-jsonl)."""
    best = 0
    if not root.is_dir():
        return 0
    for p in root.glob("*.jsonl"):
        try:
            best = max(best, p.stat().st_mtime_ns)
        except OSError:
            continue
    return best


def scan_registry_state_from_jsonl(root: Path) -> Dict[str, Dict[str, Any]]:
    """Full scan: latest jsonl line per review_task_id (same semantics as historical registry_state)."""
    latest: Dict[str, Dict[str, Any]] = {}
    for obj in iter_jsonl_dir(root):
        rid = ""
        loc = obj.get("loc")
        if isinstance(loc, dict):
            rid = str(loc.get("review_task_id") or "").strip()
        if not rid:
            rid = str(obj.get("review_task_id") or "").strip()
        if not rid:
            continue
        latest[rid] = obj
    return latest


def _try_read_fresh_projection(root: Path) -> Optional[Dict[str, Dict[str, Any]]]:
    if not ledger_projection_enabled():
        return None
    path = root / LEDGER_PROJECTION_NAME
    if not path.is_file():
        return None
    try:
        proj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if str(proj.get("schema") or "") != LEDGER_PROJECTION_SCHEMA_V1:
        return None
    current = max_source_jsonl_mtime_ns(root)
    stored = int(proj.get("max_source_mtime_ns", -1))
    if current != stored:
        return None
    latest = proj.get("latest_by_rid")
    if not isinstance(latest, dict):
        return None
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in latest.items():
        if isinstance(v, dict):
            out[str(k)] = v
    return out


def write_ledger_projection(root: Path, latest: Dict[str, Dict[str, Any]]) -> None:
    """Persist read-side projector; safe no-op when projection disabled."""
    if not ledger_projection_enabled():
        return
    root.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, Any] = {
        "schema": LEDGER_PROJECTION_SCHEMA_V1,
        "built_at_utc": utc_now(),
        "max_source_mtime_ns": max_source_jsonl_mtime_ns(root),
        "latest_by_rid": latest,
        "open_review_task_ids": sorted(
            rid for rid, obj in latest.items() if obj.get("op") == "register" and isinstance(obj.get("loc"), dict)
        ),
    }
    (root / LEDGER_PROJECTION_NAME).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def registry_state(root: Path = DEFAULT_REGISTRY_DIR) -> Dict[str, Dict[str, Any]]:
    """Return latest operation per review_task_id; uses `_ledger_projection.json` when sources unchanged."""
    cached = _try_read_fresh_projection(root)
    if cached is not None:
        return cached
    latest = scan_registry_state_from_jsonl(root)
    write_ledger_projection(root, latest)
    return latest


def open_registry_tokens(root: Path = DEFAULT_REGISTRY_DIR) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for rid, obj in registry_state(root).items():
        if obj.get("op") == "register" and isinstance(obj.get("loc"), dict):
            out[rid] = obj["loc"]
    return out


def probe_events(root: Path = DEFAULT_PROBE_DIR, *, since: str = "") -> list[Dict[str, Any]]:
    events = list(iter_jsonl_dir(root, include_miss=True))
    if since:
        events = [e for e in events if str(e.get("ts") or "") >= since]
    return events


def event_counts(events: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for event in events:
        eid = str(event.get("event_id") or "").strip()
        if not eid:
            continue
        counts[eid] = counts.get(eid, 0) + 1
    return counts


def write_json_report(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
