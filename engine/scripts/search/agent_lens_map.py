"""
Agent-KG Semantic Lens Mapping — 智能体 → 知识图谱语义透镜

每个专工对应一组关系家族过滤 + 权重偏置。
辛势引擎消费 w_ij 权重时按 agent lens 做动态加权。
"""

from __future__ import annotations

from typing import Dict, List, Optional

AgentLens = dict  # {primary, secondary, exclude, weight_bias}

AGENT_LENS_MAP: Dict[str, AgentLens] = {
    # ── 代码域 ──────────────────────────────────────
    "hei-xiong-jing": {
        "primary": ["dependency", "structural", "causal"],
        "secondary": ["validation", "temporal"],
        "exclude": ["training", "identity", "documentation"],
        "weight_bias": {"calls": 2.0, "imports": 1.5, "implements": 1.5},
    },
    "zhuo-mu-niao": {
        "primary": ["validation", "dependency", "temporal"],
        "secondary": ["causal", "governance", "evidence"],
        "exclude": ["training", "activation"],
        "weight_bias": {"tests": 2.0, "verifies": 2.0, "changed_by": 1.5, "conflicts_with": 2.0},
    },
    "qing-she-ya-tou": {
        "primary": ["causal", "dependency", "runtime"],
        "secondary": ["structural", "validation", "governance"],
        "exclude": ["training", "documentation"],
        "weight_bias": {"feeds_into": 2.0, "triggers": 2.0, "impacts": 1.5},
    },
    # ── 前端域 ──────────────────────────────────────
    "hu-mei-ren": {
        "primary": ["structural", "dependency", "embodiment"],
        "secondary": ["semantic", "temporal", "activation"],
        "exclude": ["training", "healing"],
        "weight_bias": {"contains": 2.0, "reuses": 1.5, "imports": 1.5},
    },
    "liu-yi-fei": {
        "primary": ["structural", "dependency", "activation"],
        "secondary": ["embodiment", "routing", "interop"],
        "exclude": ["training", "healing", "governance"],
        "weight_bias": {"contains": 2.0, "reuses": 1.5},
    },
    # ── 文档域 ──────────────────────────────────────
    "lao-gui": {
        "primary": ["semantic", "structural", "temporal"],
        "secondary": ["evidence", "governance", "interop"],
        "exclude": ["healing", "reward_gradient"],
        "weight_bias": {"documents": 2.0, "describes": 2.0, "version_of": 1.5, "section_of": 1.5},
    },
    "hong-yan": {
        "primary": ["temporal", "causal", "activation"],
        "secondary": ["structural", "governance", "routing"],
        "exclude": ["healing", "training"],
        "weight_bias": {"feeds_into": 2.0, "supersedes": 2.0, "serves_task": 2.0},
    },
    # ── 治理域 ──────────────────────────────────────
    "xie-zhi": {
        "primary": ["governance", "validation", "temporal"],
        "secondary": ["evidence", "causal", "healing"],
        "exclude": ["training", "embodiment"],
        "weight_bias": {"governed_by": 2.0, "violates_constraint": 2.0, "validates": 2.0},
    },
    "di-ting": {
        "primary": ["governance", "validation", "runtime"],
        "secondary": ["temporal", "causal", "evidence"],
        "exclude": ["training", "embodiment"],
        "weight_bias": {"validates": 2.0, "requires_human_review": 2.0, "logs_execution": 1.5},
    },
    "self-heal-medic": {
        "primary": ["healing", "runtime", "governance"],
        "secondary": ["validation", "causal", "temporal"],
        "exclude": ["training", "documentation"],
        "weight_bias": {"heals": 2.0, "rolls_back": 2.0, "triggers_alert": 1.5},
    },
    "ye-xiao": {
        "primary": ["governance", "structural", "temporal"],
        "secondary": ["dependency", "healing", "evolution"],
        "exclude": ["training", "embodiment"],
        "weight_bias": {"governed_by": 2.0, "configured_by": 2.0, "changed_by": 1.5},
    },
    # ── 测试域 ──────────────────────────────────────
    "test-falcon": {
        "primary": ["validation", "dependency", "causal"],
        "secondary": ["temporal", "evidence", "runtime"],
        "exclude": ["training", "healing"],
        "weight_bias": {"tests": 2.0, "verifies": 2.0, "triggers": 1.5, "conflicts_with": 2.0},
    },
    # ── 配置域 ──────────────────────────────────────
    "chuan-shan-jia": {
        "primary": ["dependency", "interop", "governance"],
        "secondary": ["structural", "temporal", "activation"],
        "exclude": ["healing", "embodiment"],
        "weight_bias": {"configured_by": 2.0, "maps_to_standard": 2.0, "depends_on": 1.5},
    },
    # ── 元治理域 ────────────────────────────────────
    "kg-governor": {
        "primary": [],  # 空 = 全量（特殊语义）
        "secondary": [],
        "exclude": [],
        "weight_bias": {},
    },
    # ── 兜底域 ──────────────────────────────────────
    "nv-yao": {
        "primary": ["semantic", "causal", "evidence"],
        "secondary": ["dependency", "governance", "structural"],
        "exclude": [],
        "weight_bias": {},
    },
}


