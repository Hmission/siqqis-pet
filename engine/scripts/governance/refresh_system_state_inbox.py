#!/usr/bin/env python3
"""
一次性将 system_state.json 的 pending_count 与 count_inbox_pending_total() 对齐（无需等 daemon 周期）。

用法:
  python scripts/governance/refresh_system_state_inbox.py

修改约束:
- 复用 agent_inbox_utils 的双根读写契约，不再直接写单一本地文件
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
STATE = BASE / "data" / "agent_inbox" / "system_state.json"

if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


def main() -> int:
    from scripts.agent.agent_inbox_utils import count_inbox_pending_total, read_system_state_newest, write_system_state

    state = read_system_state_newest()
    if not state:
        print(f"[skip] no system_state found near: {STATE}")
        return 0
    n = count_inbox_pending_total()
    state["pending_count"] = n
    state["last_manual_inbox_refresh"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    write_system_state(state)
    print(json.dumps({"ok": True, "pending_count": n, "state": str(STATE)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
