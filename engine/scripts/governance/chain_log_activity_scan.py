#!/usr/bin/env python3
"""
Wave 68 · 68-5 辅助：扫描 chain_logs 中 route/return 活动（只读，不改质检 JSON）。

用于评估「是否有足够结构化证据」再决定是否做批量回放；默认不调用 thinking_chain_audit。

用法:
  python scripts/governance/chain_log_activity_scan.py
  python scripts/governance/chain_log_activity_scan.py --days 7 --json
  python scripts/governance/chain_log_activity_scan.py --days 7 --json --parse-json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
CHAIN = BASE / "data" / "chain_logs"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14, help="只统计 mtime 在此天数内的 .jsonl")
    ap.add_argument("--json", action="store_true")
    ap.add_argument(
        "--parse-json",
        action="store_true",
        help="对每行做 JSON 解析并聚类 phase/status/recommended_chain/agent_id（Wave70-T4c）",
    )
    ap.add_argument(
        "--no-exclude-noise",
        action="store_true",
        help="不过滤 phase=interrupted / status=force_returned",
    )
    ap.add_argument("--top-n", type=int, default=15, help="各维度 Top-N")
    args = ap.parse_args()

    if not CHAIN.exists():
        print("no chain_logs dir", file=sys.stderr)
        return 0

    cutoff = time.time() - max(args.days, 1) * 86400
    files = [f for f in CHAIN.glob("*.jsonl") if f.stat().st_mtime >= cutoff]
    route_hits = 0
    return_hits = 0
    lines_scanned = 0
    for fp in files:
        try:
            raw = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            lines_scanned += 1
            if '"route"' in line or "'route'" in line:
                route_hits += 1
            if '"return"' in line or "'return'" in line:
                return_hits += 1

    out: dict = {
        "chain_log_files_recent": len(files),
        "lines_scanned": lines_scanned,
        "lines_substring_route": route_hits,
        "lines_substring_return": return_hits,
        "days": args.days,
    }
    if args.parse_json:
        from scripts.governance.chain_log_json_rollup import rollup_chain_logs

        out["parsed_rollup"] = rollup_chain_logs(
            BASE,
            args.days,
            exclude_noise=not args.no_exclude_noise,
            top_n=max(1, min(args.top_n, 50)),
        )
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(
            f"recent_files={len(files)} lines={lines_scanned} "
            f"route_mentions={route_hits} return_mentions={return_hits} (days={args.days})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
