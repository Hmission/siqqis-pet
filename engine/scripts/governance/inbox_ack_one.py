#!/usr/bin/env python3
"""
单条收件箱 ack（68-8 辅助）。须显式传入文件名，避免误批量。

用法:
  python scripts/governance/inbox_ack_one.py --file 20260329_xxx.json --reason "已读归档"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from scripts.agent.agent_inbox_utils import ack_message  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, help="pending 目录下文件名，如 20260329_xxx.json")
    ap.add_argument("--reason", default="wave68 manual ack")
    args = ap.parse_args()

    ok = ack_message(args.file, reason=args.reason)
    if ok:
        print(f"[ok] acked {args.file}")
        return 0
    print(f"[fail] not found or failed: {args.file}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
