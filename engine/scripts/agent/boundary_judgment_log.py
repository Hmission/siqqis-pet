"""
边界裁量日志 — 供专工在关键路由/归属判断时显式落盘（可选）。

默认由 session_evolve_step 从 chain_logs 启发式扫描；
也可在运行时调用 append_boundary_signal。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
BOUNDARY_LOG = PROJECT_ROOT / "data" / "governance" / "boundary_judgments.jsonl"


def append_boundary_signal(
    kind: str,
    *,
    trace_id: str | None = None,
    agent_id: str | None = None,
    rationale: str = "",
    extra: dict[str, Any] | None = None,
) -> None:
    rec = {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "kind": kind,
        "trace_id": trace_id,
        "agent_id": agent_id,
        "rationale": (rationale or "")[:500],
        "source": "boundary_judgment_log",
    }
    if extra:
        rec["extra"] = extra
    BOUNDARY_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(BOUNDARY_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
