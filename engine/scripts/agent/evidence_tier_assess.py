"""
Evidence tier assessor for SIQQIS_CORE/OneTake.

Inputs:
- free text + references
- or active snapshot (`--from-active-snapshot`)

Output:
- tier (E0-E3)
- allowed_ambitions
- reason
"""

from __future__ import annotations

__siqqis_core_manifest__ = {
    # 证据分层评估器（E0-E3）· 原账面只活在注入器 TARGET，见 ADR-0377 §11 D20/D21。
    "dimension": "verification",
    "chain": "evidence-ceiling",
    "capabilities": [
        {
            "id": "evidence_tier_assess_agent_script",
            "file": "scripts/agent/evidence_tier_assess.py",
            "type": "script",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/agent/evidence_tier_assess.py",
            },
            "upstream": ["data/session_context/active_snapshot.json"],
            "downstream": [
                "scripts/agent/session_mind_snapshot.py",
                "data/session_context/active_snapshot.json",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "离线 CLI 评估器 · 输入会话快照输出证据档位 E0-E3 · 无 HTTP 面 · 结果经 session_mind_snapshot 落到 active_snapshot 供硅炁读",
            },
            "adr_trace": ["ADR-0377"],
            "notes": "SIQQIS_CORE 证据分层评估器（E0-E3）· 源码自登记收回注入器 TARGET。",
        }
    ],
}


import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_JSON = ROOT / "data" / "session_context" / "active_snapshot.json"

_ALLOWED = {
    "E0": ["plan_package"],
    "E1": ["plan_package", "schematic"],
    "E2": ["schematic", "full"],
    "E3": ["full"],
}


@dataclass
class EvidenceTierResult:
    tier: str
    allowed_ambitions: List[str]
    reason: str
    declared_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier,
            "allowed_ambitions": list(self.allowed_ambitions),
            "reason": self.reason,
            "declared_at": self.declared_at,
        }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _score(text: str, refs: List[str], reproducible: bool) -> tuple[str, str]:
    text_len = len((text or "").strip())
    refs_count = len([r for r in refs if str(r).strip()])
    # objective-ish signals: text richness + references + reproducibility hint
    if text_len < 30 and refs_count == 0:
        return "E0", "输入过短且无可验证引用"
    if refs_count <= 1:
        return "E1", "仅有少量证据引用，仍需补充关键约束"
    if refs_count >= 3 and reproducible:
        return "E3", "引用充分且具备可复现信号"
    return "E2", "证据较完整，可进入 full 候选并要求验证"


def assess(text: str, refs: List[str], reproducible: bool = False) -> EvidenceTierResult:
    tier, reason = _score(text, refs, reproducible)
    return EvidenceTierResult(
        tier=tier,
        allowed_ambitions=_ALLOWED[tier],
        reason=reason,
        declared_at=_now_iso(),
    )


def _extract_from_snapshot(snapshot: Dict[str, Any]) -> tuple[str, List[str], bool]:
    text_parts = [
        snapshot.get("current_focus"),
        *(snapshot.get("decision_mainline") or []),
        *(snapshot.get("open_questions") or []),
    ]
    text = "\n".join([str(x) for x in text_parts if x])
    refs = []
    sources = snapshot.get("sources") or {}
    if isinstance(sources, dict):
        refs.extend([str(v) for v in sources.values() if v])
    reproducible = bool(snapshot.get("starmap_health")) or bool(snapshot.get("coverage_score", 0) >= 1.0)
    return text, refs, reproducible


def main() -> int:
    ap = argparse.ArgumentParser(description="Assess evidence tier")
    ap.add_argument("--text", default="", help="Task text/context")
    ap.add_argument("--refs", nargs="*", default=[], help="Evidence references")
    ap.add_argument("--reproducible", action="store_true", help="Has reproducible evidence")
    ap.add_argument("--from-active-snapshot", action="store_true", help="Read from active_snapshot.json")
    args = ap.parse_args()

    text = args.text
    refs = list(args.refs or [])
    reproducible = bool(args.reproducible)

    if args.from_active_snapshot:
        try:
            snapshot = json.loads(SNAPSHOT_JSON.read_text(encoding="utf-8"))
        except Exception:
            snapshot = {}
        text, refs, reproducible = _extract_from_snapshot(snapshot)

    result = assess(text=text, refs=refs, reproducible=reproducible)
    print(json.dumps(result.to_dict(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
