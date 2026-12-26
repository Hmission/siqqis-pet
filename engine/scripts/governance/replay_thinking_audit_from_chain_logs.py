#!/usr/bin/env python3
"""
Wave 68 · 68-5：从 chain_logs 每条志的**最后一行**构造最小 return ctx，调用 thinking_chain_audit_hook，刷新 thinking_quality.last_updated。

默认 **dry-run**；须显式 **--apply** 才写入。每文件最多处理 1 次（取 mtime 最近的若干文件）。

用法:
  python scripts/governance/replay_thinking_audit_from_chain_logs.py --dry-run --limit 5
  python scripts/governance/replay_thinking_audit_from_chain_logs.py --apply --limit 3 --days 14
  python scripts/governance/replay_thinking_audit_from_chain_logs.py --apply --limit 2 --with-cursor-monitor

红线:
- 不伪造 trace_id；duration 封顶避免 D6 被异常长跑拉爆
- source=governance → D1/D5 按钩子既有豁免/满分路径
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
CHAIN = BASE / "data" / "chain_logs"
# 回放场景封顶，避免把 D6 拉成「相对历史均值倍数」告警主导分
DURATION_CAP_S = 600.0

if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


def _build_ctx(row: dict) -> dict:
    tid = str(row.get("trace_id") or Path(row.get("_file", "")).stem or "unknown")
    aid = str(row.get("agent_id") or "unknown")
    raw_d = float(row.get("duration_s") or 0)
    dur = min(max(raw_d, 0.0), DURATION_CAP_S)
    phase = row.get("phase") or "unknown"
    st = row.get("status") or "unknown"
    return {
        "trace_id": tid,
        "agent_id": aid,
        "duration": dur,
        "source": "governance",
        "status": st,
        "trace": {
            "auto_generated": True,
            "phase": phase,
            "findings": [{"kind": "chain_log_tail_replay", "chain_status": st}],
            "decisions": [],
            "errors": [],
        },
        "hook_results": {},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--limit", type=int, default=10, help="最多处理多少个 jsonl 文件")
    ap.add_argument("--apply", action="store_true", help="实际调用 thinking_chain_audit_hook")
    ap.add_argument("--dry-run", action="store_true", help="仅打印（默认若未给 --apply 则等同 dry-run）")
    ap.add_argument(
        "--with-cursor-monitor",
        action="store_true",
        help="在 --apply 时同步调用 cursor_monitor_hook，刷新 cursor_health.last_updated",
    )
    args = ap.parse_args()

    dry = args.dry_run or not args.apply
    if not CHAIN.exists():
        print("no chain_logs")
        return 0

    cutoff = time.time() - max(args.days, 1) * 86400
    files = [f for f in CHAIN.glob("*.jsonl") if f.stat().st_mtime >= cutoff]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    files = files[: max(args.limit, 0)]

    from scripts.hooks.thinking_chain_audit import thinking_chain_audit_hook

    done = 0
    for fp in files:
        try:
            lines = [ln.strip() for ln in fp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        except OSError:
            continue
        if not lines:
            continue
        try:
            row = json.loads(lines[-1])
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict) or not row.get("trace_id"):
            continue
        row["_file"] = fp.name
        ctx = _build_ctx(row)
        if dry:
            print(f"[dry-run] {fp.name} trace_id={ctx['trace_id']} agent={ctx['agent_id']} status={ctx['status']}")
            done += 1
            continue
        out = thinking_chain_audit_hook(ctx)
        print(f"[apply] {fp.name} -> {out}")
        if args.with_cursor_monitor:
            from scripts.hooks.cursor_monitor import cursor_monitor_hook

            cm = cursor_monitor_hook(ctx)
            print(f"    cursor_monitor -> {cm}")
        done += 1

    print(f"processed_files={done} dry_run={dry}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
