"""组织层生命协议 — 五层生命模型之组织层（感知/裁决/记忆/恢复 四问）。

reader: gate perception / memory_bus / 硅炁 organization-health API
writer: daemon 周期快照（data/king_evolution/organization_layer.json）
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class OrganizationLifeProtocol:
    """组织层压缩视图：专工协作与路由履历。"""

    life_layer: str = "organization"
    specialist_states: Dict[str, Any] = field(default_factory=dict)
    handoff_log: List[Dict[str, Any]] = field(default_factory=list)
    route_decision: str = ""
    collaboration_chain: List[str] = field(default_factory=list)
    chain_logs_summary: Dict[str, Any] = field(default_factory=dict)
    session_memory_coverage: Dict[str, Any] = field(default_factory=dict)
    retro_state: str = ""
    spot_check_verdict: str = ""
    training_writeback: str = ""

    def to_compressed(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_snapshot(cls, data: Optional[Dict[str, Any]]) -> "OrganizationLifeProtocol":
        d = dict(data or {})
        return cls(
            life_layer=str(d.get("life_layer") or "organization"),
            specialist_states=dict(d.get("specialist_states") or {}),
            handoff_log=list(d.get("handoff_log") or []),
            route_decision=str(d.get("route_decision") or ""),
            collaboration_chain=list(d.get("collaboration_chain") or []),
            chain_logs_summary=dict(d.get("chain_logs_summary") or {}),
            session_memory_coverage=dict(d.get("session_memory_coverage") or {}),
            retro_state=str(d.get("retro_state") or ""),
            spot_check_verdict=str(d.get("spot_check_verdict") or ""),
            training_writeback=str(d.get("training_writeback") or ""),
        )
