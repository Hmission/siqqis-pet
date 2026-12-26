"""
Capability policy helpers.

修改前置条件:
- 必读 `docs/platform/SIQQIS_SIQQIS_CAPABILITY_PACK_AND_SYNC_SPEC.md`

修改约束:
- 政策层只做裁剪与禁止，不做越权放行
- 管道工禁止获得代码功能修改相关动作
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

RISK_LEVEL_ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}
PLUMBER_FORBIDDEN_ACTIONS = {
    "modify_code_logic",
    "generate_patch",
    "update_feature_behavior",
    "write_system_logic",
}


def build_policy(
    *, audit_required: bool = True, human_review_required: bool = False, max_calls_per_hour: int = 200
) -> dict[str, Any]:
    return {
        "bind_mode": "exclusive",
        "runtime_scope": "business_only",
        "memory_scope": "onetake_only",
        "audit_required": audit_required,
        "human_review_required": human_review_required,
        "max_calls_per_hour": max_calls_per_hour,
    }


def apply_policy_overrides(pack: dict[str, Any], agent_id: str) -> dict[str, Any]:
    payload = deepcopy(pack)
    metadata = payload["metadata"]
    actions = payload["actions"]

    if agent_id == "plumber":
        metadata["risk_level"] = "L1" if RISK_LEVEL_ORDER.get(metadata["risk_level"], 3) > 1 else metadata["risk_level"]
        for action in actions:
            if action["action"] in PLUMBER_FORBIDDEN_ACTIONS:
                action["allowed"] = False

    return payload
