"""Triage audit, cache, lease and retry state.

The ledger is operation evidence, not a message source and not a processed-set.
Cache/control are rebuildable/operational files under the same data root.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from utils.file_mutex import file_mutex
from utils.storage_roots import get_data_root

RETRY_DELAYS = (60.0, 300.0, 1800.0)
DEFAULT_CACHE: Dict[str, Any] = {"version": "1", "items": {}, "updated_at": ""}
DEFAULT_CONTROL: Dict[str, Any] = {
    "version": "1",
    "lease": {"owner": "", "expires_at": 0.0, "fencing_token": 0},
    "budget": {
        "window_start": 0.0,
        "batches": 0,
        "tokens": 0,
        "cost": 0.0,
        "reserved_tokens": 0,
        "reserved_cost": 0.0,
    },
    "last_run_at": "",
    "last_run_epoch": 0.0,
}


class TriageStateError(RuntimeError):
    """State write failed; callers must stop new auto-archives and alert."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _root() -> Path:
    override = os.environ.get("SIQQIS_INBOX_TRIAGE_ROOT", "").strip()
    if override:
        return Path(override)
    return Path(get_data_root()) / "inbox_triage"


def ledger_path() -> Path:
    return _root() / "ledger.jsonl"


def cache_path() -> Path:
    return _root() / "cache.json"


def control_path() -> Path:
    return _root() / "control.json"


