#!/usr/bin/env python
"""ADR-0412 D6：链完整性验证报告 → data/governance/chain_verify.json。

数据源：
- `chain_logger.verify_all_chains`：按 trace 文件验内部哈希链；
- `governance_health_chain_checks.check_chain_continuity`：全局链（seq/incident/foreign）。

用法：
    python scripts/governance/chain_verify.py [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

OUTPUT = BASE_DIR / "data" / "governance" / "chain_verify.json"


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def build_report() -> dict:
    from scripts.agent.chain_logger import verify_all_chains
    from scripts.governance.governance_health_chain_checks import check_chain_continuity

    continuity = check_chain_continuity({})
    trace_verify = verify_all_chains(sample_limit=1000, timeout=60)
    healthy = (
        continuity.get("actionable_breaks", 1) == 0
        and trace_verify.get("broken", 1) == 0
        and not trace_verify.get("truncated", False)
    )
    return {
        "schema": "chain_verify.v1",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "healthy": healthy,
        "status": "pass" if healthy else "warn",
        "continuity": {
            key: continuity.get(key)
            for key in (
                "status",
                "actionable_breaks",
                "total_entries",
                "sampled_files",
                "break_buckets",
                "foreign_files",
            )
        },
        "trace_verify": {
            key: trace_verify.get(key)
            for key in (
                "total_traces",
                "sampled",
                "verified",
                "legacy",
                "broken",
                "total_blocks",
                "cip_blocks",
                "cip_coverage_pct",
                "valid_hashes",
                "broken_hashes",
                "integrity",
                "truncated",
            )
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="链完整性验证报告（ADR-0412 D6）")
    parser.add_argument("--json", action="store_true", default=False, help="输出 JSON 到 stdout")
    args = parser.parse_args()

    report = build_report()
    _atomic_write_json(OUTPUT, report)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(
        f"[chain-verify] {report['status']} healthy={report['healthy']} "
        f"actionable={report['continuity']['actionable_breaks']} "
        f"entries={report['continuity']['total_entries']} "
        f"broken={report['trace_verify']['broken']} "
        f"foreign={len(report['continuity']['foreign_files'] or [])}"
    )
    print(f"  artifact: {OUTPUT.relative_to(BASE_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())