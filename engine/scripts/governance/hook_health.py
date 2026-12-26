#!/usr/bin/env python
"""W2b 钩子健康读数：决策日志 + 逃生审计 + SLO（只读、非阻断）。

SLO 状态：OK / BREACH / UNKNOWN（数据不足或配置缺失）。
--fail-on-breach 仅在 BREACH 时 exit 1，便于外部告警/定时任务消费。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.governance.hook_decision_log import (  # noqa: E402
    DEFAULT_LOG,
    _ts_epoch,
    read_log,
    summarize,
)
from scripts.governance.escape_marker import audit_markers  # noqa: E402

try:
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_ESCAPE_LOG = ROOT / "data" / "_governance" / "escape_audit.jsonl"
DEFAULT_SLO_CONFIG = ROOT / "config" / "hook_slo.json"
DEFAULT_REPORT = ROOT / "data" / "governance" / "hook_health.json"


def _count_escapes(path: Path, days: int) -> dict:
    counts = {"total": 0, "by_guard": {}, "by_channel": {}}
    if not path.is_file():
        return counts
    cutoff = time.time() - max(0, days) * 86400 if days and days > 0 else None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return counts
    by_guard = {}
    by_channel = {}
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        ep = _ts_epoch(row.get("ts"))
        if cutoff is not None and ep is not None and ep < cutoff:
            continue
        counts["total"] += 1
        guard = str(row.get("guard") or "unknown")
        channel = str(row.get("channel") or "unknown")
        by_guard[guard] = by_guard.get(guard, 0) + 1
        by_channel[channel] = by_channel.get(channel, 0) + 1
    counts["by_guard"] = by_guard
    counts["by_channel"] = by_channel
    return counts


def _load_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def evaluate_slo(summary: dict, cfg: dict) -> dict:
    thresholds = dict((cfg.get("thresholds") or {})) if cfg else {}
    if not thresholds:
        return {"status": "UNKNOWN", "ok": False, "breaches": [],
                "notes": ["slo_config_missing"], "thresholds": {}}
    total = int(summary.get("total") or 0)
    min_decisions = int(thresholds.get("min_decisions", 1) or 1)
    if total < min_decisions:
        return {"status": "UNKNOWN", "ok": False, "breaches": [],
                "notes": ["insufficient_data"], "thresholds": thresholds}
    breaches = []
    deny = int(summary.get("deny") or 0)
    deny_rate = (deny / total * 100.0) if total else 0.0
    deny_max = float(thresholds.get("deny_rate_max_pct", 100.0))
    if deny_rate > deny_max:
        breaches.append({"metric": "deny_rate_pct", "value": round(deny_rate, 2), "max": deny_max})
    escapes = int((summary.get("escapes") or {}).get("total") or 0)
    escape_max = int(thresholds.get("escape_total_max", 0) or 0)
    if escapes > escape_max:
        breaches.append({"metric": "escape_total", "value": escapes, "max": escape_max})
    unknown = int(summary.get("unknown_identity") or 0)
    unknown_max = int(thresholds.get("unknown_identity_max", 0) or 0)
    if unknown > unknown_max:
        breaches.append({"metric": "unknown_identity", "value": unknown, "max": unknown_max})
    status = "BREACH" if breaches else "OK"
    return {"status": status, "ok": status == "OK", "breaches": breaches,
            "notes": [], "thresholds": thresholds}


def main() -> int:
    ap = argparse.ArgumentParser(description="钩子健康读数 + SLO")
    ap.add_argument("--decision-log", default=str(DEFAULT_LOG))
    ap.add_argument("--escape-log", default=str(DEFAULT_ESCAPE_LOG))
    ap.add_argument("--slo-config", default=str(DEFAULT_SLO_CONFIG))
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--fail-on-breach", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    summary = summarize(read_log(args.decision_log, include_backups=True), days=args.days)
    summary["escapes"] = _count_escapes(Path(args.escape_log), args.days)
    summary["markers"] = audit_markers()
    slo = evaluate_slo(summary, _load_json(Path(args.slo_config)))
    summary["slo"] = slo

    if args.write:
        try:
            report = {
                "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "window_days": args.days,
                "summary": {k: v for k, v in summary.items() if k != "slo"},
                "slo": slo,
            }
            path = Path(args.report)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except Exception as exc:
            print(f"[hook-health] report write failed (non-blocking): {exc}", file=sys.stderr)

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"[hook-health] last {args.days}d decisions={summary['total']} "
            f"allow={summary['allow']} deny={summary['deny']} warn={summary['warn']} "
            f"unknown_identity={summary['unknown_identity']}"
        )
        if summary["top_deny_reasons"]:
            print("  top deny: " + ", ".join(
                f"{item['reason']}({item['count']})" for item in summary["top_deny_reasons"]))
        print(f"  escapes={summary['escapes']['total']} "
              f"by_channel={summary['escapes']['by_channel']}")
        markers = summary["markers"]
        print(f"  markers: managed={markers['managed']} legacy={markers['legacy']} "
              f"expired={markers['expired']} untrusted={markers['untrusted']}")
        print(f"  slo={slo['status']} breaches={slo['breaches']} notes={slo['notes']}")
    if args.fail_on_breach and slo["status"] == "BREACH":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())