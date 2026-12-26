#!/usr/bin/env python3
"""Check Awakeable token lifecycle balance.

SSOT: docs/engine/subsystems/awakeable_registry/30_design_deltas/20260425_design_mechanism_verification.md
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parent.parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:
    pass

from scripts.governance.awakeable_probe_utils import (
    DEFAULT_PROBE_DIR,
    DEFAULT_REGISTRY_DIR,
    REPO_ROOT,
    event_counts,
    open_registry_tokens,
    probe_events,
    registry_state,
    resolve_mode,
    utc_now,
    write_json_report,
)
from scripts.governance.intercept_registry import format_intercept

DEFAULT_OUT = REPO_ROOT / "data" / "_governance" / "awakeable_token_balance.json"


def build_report(*, registry_dir: Path, probe_dir: Path, since: str = "", max_age_days: int = 0) -> Dict[str, Any]:
    latest = registry_state(registry_dir)
    open_tokens = open_registry_tokens(registry_dir)
    effective_since = since
    if not effective_since and max_age_days > 0:
        effective_since = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).strftime("%Y-%m-%d")
    events = probe_events(probe_dir, since=effective_since)
    counts = event_counts(events)
    issues: list[Dict[str, Any]] = []

    for event_id in ("lookup_miss", "apply_not_merged", "bridge_apply_not_merged"):
        if counts.get(event_id, 0):
            issues.append(
                {
                    "kind": event_id,
                    "count": counts[event_id],
                    "intercept_id": "awakeable.apply_not_merged" if "apply" in event_id else "awakeable.lookup_miss",
                }
            )

    if counts.get("pause_emitted", 0) and counts.get("register_hit", 0) < counts.get("pause_emitted", 0):
        issues.append(
            {
                "kind": "pause_without_registered_locator",
                "pause_emitted": counts.get("pause_emitted", 0),
                "register_hit": counts.get("register_hit", 0),
                "intercept_id": "engine.pause.blocking_review",
            }
        )

    return {
        "generated_at_utc": utc_now(),
        "registry_dir": str(registry_dir),
        "probe_dir": str(probe_dir),
        "since": effective_since,
        "latest_token_count": len(latest),
        "open_token_count": len(open_tokens),
        "open_review_task_ids": sorted(open_tokens),
        "event_counts": counts,
        "issues": issues,
        "ssot": "docs/engine/subsystems/awakeable_registry/30_design_deltas/20260425_design_mechanism_verification.md",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry-dir", default=str(DEFAULT_REGISTRY_DIR))
    parser.add_argument("--probe-dir", default=str(DEFAULT_PROBE_DIR))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--since", default="")
    parser.add_argument("--max-age-days", type=int, default=0, help="只统计最近 N 天的 probe 事件（默认0=全量）")
    parser.add_argument("--mode", default="")
    args = parser.parse_args(argv)

    mode = resolve_mode("SIQQIS_AWAKEABLE_TOKEN_BALANCE_MODE", args.mode)
    if mode == "off":
        print("[awakeable_token_balance] off - skip")
        return 0

    report = build_report(
        registry_dir=Path(args.registry_dir),
        probe_dir=Path(args.probe_dir),
        since=str(args.since or ""),
        max_age_days=int(args.max_age_days or 0),
    )
    report["mode"] = mode
    write_json_report(Path(args.out), report)

    issues = report["issues"]
    if issues:
        print(
            f"[awakeable_token_balance] warn: {len(issues)} issue(s), "
            f"open_tokens={report['open_token_count']} · report={args.out}"
        )
        if mode == "hard":
            print(
                format_intercept("awakeable.lookup_miss", detail=f"issues={len(issues)}"),
                file=sys.stderr,
            )
            return 1
        return 0
    print(f"[awakeable_token_balance] ok · open_tokens={report['open_token_count']} · report={args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
