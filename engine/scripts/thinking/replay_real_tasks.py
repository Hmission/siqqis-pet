#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""回放真实任务样本，评估联想脉搏推荐覆盖率。"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.thinking.thinking_framework_pulse import suggest_for_context

SAMPLES_FILE = ROOT / "data" / "thinking_framework" / "replay_samples.json"
REPORT_DIR = ROOT / "out"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def run_replay(samples_path: Path, top_n: int) -> dict:
    payload = json.loads(samples_path.read_text(encoding="utf-8"))
    samples = payload.get("samples", [])
    rows = []
    for item in samples:
        problem = str(item.get("problem", "")).strip()
        expect_top = str(item.get("expect_top", "")).strip()
        got = suggest_for_context(problem, top_n=top_n)
        got_top = got[0]["node_id"] if got else ""
        rows.append(
            {
                "id": item.get("id"),
                "problem": problem,
                "expect_top": expect_top,
                "got_top": got_top,
                "matched": bool(expect_top and got_top == expect_top),
                "suggestions": got,
            }
        )
    total = len(rows)
    matched = sum(1 for r in rows if r["matched"])
    coverage = sum(1 for r in rows if r["got_top"])
    return {
        "generated_at": _now(),
        "samples_total": total,
        "coverage_count": coverage,
        "coverage_rate": round(coverage / total, 3) if total else 0.0,
        "matched_count": matched,
        "matched_rate": round(matched / total, 3) if total else 0.0,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay real task samples for framework suggestion calibration")
    parser.add_argument("--samples", default=str(SAMPLES_FILE))
    parser.add_argument("--top", type=int, default=3)
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()

    report = run_replay(Path(args.samples), top_n=max(1, args.top))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json_out:
        out = Path(args.json_out)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        default_out = REPORT_DIR / "thinking_framework_replay_report.json"
        default_out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
