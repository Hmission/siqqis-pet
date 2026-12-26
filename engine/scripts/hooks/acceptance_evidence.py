"""
终验证据落盘器。

用途：
1. 把“当前还缺哪些终验证据”结构化写入 `data/siqqis_core/acceptance_evidence/`
2. 同步写入 `chain_logs`
3. 投影一行到当天 `session memory`

这样下次复盘时可以直接读取，而不是依赖人工回忆。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.agent.chain_logger import write_entry
from scripts.agent.agent_router_hooks import write_session_memory_from_chain_log

EVIDENCE_DIR = BASE_DIR / "data" / "siqqis_core" / "acceptance_evidence"


def persist_acceptance_evidence(
    trace_id: str,
    agent_id: str,
    doc_id: str,
    overall_status: str,
    summary: str,
    pending_items: list[str],
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """写入终验证据，供下一次复盘直接消费。"""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    payload = {
        "ts": ts,
        "trace_id": trace_id,
        "agent_id": agent_id,
        "doc_id": doc_id,
        "overall_status": overall_status,
        "summary": summary,
        "pending_items": pending_items,
        "evidence": evidence or {},
    }

    target = EVIDENCE_DIR / f"{doc_id.lower()}.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    write_entry(
        trace_id=trace_id,
        agent_id=agent_id,
        agent_name=agent_id,
        status="partial" if pending_items else "success",
        phase="acceptance_review",
        findings=pending_items[:10],
        summary=summary,
        conclusion=overall_status,
        risk="medium" if pending_items else "low",
        files_touched=[str(target.relative_to(BASE_DIR))],
        extra={
            "doc_id": doc_id,
            "evidence_path": str(target.relative_to(BASE_DIR)),
            "pending_count": len(pending_items),
            "evidence_keys": sorted((evidence or {}).keys()),
        },
    )
    write_session_memory_from_chain_log(trace_id)

    return {
        "ok": True,
        "doc_id": doc_id,
        "evidence_path": str(target.relative_to(BASE_DIR)),
        "pending_count": len(pending_items),
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        raise SystemExit("Usage: python scripts/hooks/acceptance_evidence.py '<json>'")

    payload = json.loads(sys.argv[1])
    result = persist_acceptance_evidence(
        trace_id=payload["trace_id"],
        agent_id=payload.get("agent_id", "hei-xiong-jing"),
        doc_id=payload["doc_id"],
        overall_status=payload["overall_status"],
        summary=payload["summary"],
        pending_items=payload.get("pending_items", []),
        evidence=payload.get("evidence", {}),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
