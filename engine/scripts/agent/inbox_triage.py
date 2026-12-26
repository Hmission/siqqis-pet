"""Inbox triage coordinator and CLI (deterministic W1-A; slow path deferred).

It reads a read-only outbox snapshot, writes intent/audit rows, and only calls
the outbox archive interface when the policy is enabled in enforce mode.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.agent import inbox_triage_policy as policy
from scripts.agent import inbox_triage_state as state


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _snapshot(limit: int) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import outbox_body

    return outbox_body.snapshot_for_triage(limit=limit)


def _archive(candidates: List[Dict[str, Any]], permit: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import outbox_body

    return outbox_body.archive_triage_batch(candidates, permit)


def _restore(batch_id: str, action_ids: List[str]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import outbox_body

    return outbox_body.restore_triage_batch(batch_id=batch_id, action_ids=action_ids)


def _receipts(limit: int = 5000) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import outbox_body

    return outbox_body.triage_receipts(limit=limit)


def classify_items(items: List[Dict[str, Any]], config: Dict[str, Any]) -> List[Dict[str, Any]]:
    decisions: List[Dict[str, Any]] = []
    for item in items:
        keep = policy.hard_keep(item, config)
        if keep["keep"]:
            decisions.append(
                {
                    "id": str(item.get("id") or ""),
                    "verdict": "keep",
                    "reason": keep["reason_code"],
                    "rule_id": "",
                }
            )
            continue
        rule = policy.match_archive_rule(item, config)
        if rule:
            decisions.append(
                {
                    "id": str(item.get("id") or ""),
                    "verdict": "archive_candidate",
                    "reason": "deterministic_rule",
                    "rule_id": str(rule.get("rule_id") or ""),
                }
            )
        else:
            decisions.append(
                {
                    "id": str(item.get("id") or ""),
                    "verdict": "semantic_needed",
                    "reason": "needs_semantic",
                    "rule_id": "",
                }
            )
    return decisions


def _cache_key_for(item: Dict[str, Any]) -> str:
    candidate = dict(item)
    candidate["_content_hash"] = policy.content_hash(item)
    return state.candidate_key(candidate)


def run_once(
    *,
    mode: Optional[str] = None,
    limit: Optional[int] = None,
    slow_path_fn: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    config = policy.load_config()
    if not config.get("enabled"):
        return {
            "ok": True,
            "skip": "disabled",
            "config_error": config.get("config_error", ""),
        }
    requested_mode = str(mode or config.get("mode") or "shadow")
    if requested_mode not in ("shadow", "enforce"):
        return {"ok": False, "error": f"invalid_mode:{requested_mode}"}
    if requested_mode == "enforce" and config.get("mode") != "enforce":
        return {"ok": False, "error": "enforce_requires_config_enforce"}

    owner = f"inbox_triage:{uuid.uuid4().hex[:8]}"
    lease = state.acquire_lease(owner, ttl_s=300.0)
    if not lease.get("ok"):
        return {"ok": False, "skip": "lease_held", "lease": lease}
    fencing_token = int(lease["fencing_token"])
    result: Dict[str, Any] = {
        "ok": True,
        "mode": requested_mode,
        "kept": 0,
        "watch": 0,
        "suggested": 0,
        "archived": 0,
        "rejected": 0,
        "deferred": 0,
        "batch_size": 0,
        "slow_path": "deferred" if slow_path_fn is None else "provided",
    }
    try:
        interval = state.check_min_interval(float(config.get("min_interval_s", 600)))
        if not interval.get("ok"):
            return {"ok": True, "skip": "min_interval", "remaining_s": interval.get("remaining_s", 0.0)}
        events = state.read_ledger()
        resolved = {
            str(event.get("action_id") or "")
            for event in events
            if event.get("event_type") in (
                "committed",
                "rejected",
                "reconciled_committed",
                "reconciled_uncommitted",
            )
            and event.get("action_id")
        }
        pending_intents = [
            event
            for event in events
            if event.get("event_type") == "intent" and str(event.get("action_id") or "") not in resolved
        ]
        if pending_intents:
            reconciliation = reconcile_once()
            if not reconciliation.get("ok"):
                return {
                    "ok": False,
                    "error": "reconcile_failed",
                    "detail": reconciliation.get("error", ""),
                }
        batch_limit = int(limit if limit is not None else config.get("max_batch", 20))
        batch_limit = max(1, min(batch_limit, int(config.get("max_batch", 20))))
        snapshot = _snapshot(batch_limit)
        if not snapshot.get("ok"):
            state.append_ledger(
                {"event_type": "failed", "stage": "snapshot", "error": str(snapshot.get("error") or "")}
            )
            return {"ok": False, "error": "snapshot_failed", "detail": snapshot.get("error", "")}
        if not snapshot.get("items"):
            try:
                state.mark_run()
            except Exception:
                pass
            return {"ok": True, "reason": "no_candidates", "counts": snapshot.get("counts")}
        try:
            batch_budget = state.try_reserve_batch(int(config.get("max_batches_per_24h", 10)))
        except Exception as exc:
            return {
                "ok": False,
                "error": f"control_budget_failed:{type(exc).__name__}:{exc}",
            }
        if not batch_budget.get("ok"):
            try:
                state.mark_run()
            except Exception:
                pass
            return {"ok": True, "skip": "batch_budget_exceeded", "budget": batch_budget}
        with state.cache_mutex():
            cache = state.load_cache()
            picked = state.pick_batch(
                snapshot.get("items", []),
                cache,
                max_batch=batch_limit,
                slow_path_max_items=int(config.get("slow_path", {}).get("max_items", 12)),
            )
            batch = picked["batch"]
            decisions = classify_items(batch, config)
            result["batch_size"] = len(batch)
            result["deferred"] = len(picked["deferred"])
            by_id = {str(item.get("id") or ""): item for item in batch}
            batch_id = uuid.uuid4().hex[:12]
            archive_budget = max(0, int(config.get("max_archive_per_run", 5)))
            for decision in decisions:
                item = by_id.get(decision["id"])
                if item is None:
                    continue
                key = _cache_key_for(item)
                content_hash = policy.content_hash(item)
                if decision["verdict"] == "keep":
                    state.append_ledger(
                        {
                            "event_type": "observed",
                            "id": decision["id"],
                            "content_hash": content_hash,
                            "verdict": "keep",
                            "reason": decision["reason"],
                            "policy_version": snapshot.get("policy_version", ""),
                        }
                    )
                    state.update_cache_entry(
                        cache,
                        key,
                        state="permanent_keep",
                        reason=decision["reason"],
                        policy_version=snapshot.get("policy_version", ""),
                    )
                    result["kept"] += 1
                    continue

                if decision["verdict"] == "semantic_needed":
                    retry_at = time.time() + max(60, int(config.get("min_interval_s", 600)))
                    state.append_ledger(
                        {
                            "event_type": "observed",
                            "id": decision["id"],
                            "content_hash": content_hash,
                            "verdict": "watch",
                            "reason": "slow_path_deferred",
                            "policy_version": snapshot.get("policy_version", ""),
                        }
                    )
                    state.update_cache_entry(
                        cache,
                        key,
                        state="pending",
                        reason="slow_path_deferred",
                        retry_at=retry_at,
                        policy_version=snapshot.get("policy_version", ""),
                    )
                    result["watch"] += 1
                    continue

                if requested_mode == "enforce" and result["archived"] >= archive_budget:
                    retry_at = time.time() + max(60, int(config.get("min_interval_s", 600)))
                    state.append_ledger(
                        {
                            "event_type": "observed",
                            "id": decision["id"],
                            "content_hash": content_hash,
                            "verdict": "deferred",
                            "reason": "max_archive_per_run",
                            "policy_version": snapshot.get("policy_version", ""),
                        }
                    )
                    state.update_cache_entry(
                        cache,
                        key,
                        state="pending",
                        reason="max_archive_per_run",
                        retry_at=retry_at,
                        policy_version=snapshot.get("policy_version", ""),
                    )
                    result["deferred"] += 1
                    continue

                action_id = uuid.uuid4().hex
                candidate = {
                    "id": decision["id"],
                    "content_hash": content_hash,
                    "rule_id": decision["rule_id"],
                    "action_id": action_id,
                }
                if requested_mode == "shadow":
                    state.append_ledger(
                        {
                            "event_type": "suggested_archive",
                            "id": decision["id"],
                            "content_hash": content_hash,
                            "action_id": action_id,
                            "rule_id": decision["rule_id"],
                            "policy_version": snapshot.get("policy_version", ""),
                        }
                    )
                    state.update_cache_entry(
                        cache,
                        key,
                        state="suggested",
                        reason="shadow",
                        action_id=action_id,
                        policy_version=snapshot.get("policy_version", ""),
                    )
                    result["suggested"] += 1
                    continue

                state.append_ledger(
                    {
                        "event_type": "intent",
                        "id": decision["id"],
                        "content_hash": content_hash,
                        "action_id": action_id,
                        "batch_id": batch_id,
                        "rule_id": decision["rule_id"],
                        "policy_version": snapshot.get("policy_version", ""),
                    }
                )
                if not state.validate_lease(owner, fencing_token).get("ok"):
                    raise state.TriageStateError("lease_lost_before_archive")
                archive_result = _archive(
                    [candidate],
                    {
                        "mode": "enforce",
                        "policy_version": snapshot.get("policy_version", ""),
                        "batch_id": batch_id,
                    },
                )
                if archive_result.get("ok") and archive_result.get("archived"):
                    state.append_ledger(
                        {
                            "event_type": "committed",
                            "id": decision["id"],
                            "content_hash": content_hash,
                            "action_id": action_id,
                            "batch_id": batch_id,
                            "rule_id": decision["rule_id"],
                            "policy_version": snapshot.get("policy_version", ""),
                        }
                    )
                    state.update_cache_entry(
                        cache,
                        key,
                        state="archived",
                        reason="committed",
                        action_id=action_id,
                        policy_version=snapshot.get("policy_version", ""),
                    )
                    result["archived"] += 1
                    continue

                reason = "archive_rejected"
                if not archive_result.get("ok"):
                    reason = str(archive_result.get("error") or "archive_failed")
                elif archive_result.get("skipped"):
                    reason = str(archive_result["skipped"][0].get("reason") or "archive_skipped")
                elif archive_result.get("failed"):
                    reason = str(archive_result["failed"][0].get("reason") or "archive_failed")
                state.append_ledger(
                    {
                        "event_type": "rejected",
                        "id": decision["id"],
                        "content_hash": content_hash,
                        "action_id": action_id,
                        "batch_id": batch_id,
                        "reason": reason,
                        "policy_version": snapshot.get("policy_version", ""),
                    }
                )
                retry = state.schedule_retry(state.cache_entry(cache, key), now_epoch=time.time())
                state.update_cache_entry(
                    cache,
                    key,
                    state=retry["state"],
                    reason=reason,
                    attempts=retry["attempts"],
                    first_failure_at=retry["first_failure_at"],
                    retry_at=retry["retry_at"],
                    policy_version=snapshot.get("policy_version", ""),
                )
                result["rejected"] += 1
            state.prune_cache(cache)
            state.save_cache(cache)
            try:
                result["control"] = state.mark_run()
            except Exception as exc:
                result["control_warning"] = f"{type(exc).__name__}: {exc}"
        return result
    except state.TriageStateError as exc:
        return {"ok": False, "error": str(exc), **{k: v for k, v in result.items() if k != "ok"}}
    finally:
        state.release_lease(owner, fencing_token)


def reconcile_once() -> Dict[str, Any]:
    receipts = _receipts()
    if not receipts.get("ok"):
        return {"ok": False, "error": receipts.get("error", "receipts_unavailable")}
    events = state.read_ledger()
    resolved = {
        str(event.get("action_id") or "")
        for event in events
        if event.get("event_type") in (
            "committed",
            "rejected",
            "reconciled_committed",
            "reconciled_uncommitted",
        )
        and event.get("action_id")
    }
    intents = [
        event
        for event in events
        if event.get("event_type") == "intent" and str(event.get("action_id") or "") not in resolved
    ]
    result = state.reconcile(intents, receipts.get("receipts", []), events)
    for action_id in result["reconciled_committed"]:
        state.append_ledger(
            {"event_type": "reconciled_committed", "action_id": action_id, "reason": "receipt_without_commit_log"}
        )
    for action_id in result["reconciled_uncommitted"]:
        state.append_ledger(
            {"event_type": "reconciled_uncommitted", "action_id": action_id, "reason": "intent_without_receipt"}
        )
    return {"ok": True, **result}


def inspect(limit: Optional[int] = None) -> Dict[str, Any]:
    config = policy.load_config()
    cap = int(limit if limit is not None else config.get("max_batch", 20))
    snapshot = _snapshot(max(1, min(cap, 200)))
    if not snapshot.get("ok"):
        return {"ok": False, "error": snapshot.get("error", "snapshot_failed")}
    decisions = classify_items(snapshot.get("items", []), config)
    return {
        "ok": True,
        "config": {
            "enabled": bool(config.get("enabled")),
            "mode": config.get("mode"),
            "config_error": config.get("config_error", ""),
            "policy_version": policy.policy_version(config),
        },
        "counts": snapshot.get("counts"),
        "items": snapshot.get("items", []),
        "decisions": decisions,
    }


def status() -> Dict[str, Any]:
    config = policy.load_config()
    snapshot = _snapshot(int(config.get("max_batch", 20)))
    control = state.load_control()
    cache = state.load_cache()
    return {
        "ok": True,
        "config": {
            "enabled": bool(config.get("enabled")),
            "mode": config.get("mode"),
            "config_error": config.get("config_error", ""),
            "policy_version": policy.policy_version(config),
        },
        "counts": snapshot.get("counts") if snapshot.get("ok") else None,
        "snapshot_error": snapshot.get("error", ""),
        "lease": control.get("lease"),
        "last_run_at": control.get("last_run_at", ""),
        "cache_items": len(cache.get("items", {})),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="SIQQIS_CORE king outbox triage")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_shadow = sub.add_parser("run-shadow")
    run_shadow.add_argument("--limit", type=int, default=0)
    run_enforce = sub.add_parser("run-enforce")
    run_enforce.add_argument("--limit", type=int, default=0)
    inspect_parser = sub.add_parser("inspect")
    inspect_parser.add_argument("--limit", type=int, default=0)
    sub.add_parser("status")
    restore_parser = sub.add_parser("restore")
    restore_parser.add_argument("--batch-id", default="")
    restore_parser.add_argument("--action-id", action="append", default=[])
    sub.add_parser("reconcile")
    args = parser.parse_args(argv)

    if args.cmd == "run-shadow":
        result = run_once(mode="shadow", limit=args.limit or None)
    elif args.cmd == "run-enforce":
        result = run_once(mode="enforce", limit=args.limit or None)
    elif args.cmd == "inspect":
        result = inspect(limit=args.limit or None)
    elif args.cmd == "status":
        result = status()
    elif args.cmd == "restore":
        result = _restore(args.batch_id, list(args.action_id or []))
    elif args.cmd == "reconcile":
        result = reconcile_once()
    else:
        result = {"ok": False, "error": f"unknown_command:{args.cmd}"}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())