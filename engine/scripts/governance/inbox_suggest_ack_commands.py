#!/usr/bin/env python3
"""
列出待处理收件箱并输出可复制的 ack 命令（68-8），**不自动 ack**。

用法:
  python scripts/governance/inbox_suggest_ack_commands.py
  python scripts/governance/inbox_suggest_ack_commands.py --priority normal
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from scripts.agent.agent_inbox_utils import read_pending  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--priority",
        choices=["normal", "important", "low"],
        help="仅列出该优先级（不传则全部）",
    )
    args = ap.parse_args()

    msgs = read_pending()
    if args.priority:
        msgs = [m for m in msgs if (m.get("priority") or "normal") == args.priority]

    if not msgs:
        print("no pending messages (after filter)")
        return 0

    print("# 逐条确认后执行；仅含 pending/*.json（旧式 *_trigger.json 须手改或单独工具）")
    for m in msgs:
        fn = m.get("_file", "?")
        title = (m.get("title") or "")[:70]
        pr = m.get("priority", "normal")
        print(f"\n# [{pr}] {title}")
        print(f'python scripts/governance/inbox_ack_one.py --file "{fn}" --reason "reviewed"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
