"""
门禁 JSON 附加演化域字段：待审批规则提案、谱系、自动队列（零 LLM）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
AUTO_QUEUE = PROJECT_ROOT / "data" / "governance" / "auto_rule_proposal_queue.jsonl"


def _tail_pending_auto_queue(limit: int = 8) -> list[dict[str, Any]]:
    if not AUTO_QUEUE.exists():
        return []
    lines = [ln.strip() for ln in AUTO_QUEUE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    out = []
    for ln in reversed(lines[-80:]):
        try:
            o = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if o.get("status") == "pending":
            out.append(
                {
                    "kind": o.get("kind"),
                    "observed_count": o.get("observed_count"),
                    "ts": o.get("ts"),
                    "hint": o.get("hint"),
                }
            )
        if len(out) >= limit:
            break
    return out


def enrich_gate_evolution_fields(output: dict[str, Any]) -> dict[str, Any]:
    """合并 pending_proposals / lineage_pending / auto_queue_pending。"""
    out = dict(output)
    pending_rules: list[dict[str, Any]] = []
    try:
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()
        pending_rules = svc.get_proposals(status="pending", limit=20)
    except Exception:
        pass
    lineage_brief: list[dict[str, Any]] = []
    try:
        from scripts.agent.evolution_lineage import list_pending_lineage_brief

        lineage_brief = list_pending_lineage_brief(limit=10)
    except Exception:
        pass
    out["pending_proposals"] = {
        "rules_engine_count": len(pending_rules),
        "rules_engine": [
            {
                "id": r.get("id", ""),
                "file_path": r.get("file_path", ""),
                "status": r.get("status", ""),
            }
            for r in pending_rules[:15]
        ],
        "lineage_pending": lineage_brief,
        "auto_queue_pending": _tail_pending_auto_queue(),
    }
    if lineage_brief or pending_rules or _tail_pending_auto_queue(1):
        out["evolution_hint"] = (
            "存在待审批演化项：rules / lineage / auto_queue，见 pending_proposals；"
            "批准规则提案请走 proposal_workflow apply。"
        )
    return out
