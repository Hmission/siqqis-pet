#!/usr/bin/env python3
"""
Wave 68 · 68-2：治理遥测周检（多波次开工探针）。

复用 governance_health_check 中「长短链协同」两项检查，供本地/CI 每日或每周跑一次。
默认仅打印结果且 exit 0；`--ci` 在 warn/fail 时 exit 1。

用法:
  python scripts/governance/check_governance_telemetry_weekly.py
  python scripts/governance/check_governance_telemetry_weekly.py --json
  python scripts/governance/check_governance_telemetry_weekly.py --ci
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from scripts.governance.governance_health_check import (  # noqa: E402
    check_governance_telemetry_freshness,
    check_supervision_alerts_stream,
    load_policy,
)


def main() -> int:
    p = argparse.ArgumentParser(description="治理遥测周检（supervision + telemetry freshness）")
    p.add_argument("--json", action="store_true", help="JSON 输出")
    p.add_argument(
        "--ci",
        action="store_true",
        help="telemetry 或 supervision 非 pass 时 exit 1（skip 不计入失败）",
    )
    args = p.parse_args()

    policy = load_policy()
    sup = check_supervision_alerts_stream(policy)
    tel = check_governance_telemetry_freshness(policy)

    checks = [sup, tel]
    if args.json:
        print(json.dumps({"checks": checks}, ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f"[{c.get('status')}] {c.get('check')}: {c.get('message', '')}")

    if args.ci:
        bad = [c for c in checks if c.get("status") in ("warn", "fail", "error")]
        if bad:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