def _lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _load_json(path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
    if not path.exists():
        return json.loads(json.dumps(default))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return json.loads(json.dumps(default))
    return data if isinstance(data, dict) else json.loads(json.dumps(default))


def append_ledger(event: Dict[str, Any], *, now: Optional[str] = None) -> Dict[str, Any]:
    """Append one complete JSONL row under a cross-process lock; fsync before return."""
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": now or _now_iso(), **event}
    line = json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        with file_mutex(_lock_path(path), timeout=5.0):
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
                os.fsync(fh.fileno())
    except Exception as exc:  # noqa: BLE001 - ledger failure must be visible
        raise TriageStateError(f"ledger_write_failed:{type(exc).__name__}:{exc}") from exc
    return row


def read_ledger(limit: int = 0) -> List[Dict[str, Any]]:
    path = ledger_path()
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    rows: List[Dict[str, Any]] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    if limit > 0:
        rows = rows[-limit:]
    return rows


def load_cache() -> Dict[str, Any]:
    data = _load_json(cache_path(), DEFAULT_CACHE)
    if not isinstance(data.get("items"), dict):
        return json.loads(json.dumps(DEFAULT_CACHE))
    return data


def save_cache(cache: Dict[str, Any]) -> None:
    cache["updated_at"] = _now_iso()
    _atomic_write_json(cache_path(), cache)


def cache_mutex():
    return file_mutex(_lock_path(cache_path()), timeout=5.0)


def candidate_key(candidate: Dict[str, Any]) -> str:
    mid = str(candidate.get("id") or "").strip()
    digest = str(candidate.get("_content_hash") or candidate.get("content_hash") or "").strip()
    return f"{mid}:{digest}" if mid and digest else ""


def cache_entry(cache: Dict[str, Any], key: str) -> Dict[str, Any]:
    items = cache.get("items")
    if not isinstance(items, dict):
        return {}
    entry = items.get(key)
    return entry if isinstance(entry, dict) else {}


def update_cache_entry(cache: Dict[str, Any], key: str, **fields: Any) -> Dict[str, Any]:
    items = cache.setdefault("items", {})
    if not isinstance(items, dict):
        items = {}
        cache["items"] = items
    entry = dict(items.get(key) or {})
    entry.update(fields)
    entry["updated_at"] = _now_iso()
    items[key] = entry
    return entry


def prune_cache(cache: Dict[str, Any], max_items: int = 5000) -> Dict[str, Any]:
    items = cache.get("items")
    if not isinstance(items, dict) or max_items <= 0 or len(items) <= max_items:
        return cache
    ordered = sorted(
        items.items(),
        key=lambda pair: str((pair[1] or {}).get("updated_at") or ""),
    )
    cache["items"] = dict(ordered[-max_items:])
    return cache


def load_control() -> Dict[str, Any]:
    data = _load_json(control_path(), DEFAULT_CONTROL)
    control = json.loads(json.dumps(DEFAULT_CONTROL))
    lease = data.get("lease")
    if isinstance(lease, dict):
        control["lease"].update(
            {
                "owner": str(lease.get("owner") or ""),
                "expires_at": float(lease.get("expires_at") or 0.0),
                "fencing_token": int(lease.get("fencing_token") or 0),
            }
        )
    budget = data.get("budget")
    if isinstance(budget, dict):
        for key in ("window_start", "batches", "tokens", "cost", "reserved_tokens", "reserved_cost"):
            value = budget.get(key, control["budget"][key])
            control["budget"][key] = value
    control["last_run_at"] = str(data.get("last_run_at") or "")
    try:
        control["last_run_epoch"] = float(data.get("last_run_epoch") or 0.0)
    except (TypeError, ValueError):
        control["last_run_epoch"] = 0.0
    return control


def save_control(control: Dict[str, Any]) -> None:
    _atomic_write_json(control_path(), control)


def acquire_lease(owner: str, ttl_s: float = 3600.0) -> Dict[str, Any]:
    owner = str(owner or "").strip()
    if not owner:
        return {"ok": False, "reason": "owner_required"}
    with file_mutex(_lock_path(control_path()), timeout=5.0):
        control = load_control()
        lease = control["lease"]
        now = time.time()
        held_until = float(lease.get("expires_at") or 0.0)
        if lease.get("owner") and lease["owner"] != owner and held_until > now:
            return {
                "ok": False,
                "reason": "lease_held",
                "owner": lease.get("owner", ""),
                "expires_at": held_until,
                "fencing_token": int(lease.get("fencing_token") or 0),
            }
        token = int(lease.get("fencing_token") or 0) + 1
        lease.update({"owner": owner, "expires_at": now + max(1.0, float(ttl_s)), "fencing_token": token})
        control["lease"] = lease
        save_control(control)
    return {"ok": True, "owner": owner, "expires_at": lease["expires_at"], "fencing_token": token}


def validate_lease(owner: str, fencing_token: int) -> Dict[str, Any]:
    control = load_control()
    lease = control["lease"]
    ok = (
        lease.get("owner") == owner
        and int(lease.get("fencing_token") or 0) == int(fencing_token)
        and float(lease.get("expires_at") or 0.0) > time.time()
    )
    return {
        "ok": ok,
        "owner": lease.get("owner", ""),
        "expires_at": float(lease.get("expires_at") or 0.0),
        "fencing_token": int(lease.get("fencing_token") or 0),
    }


def release_lease(owner: str, fencing_token: int) -> Dict[str, Any]:
    with file_mutex(_lock_path(control_path()), timeout=5.0):
        control = load_control()
        lease = control["lease"]
        if lease.get("owner") == owner and int(lease.get("fencing_token") or 0) == int(fencing_token):
            lease["owner"] = ""
            lease["expires_at"] = 0.0
            control["lease"] = lease
            save_control(control)
            return {"ok": True}
    return {"ok": False, "reason": "lease_mismatch"}


def check_min_interval(min_interval_s: float, *, now_epoch: Optional[float] = None) -> Dict[str, Any]:
    now = float(now_epoch if now_epoch is not None else time.time())
    control = load_control()
    try:
        last = float(control.get("last_run_epoch") or 0.0)
    except (TypeError, ValueError):
        last = 0.0
    remaining = max(0.0, float(min_interval_s) - (now - last)) if last else 0.0
    return {"ok": remaining <= 0, "remaining_s": remaining, "last_run_epoch": last}


def mark_run(*, now_epoch: Optional[float] = None) -> Dict[str, Any]:
    now = float(now_epoch if now_epoch is not None else time.time())
    with file_mutex(_lock_path(control_path()), timeout=5.0):
        control = load_control()
        control["last_run_epoch"] = now
        control["last_run_at"] = _now_iso()
        save_control(control)
    return {"ok": True, "last_run_epoch": now, "last_run_at": control["last_run_at"]}


def try_reserve_batch(
    max_batches: int,
    *,
    window_s: float = 86400.0,
    now_epoch: Optional[float] = None,
) -> Dict[str, Any]:
    now = float(now_epoch if now_epoch is not None else time.time())
    with file_mutex(_lock_path(control_path()), timeout=5.0):
        control = load_control()
        budget = control["budget"]
        try:
            window_start = float(budget.get("window_start") or 0.0)
        except (TypeError, ValueError):
            window_start = 0.0
        if not window_start or now - window_start > float(window_s):
            budget["window_start"] = now
            budget["batches"] = 0
            budget["tokens"] = 0
            budget["cost"] = 0.0
            budget["reserved_tokens"] = 0
            budget["reserved_cost"] = 0.0
        try:
            used = int(budget.get("batches") or 0)
        except (TypeError, ValueError):
            used = 0
        limit = max(0, int(max_batches))
        if used >= limit:
            return {
                "ok": False,
                "reason": "batch_budget_exceeded",
                "batches": used,
                "max_batches": limit,
                "window_start": budget["window_start"],
            }
        budget["batches"] = used + 1
        control["budget"] = budget
        save_control(control)
    return {
        "ok": True,
        "batches": budget["batches"],
        "max_batches": limit,
        "window_start": budget["window_start"],
    }


def schedule_retry(
    entry: Dict[str, Any],
    *,
    now_epoch: Optional[float] = None,
    max_attempts: int = 3,
    window_s: float = 86400.0,
) -> Dict[str, Any]:
    now = float(now_epoch if now_epoch is not None else time.time())
    attempts = int((entry or {}).get("attempts") or 0) + 1
    first_failure_at = float((entry or {}).get("first_failure_at") or 0.0)
    if not first_failure_at or now - first_failure_at > window_s:
        first_failure_at = now
        attempts = 1
    if attempts > max_attempts:
        return {
            "state": "permanent_keep",
            "attempts": attempts,
            "first_failure_at": first_failure_at,
            "retry_at": None,
        }
    return {
        "state": "pending",
        "attempts": attempts,
        "first_failure_at": first_failure_at,
        "retry_at": now + RETRY_DELAYS[min(attempts - 1, len(RETRY_DELAYS) - 1)],
    }


def reconcile(
    intents: Iterable[Dict[str, Any]],
    receipts: Iterable[Dict[str, Any]],
    events: Iterable[Dict[str, Any]],
) -> Dict[str, Any]:
    intent_ids = [
        str(row.get("action_id") or "")
        for row in intents
        if isinstance(row, dict) and row.get("action_id")
    ]
    receipt_ids = {
        str(row.get("action_id") or "")
        for row in receipts
        if isinstance(row, dict) and row.get("action_id")
    }
    committed = {
        str(row.get("action_id") or "")
        for row in events
        if isinstance(row, dict)
        and row.get("event_type") in ("committed", "reconciled_committed")
        and row.get("action_id")
    }
    reconciled_committed: List[str] = []
    reconciled_uncommitted: List[str] = []
    for action_id in intent_ids:
        if action_id in receipt_ids and action_id not in committed:
            reconciled_committed.append(action_id)
        elif action_id not in receipt_ids:
            reconciled_uncommitted.append(action_id)
    intent_set = set(intent_ids)
    orphan_receipts = [action_id for action_id in receipt_ids if action_id not in intent_set]
    return {
        "reconciled_committed": reconciled_committed,
        "reconciled_uncommitted": reconciled_uncommitted,
        "orphan_receipts": orphan_receipts,
    }


def pick_batch(
    candidates: Iterable[Dict[str, Any]],
    cache: Dict[str, Any],
    *,
    max_batch: int = 20,
    slow_path_max_items: int = 12,
    now_epoch: Optional[float] = None,
) -> Dict[str, Any]:
    now = float(now_epoch if now_epoch is not None else time.time())
    due: List[Dict[str, Any]] = []
    fresh: List[Dict[str, Any]] = []
    deferred: List[Dict[str, Any]] = []
    for candidate in candidates:
        key = candidate_key(candidate)
        entry = cache_entry(cache, key) if key else {}
        state = str(entry.get("state") or "")
        if state == "permanent_keep":
            continue
        retry_at_raw = entry.get("retry_at")
        retry_at = float(retry_at_raw) if isinstance(retry_at_raw, (int, float)) else 0.0
        if state in ("pending", "retry") and retry_at > now:
            deferred.append(candidate)
            continue
        if state in ("pending", "retry") or retry_at:
            due.append(candidate)
        else:
            fresh.append(candidate)
    ordered = due + fresh
    batch = ordered[: max(1, int(max_batch))]
    semantic = [
        candidate
        for candidate in batch
        if not candidate.get("_deterministic_rule")
    ][: max(0, int(slow_path_max_items))]
    return {
        "batch": batch,
        "semantic": semantic,
        "deferred": ordered[max(1, int(max_batch)):] + deferred,
    }