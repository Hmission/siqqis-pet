"""
流水线终端态 → 组织观测 append-only 事实（二期 Phase A 最小写盘）。

修改前置条件:
- 变更 schema 或路径前同步 docs/platform/SIQQIS_BIONIC_PHASE2_ROADMAP.md

修改约束:
- 仅追加 jsonl，不在此模块写 memory_bus、不改 pipeline 事务语义
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_SIGNAL_PATH = BASE_DIR / "data" / "governance" / "workflow_org_signals.jsonl"


def append_workflow_org_signal(record: dict[str, Any], path: Path | None = None) -> None:
    """向 append-only jsonl 写入一行；目录不存在时创建。"""
    p = path or DEFAULT_SIGNAL_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    line = dict(record)
    line.setdefault("recorded_at", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