def get_lens(agent_id: str) -> Optional[AgentLens]:
    """获取指定 agent 的语义透镜配置。未注册 agent 返回 None。"""
    return AGENT_LENS_MAP.get(agent_id)


def get_effective_families(lens: AgentLens) -> List[str]:
    """返回透镜过滤后的有效关系家族列表（primary + secondary，排除 exclude 的）。"""
    if not lens["primary"]:  # 空 primary = 全量模式 (kg-governor)
        return []
    families = set(lens["primary"]) | set(lens["secondary"])
    families -= set(lens.get("exclude", []))
    return sorted(families)


def get_weight(relation_type: str, lens: AgentLens) -> float:
    """返回某关系类型在当前 lens 下的权重偏置。无偏置返回 1.0。"""
    family = _infer_family(relation_type)
    if family in lens.get("exclude", []):
        return 0.0
    base = 1.0 if family in lens.get("primary", []) else 0.5
    bias = lens.get("weight_bias", {}).get(relation_type, 1.0)
    return base * bias


def _infer_family(relation_type: str) -> str:
    """从关系类型名推断所属家族（基于 RELATION_FAMILIES 的快速映射）。"""
    _MAP = {
        # structural
        "belongs_to": "structural", "contains_page": "structural",
        "has_episode": "structural", "has_evidence": "structural",
        "section_of": "structural",
        # semantic
        "relates": "semantic", "documents": "semantic",
        "documented_by": "semantic", "defines_contract_for": "semantic",
        "describes": "semantic",
        # dependency
        "imports": "dependency", "calls": "dependency",
        "implements": "dependency", "manifest_depends_on": "dependency",
        "facade_delegates_to": "dependency",
        # evidence
        "references_doc": "evidence", "evidence_for": "evidence",
        "supports_candidate": "evidence", "conflicts_with_candidate": "evidence",
        "derived_from": "evidence",
        # temporal
        "supersedes": "temporal", "supersedes_candidate": "temporal",
        "valid_from": "temporal", "valid_until": "temporal",
        "version_of": "temporal", "deprecated_by": "temporal",
        "migrates_to": "temporal", "changed_by": "temporal",
        "created_on": "temporal", "deprecated_on": "temporal",
        "archived_on": "temporal",
        # causal
        "feeds_into": "causal", "triggers": "causal",
        "causes": "causal", "blocks_action_until": "causal",
        "impacts": "causal",
        # governance
        "configured_by": "governance", "requires_human_review": "governance",
        "owned_by": "governance", "governed_by": "governance",
        "requires_consumer": "governance",
        # validation
        "validates": "validation", "verifies": "validation",
        "tests": "validation", "violates_constraint": "validation",
        "conflicts_with": "validation", "verified_by": "validation",
        "refuted_by": "validation", "blocked_by": "validation",
        "blocked_by_preflight": "validation",
        # identity
        "same_as_candidate": "identity", "alias_of_candidate": "identity",
        "duplicate_of_candidate": "identity", "entity_resolution_candidate": "identity",
        # activation
        "activated_by": "activation", "used_by": "activation",
        "serves_task": "activation", "awakens_agent": "activation",
        "reuses": "activation",
        # training
        "trainable_after": "training", "evaluated_by": "training",
        "training_candidate_for": "training", "blocked_from_training": "training",
        # interop
        "maps_to_standard": "interop", "exports_as": "interop",
        "external_uri_for": "interop", "compatible_with": "interop",
        # routing
        "routes_action": "routing", "selects_lens": "routing",
        "hands_off_to": "routing",
        # embodiment
        "feeds_subconscious": "embodiment", "projects_body_signal": "embodiment",
        "compresses_to_snapshot": "embodiment",
        # healing
        "heals": "healing", "rolls_back": "healing",
        "rebuilds_evidence": "healing",
        # evolution
        "evolves_from": "evolution", "distills_rule": "evolution",
        "updates_sop": "evolution",
        # reward_gradient
        "rewards": "reward_gradient", "reinforces": "reward_gradient",
        "penalizes_drift": "reward_gradient",
        # runtime
        "generates_log": "runtime", "receives_signal": "runtime",
        "triggers_alert": "runtime", "logs_execution": "runtime",
        "emits_metric": "runtime", "reflects_health": "runtime",
    }
    return _MAP.get(relation_type, "structural")  # 默认归入 structural
