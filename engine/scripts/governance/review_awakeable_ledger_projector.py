#!/usr/bin/env python3
"""Review awakeable registry ledger: read-side projection + optional month summary (TENG-REVIEW-003).

- Rebuilds `_ledger_projection.json` under the registry dir (same contract as awakeable_probe_utils).
- `--emit-month YYYY-MM` writes non-destructive `{YYYY-MM}.compact_summary.json` from that month's jsonl only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO = Path(__file__).resolve().parent.parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:
    pass

from scripts.governance.awakeable_probe_utils import (
    DEFAULT_REGISTRY_DIR,
    LEDGER_PROJECTION_NAME,
    LEDGER_PROJECTION_SCHEMA_V1,
    iter_jsonl,
    max_source_jsonl_mtime_ns,
    scan_registry_state_from_jsonl,
    write_ledger_projection,
)

MONTH_COMPACT_SCHEMA = "review_awakeable_ledger_month_compact.v1"


def scan_single_month_file(path: Path) -> Dict[str, Dict[str, Any]]:
    """Latest line per review_task_id considering only this jsonl file (audit slice)."""
    latest: Dict[str, Dict[str, Any]] = {}
    for obj in iter_jsonl(path):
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


def emit_month_compact_summary(registry_dir: Path, ym: str) -> Optional[Path]:
    ym = str(ym or "").strip()
    if len(ym) != 7 or ym[4] != "-":
        raise ValueError("ym must be YYYY-MM")
    src = registry_dir / f"{ym}.jsonl"
    if not src.is_file():
        return None
    latest = scan_single_month_file(src)
    out = registry_dir / f"{ym}.compact_summary.json"
    try:
        src_mtime = src.stat().st_mtime_ns
    except OSError:
        src_mtime = 0
    payload = {
        "schema": MONTH_COMPACT_SCHEMA,
        "source_jsonl": src.name,
        "source_mtime_ns": src_mtime,
        "latest_by_rid": latest,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def verify_projection(registry_dir: Path) -> int:
    """Exit 0 if `_ledger_projection.json` latest_by_rid matches a fresh full scan."""
    root = Path(registry_dir)
    path = root / LEDGER_PROJECTION_NAME
    if not path.is_file():
        print("[verify] missing projection file")
        return 2
    try:
        proj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print("[verify] unreadable projection")
        return 2
    if str(proj.get("schema") or "") != LEDGER_PROJECTION_SCHEMA_V1:
        print("[verify] bad schema")
        return 2
    raw = proj.get("latest_by_rid")
    if not isinstance(raw, dict):
        print("[verify] missing latest_by_rid")
        return 2
    cached = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
    fresh = scan_registry_state_from_jsonl(root)
    if set(cached.keys()) != set(fresh.keys()):
        diff: List[str] = sorted(set(cached.keys()) ^ set(fresh.keys()))
        print("[verify] mismatch latest keys", diff[:20])
        return 1
    for rid in fresh:
        if json.dumps(cached[rid], sort_keys=True) != json.dumps(fresh[rid], sort_keys=True):
            print("[verify] mismatch object", rid)
            return 1
    print("[verify] ok")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--registry-dir", default=str(DEFAULT_REGISTRY_DIR))
    p.add_argument("--emit-month", default="", help="YYYY-MM: write {ym}.compact_summary.json")
    p.add_argument("--verify", action="store_true", help="Check on-disk projection matches full scan")
    args = p.parse_args(argv)
    root = Path(args.registry_dir)

    if args.verify:
        return verify_projection(root)

    if args.emit_month:
        out = emit_month_compact_summary(root, args.emit_month)
        if out is None:
            print(f"[emit-month] missing {args.emit_month}.jsonl under {root}")
            return 2
        print(f"[emit-month] wrote {out}")
        return 0

    latest = scan_registry_state_from_jsonl(root)
    write_ledger_projection(root, latest)
    print(f"[rebuild] projection written · rids={len(latest)} · max_mtime_ns={max_source_jsonl_mtime_ns(root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
