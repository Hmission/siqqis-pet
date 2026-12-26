#!/usr/bin/env python3
"""Lightweight operational commitments ledger.

Commitments are scoped action debts. They are not long-term memory and do
not resume paused executions; they only help heartbeat/agents find due
follow-up work.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List

ROOT = Path(__file__).resolve().parents[2]
LEDGER_JSONL = ROOT / "data" / "sharingan" / "commitments" / "commitments.jsonl"
STATUSES = {"pending", "sent", "dismissed", "expired"}


def _utc_now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _format_ts(dt: _dt.datetime) -> str:
    return dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(value: str | None) -> _dt.datetime | None:
    if not value:
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"
    try:
        dt = _dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return dt.astimezone(_dt.timezone.utc)


def _scope_key(item: Dict[str, Any]) -> str:
    return "|".join(
        [
            str(item.get("agent_id") or ""),
            str(item.get("session_key") or ""),
            str(item.get("channel") or ""),
            str(item.get("to") or ""),
            str(item.get("thread_id") or ""),
        ]
    )


def _commitment_id(scope_key: str, dedupe_key: str) -> str:
    digest = hashlib.sha1(f"{scope_key}|{dedupe_key}".encode("utf-8")).hexdigest()[:12]
    return f"com_{digest}"


def load_ledger(path: Path = LEDGER_JSONL) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def save_ledger(items: Iterable[Dict[str, Any]], path: Path = LEDGER_JSONL) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(path)


def add_commitment(
    *,
    agent_id: str,
    session_key: str,
    channel: str,
    due_at: str,
    suggested_text: str,
    dedupe_key: str,
    source: str = "manual",
    to: str = "",
    thread_id: str = "",
    now: _dt.datetime | None = None,
    path: Path = LEDGER_JSONL,
) -> Dict[str, Any]:
    now = now or _utc_now()
    base = {
        "agent_id": agent_id,
        "session_key": session_key,
        "channel": channel,
        "to": to,
        "thread_id": thread_id,
    }
    scope_key = _scope_key(base)
    item = {
        "commitment_id": _commitment_id(scope_key, dedupe_key),
        "source": source,
        "scope_key": scope_key,
        "agent_id": agent_id,
        "session_key": session_key,
        "channel": channel,
        "to": to,
        "thread_id": thread_id,
        "dedupe_key": dedupe_key,
        "due_at": due_at,
        "suggested_text": suggested_text,
        "status": "pending",
        "created_at": _format_ts(now),
        "updated_at": _format_ts(now),
    }
    items = load_ledger(path)
    replaced = False
    for idx, existing in enumerate(items):
        if existing.get("scope_key") == scope_key and existing.get("dedupe_key") == dedupe_key:
            created_at = existing.get("created_at") or item["created_at"]
            item["created_at"] = created_at
            items[idx] = {**existing, **item}
            replaced = True
            break
    if not replaced:
        items.append(item)
    save_ledger(items, path)
    return item


def list_commitments(status: str = "", path: Path = LEDGER_JSONL) -> List[Dict[str, Any]]:
    items = load_ledger(path)
    if status:
        items = [item for item in items if item.get("status") == status]
    return sorted(items, key=lambda item: (item.get("due_at") or "", item.get("commitment_id") or ""))


def summarize_commitments(
    *,
    session_key: str,
    agent_id: str = "",
    now: _dt.datetime | None = None,
    path: Path = LEDGER_JSONL,
) -> Dict[str, Any]:
    """Return a read-only, UI-safe summary for router gate/status.

    The summary intentionally exposes counts and timing only. It does not
    expose commitment ids, scope keys, or suggested text.
    """
    now = now or _utc_now()
    items = [
        item
        for item in load_ledger(path)
        if item.get("session_key") == session_key and (not agent_id or item.get("agent_id") == agent_id)
    ]
    pending = [item for item in items if item.get("status") == "pending"]
    due = []
    for item in pending:
        due_at = _parse_ts(str(item.get("due_at") or ""))
        if due_at and due_at <= now:
            due.append(item)
    next_due_values = [str(item.get("due_at") or "") for item in pending if item.get("due_at")]
    next_due_values.sort()
    return {
        "_type": "operational_commitments_summary",
        "session_key": session_key,
        "agent_id": agent_id,
        "pending_count": len(pending),
        "due_count": len(due),
        "next_due_at": next_due_values[0] if next_due_values else "",
        "source": "data/sharingan/commitments/commitments.jsonl",
        "boundary": "read_only_not_awakeable",
    }


def due_commitments(
    *,
    agent_id: str,
    session_key: str,
    now: _dt.datetime | None = None,
    max_per_day: int = 3,
    path: Path = LEDGER_JSONL,
) -> List[Dict[str, Any]]:
    now = now or _utc_now()
    cutoff = now - _dt.timedelta(hours=24)
    items = load_ledger(path)
    sent_recent = [
        item
        for item in items
        if item.get("agent_id") == agent_id
        and item.get("session_key") == session_key
        and item.get("status") == "sent"
        and (_parse_ts(str(item.get("sent_at") or "")) or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)) >= cutoff
    ]
    remaining = max(0, max_per_day - len(sent_recent))
    due: List[Dict[str, Any]] = []
    for item in items:
        if item.get("status") != "pending":
            continue
        if item.get("agent_id") != agent_id or item.get("session_key") != session_key:
            continue
        due_at = _parse_ts(str(item.get("due_at") or ""))
        if due_at and due_at <= now:
            due.append(item)
    due.sort(key=lambda item: (item.get("due_at") or "", item.get("commitment_id") or ""))
    return due[:remaining]


def set_status(
    commitment_ids: Iterable[str],
    status: str,
    *,
    now: _dt.datetime | None = None,
    path: Path = LEDGER_JSONL,
) -> int:
    if status not in STATUSES:
        raise ValueError(f"invalid status: {status}")
    now = now or _utc_now()
    id_set = set(commitment_ids)
    items = load_ledger(path)
    changed = 0
    for item in items:
        if item.get("commitment_id") not in id_set:
            continue
        item["status"] = status
        item["updated_at"] = _format_ts(now)
        if status == "sent":
            item["sent_at"] = _format_ts(now)
        changed += 1
    save_ledger(items, path)
    return changed


def _print_items(items: List[Dict[str, Any]], as_json: bool) -> None:
    if as_json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    for item in items:
        print(f"{item.get('commitment_id')} [{item.get('status')}] due={item.get('due_at')}")
        print(f"  scope={item.get('scope_key')}")
        print(f"  {item.get('suggested_text')}")
    print(f"-- total {len(items)}")


def cmd_add(args: argparse.Namespace) -> int:
    if not args.suggested_text or len(args.suggested_text) > 500:
        print("ERROR: --suggested-text required and must be <=500 chars", file=sys.stderr)
        return 2
    if not _parse_ts(args.due_at):
        print("ERROR: --due-at must be ISO timestamp", file=sys.stderr)
        return 2
    item = add_commitment(
        agent_id=args.agent_id,
        session_key=args.session_key,
        channel=args.channel,
        due_at=args.due_at,
        suggested_text=args.suggested_text,
        dedupe_key=args.dedupe_key,
        source=args.source,
        to=args.to,
        thread_id=args.thread_id,
    )
    print(f"OK added {item['commitment_id']}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    _print_items(list_commitments(status=args.status), args.json)
    return 0


def cmd_due(args: argparse.Namespace) -> int:
    now = _parse_ts(args.now) if args.now else None
    _print_items(
        due_commitments(
            agent_id=args.agent_id,
            session_key=args.session_key,
            now=now,
            max_per_day=args.max_per_day,
        ),
        args.json,
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    changed = set_status(args.ids, args.status)
    print(f"OK {args.status} {changed}")
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Operational commitments ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="add or update a commitment")
    p_add.add_argument("--agent-id", required=True)
    p_add.add_argument("--session-key", required=True)
    p_add.add_argument("--channel", required=True)
    p_add.add_argument("--due-at", required=True)
    p_add.add_argument("--suggested-text", required=True)
    p_add.add_argument("--dedupe-key", required=True)
    p_add.add_argument("--source", default="manual")
    p_add.add_argument("--to", default="")
    p_add.add_argument("--thread-id", default="")
    p_add.set_defaults(func=cmd_add)

    p_list = sub.add_parser("list", help="list commitments")
    p_list.add_argument("--status", choices=sorted(STATUSES), default="")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_due = sub.add_parser("due", help="list due commitments for scope")
    p_due.add_argument("--agent-id", required=True)
    p_due.add_argument("--session-key", required=True)
    p_due.add_argument("--now", default="")
    p_due.add_argument("--max-per-day", type=int, default=3)
    p_due.add_argument("--json", action="store_true")
    p_due.set_defaults(func=cmd_due)

    for cmd, status in (("mark-sent", "sent"), ("dismiss", "dismissed"), ("expire", "expired")):
        parser = sub.add_parser(cmd, help=f"mark commitments as {status}")
        parser.add_argument("ids", nargs="+")
        parser.set_defaults(func=cmd_status, status=status)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
