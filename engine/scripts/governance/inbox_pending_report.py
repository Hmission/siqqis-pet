#!/usr/bin/env python3
"""
Wave 68 · 68-8 起步：收件箱待处理条数与标题摘要（只读）。

用法:
  python scripts/governance/inbox_pending_report.py
  python scripts/governance/inbox_pending_report.py --json
  python scripts/governance/inbox_pending_report.py --ci --max 5   # 超过 max 则 exit 1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from scripts.agent.agent_inbox_utils import count_trigger_pending, read_pending  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--json", action="store_true")
    p.add_argument("--ci", action="store_true", help="与 --max 联用：超限 exit 1")
    p.add_argument("--max", type=int, default=0, help=">0 时 --ci 下 pending 超过则失败")
    args = p.parse_args()

    msgs = read_pending()
    n = len(msgs)
    n_total = n + count_trigger_pending()
    brief = [{"title": m.get("title"), "priority": m.get("priority"), "file": m.get("_file")} for m in msgs[:15]]

    if args.json:
        print(
            json.dumps(
                {"pending_dir": n, "pending_total_with_triggers": n_total, "sample": brief},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"inbox_pending_dir={n} inbox_pending_total={n_total} (incl. legacy *_trigger.json)")
        for b in brief:
            print(f"  - [{b.get('priority','?')}] {b.get('title','?')} ({b.get('file')})")

    if args.ci and args.max > 0 and n_total > args.max:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
