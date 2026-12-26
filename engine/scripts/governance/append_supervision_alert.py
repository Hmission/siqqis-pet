#!/usr/bin/env python3
"""
向 data/governance/supervision_alerts.jsonl 追加一行 JSON（獬豸 / S6 督查落盘）。

用法:
  python scripts/governance/append_supervision_alert.py \\
    --title "示例" --severity warn --dimension organizational \\
    --evidence_ref "trace:abc123" --owner ye-xiao

字段约定见 docs/platform/schemas/SUPERVISION_ALERTS_STREAM.md
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
TARGET = BASE / "data" / "governance" / "supervision_alerts.jsonl"

SEVERITIES = frozenset(["info", "warn", "critical"])
DIMENSIONS = frozenset(["political", "ideological", "organizational", "conduct", "seven_domain"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--severity", required=True, choices=sorted(SEVERITIES))
    ap.add_argument("--dimension", required=True, choices=sorted(DIMENSIONS))
    ap.add_argument("--evidence_ref", required=True)
    ap.add_argument("--owner", default="", help="suggested_owner 专工 ID")
    args = ap.parse_args()

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if not TARGET.exists():
        TARGET.write_text("", encoding="utf-8")

    row = {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "severity": args.severity,
        "dimension": args.dimension,
        "title": args.title,
        "evidence_ref": args.evidence_ref,
    }
    if args.owner:
        row["suggested_owner"] = args.owner

    line = json.dumps(row, ensure_ascii=False) + "\n"
    with TARGET.open("a", encoding="utf-8") as fh:
        fh.write(line)
    print(f"[ok] appended -> {_display(TARGET)}")
    return 0


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(BASE)).replace("\\", "/")
    except ValueError:
        return str(path)


if __name__ == "__main__":
    raise SystemExit(main())
