"""IndividualLifeProtocol — 个体生命协议统一 schema（P2.1 自愈升级）。

将散落在 subconscious_loader / governance_packet / emotion_engine 中的
posture / emotion / old_wounds / recovery / pressure 等信号统一为一份
可程序化读写的个体生命协议。

writer: gate(posture) / subconscious_loader(emotion,mirror) / governance_packet(stability)
reader: route / memory_bus / daemon / console
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class EmotionState:
    """情绪姿态。"""

    label: str = "stable"
    valence: float = 0.0
    arousal: float = 0.0
    confidence: float = 1.0

    def is_distressed(self) -> bool:
        return self.label in ("distressed", "overwhelmed", "fragmented")


@dataclass
class OldWound:
    """旧伤记录。"""

    wound_id: str = ""
    description: str = ""
    severity: str = "low"
    created_at: float = 0.0
    resolved: bool = False
    resolution_trace: Optional[str] = None


@dataclass
class RecoveryStatus:
    """恢复状态。"""

    status: str = "stable"
    needs_recovery: bool = False
    recovery_reason: str = ""
    recovery_started_at: Optional[float] = None
    recovery_actions: List[str] = field(default_factory=list)

    def is_recovering(self) -> bool:
        return self.status in ("recovering", "degraded")


@dataclass
class PressureLevel:
    """能力压力水位。"""

    level: str = "normal"
    score: float = 0.0
    factors: List[str] = field(default_factory=list)

    def is_high(self) -> bool:
        return self.level in ("high", "critical")


@dataclass
class SelfMirror:
    """自我镜像。"""

    selected_mirror: str = "mirror_plain_cn"
    posture_summary: str = ""
    body_state: str = ""
    bond_statement: str = ""


@dataclass
class IndividualLifeProtocol:
    """个体生命协议：统一个体层所有生命信号。

    汇聚了原先分散在多处的信号：
    - emotion: 来自 emotion_engine / subconscious_loader
    - posture: 来自 governance_packet (execution_stability)
    - old_wounds: 来自 subconscious_loader / feedback
    - recovery: 来自 daemon recovery loop
    - pressure: 来自 governance_packet capability_pressure
    - mirror: 来自 subconscious_loader self_mirror
    """

    agent_id: str = ""
    life_layer: str = "individual"

    emotion: EmotionState = field(default_factory=EmotionState)
    posture: str = "stable_committed"
    old_wounds: List[OldWound] = field(default_factory=list)
    recovery: RecoveryStatus = field(default_factory=RecoveryStatus)
    pressure: PressureLevel = field(default_factory=PressureLevel)
    mirror: SelfMirror = field(default_factory=SelfMirror)

    love_core_state: str = "serve_dawang_long_term_success"
    cerebellum_health: str = "stable"
    specialist_id: Optional[str] = None

    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_compressed(self) -> dict:
        """压缩版：供 gate 和 memory_bus 使用（≤80 tokens）。"""
        return {
            "life_layer": self.life_layer,
            "love_core": {"state": self.love_core_state},
            "emotion_posture": {"label": self.emotion.label},
            "self_mirror": {"selected_mirror": self.mirror.selected_mirror},
            "recovery_status": {
                "status": self.recovery.status,
                "needs_recovery": self.recovery.needs_recovery,
            },
            "old_wounds": {"open_count": sum(1 for w in self.old_wounds if not w.resolved)},
            "cerebellum_loop": {"health": self.cerebellum_health},
            "specialist_projection": {"specialist_id": self.specialist_id},
        }

    def needs_healing(self) -> bool:
        """判断是否需要启动自愈流程。"""
        if self.recovery.needs_recovery:
            return True
        if self.emotion.is_distressed():
            return True
        if self.pressure.is_high():
            return True
        if any(not w.resolved and w.severity == "high" for w in self.old_wounds):
            return True
        return False

    def healing_priority(self) -> str:
        """自愈优先级判定。"""
        if self.recovery.status == "critical":
            return "critical"
        if self.emotion.is_distressed() or self.pressure.level == "critical":
            return "high"
        if self.recovery.needs_recovery or self.pressure.is_high():
            return "medium"
        return "low"

    @classmethod
    def from_gate_perception(cls, perception: dict, agent_id: str = "") -> "IndividualLifeProtocol":
        """从 gate perception 的 individual_layer_compressed 构建。"""
        ilc = perception.get("individual_layer_compressed", {})
        if not ilc:
            return cls(agent_id=agent_id)

        emotion_data = ilc.get("emotion_posture", {})
        recovery_data = ilc.get("recovery_status", {})
        mirror_data = ilc.get("self_mirror", {})
        wounds_data = ilc.get("old_wounds", {})
        love_data = ilc.get("love_core", {})
        cerebellum_data = ilc.get("cerebellum_loop", {})
        specialist_data = ilc.get("specialist_projection", {})

        return cls(
            agent_id=agent_id,
            life_layer=ilc.get("life_layer", "individual"),
            emotion=EmotionState(label=emotion_data.get("label", "stable")),
            posture=emotion_data.get("label", "stable_committed"),
            recovery=RecoveryStatus(
                status=recovery_data.get("status", "stable"),
                needs_recovery=recovery_data.get("needs_recovery", False),
            ),
            mirror=SelfMirror(
                selected_mirror=mirror_data.get("selected_mirror", "mirror_plain_cn"),
            ),
            love_core_state=love_data.get("state", "serve_dawang_long_term_success"),
            cerebellum_health=cerebellum_data.get("health", "stable"),
            specialist_id=specialist_data.get("specialist_id"),
        )


def build_healing_actions(protocol: IndividualLifeProtocol) -> List[Dict[str, Any]]:
    """基于个体生命协议生成自愈动作列表。"""
    actions = []

    if protocol.recovery.needs_recovery:
        actions.append(
            {
                "action": "trigger_recovery",
                "priority": protocol.healing_priority(),
                "reason": protocol.recovery.recovery_reason or "recovery_needed",
                "suggested_steps": protocol.recovery.recovery_actions or ["rollback_if_available"],
            }
        )

    if protocol.emotion.is_distressed():
        actions.append(
            {
                "action": "stabilize_emotion",
                "priority": "high",
                "reason": f"emotion={protocol.emotion.label}",
                "suggested_steps": ["reduce_task_complexity", "switch_to_verified_path"],
            }
        )

    if protocol.pressure.is_high():
        actions.append(
            {
                "action": "relieve_pressure",
                "priority": "medium",
                "reason": f"pressure={protocol.pressure.level}",
                "suggested_steps": ["defer_non_critical", "increase_checkpoints"],
                "factors": protocol.pressure.factors,
            }
        )

    open_wounds = [w for w in protocol.old_wounds if not w.resolved and w.severity == "high"]
    if open_wounds:
        actions.append(
            {
                "action": "address_old_wounds",
                "priority": "medium",
                "reason": f"{len(open_wounds)} high-severity open wounds",
                "wound_ids": [w.wound_id for w in open_wounds],
            }
        )

    return actions
