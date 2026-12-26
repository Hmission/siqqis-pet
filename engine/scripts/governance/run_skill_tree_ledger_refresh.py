#!/usr/bin/env python3
"""
本地或定时任务：全量 capability 扫描 → skill_tree_scores → weekly_skill_tree_hints 落盘。

用法:
  python scripts/governance/run_skill_tree_ledger_refresh.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent


def main() -> int:
    py = sys.executable
    subprocess.check_call([py, str(BASE / "scripts/agent/capability_scanner.py"), "--full"], cwd=BASE)
    subprocess.check_call([py, str(BASE / "scripts/agent/skill_tree_scan.py")], cwd=BASE)
    subprocess.check_call(
        [py, str(BASE / "scripts/governance/weekly_skill_tree_hints.py"), "--write", "--days", "14"],
        cwd=BASE,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
