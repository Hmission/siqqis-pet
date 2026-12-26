"""
SIQQIS_CORE capability pack schema.

修改前置条件:
- 必读 `docs/platform/SIQQIS_SIQQIS_ONE_WAY_ENABLEMENT_ARCHITECTURE.md`
- 必读 `docs/platform/SIQQIS_SIQQIS_CAPABILITY_PACK_AND_SYNC_SPEC.md`

修改约束:
- 只定义 SIQQIS_CORE->OneTake 的能力产物，不引入业务侧依赖
- 风险等级仅允许 L0/L1/L2/L3
- 业务专工不得通过 schema 获得越权动作
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "domain": "capability_enablement",
    "capabilities": [
        {
            "id": "capability_pack_schema",
            "type": "schema",
            "tier": "core",
            "health_probe": "CapabilityPack.validate",
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": (
                    "SIQQIS_CORE→OneTake 能力包静态 Schema · 校验层 CapabilityPack.validate · 无 HTTP。"
                    "通过 manifest 登记后由星图对齐与硅炁「能力总览」间接覆盖。"
                    "SOP §八 C8 元元治理铁律已覆盖。"
                ),
            },
            "upstream": ["docs/platform/SIQQIS_SIQQIS_CAPABILITY_PACK_AND_SYNC_SPEC.md"],
            "downstream": ["capability_pack_compiler", "capability_exporter"],
        }
    ],
}

RISK_LEVELS = ("L0", "L1", "L2", "L3")


class CapabilityPackError(ValueError):
    """Raised when capability pack payload is invalid."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(slots=True)
class CapabilityPack:
    payload: dict[str, Any]

    def __post_init__(self) -> None:
        self.payload = deepcopy(self.payload)
        self.validate()

    @property
    def metadata(self) -> dict[str, Any]:
        return self.payload["metadata"]

    @property
    def contract(self) -> dict[str, Any]:
        return self.payload["contract"]

    @property
    def actions(self) -> list[dict[str, Any]]:
        return self.payload["actions"]

    @property
    def policy(self) -> dict[str, Any]:
        return self.payload["policy"]

    @property
    def signature(self) -> dict[str, Any]:
        return self.payload.get("signature", {})

    def to_dict(self) -> dict[str, Any]:
        return deepcopy(self.payload)

    def with_signature(self, signature: dict[str, Any]) -> "CapabilityPack":
        clone = self.to_dict()
        clone["signature"] = deepcopy(signature)
        return CapabilityPack(clone)

    def unsigned_dict(self) -> dict[str, Any]:
        clone = self.to_dict()
        clone.pop("signature", None)
        return clone

    def canonical_unsigned_json(self) -> str:
        return canonical_json(self.unsigned_dict())

    def validate(self) -> None:
        top_level = {"metadata", "contract", "actions", "prompts", "examples", "policy"}
        missing = [key for key in top_level if key not in self.payload]
        if missing:
            raise CapabilityPackError(f"缺少顶层字段: {missing}")

        self._validate_metadata()
        self._validate_contract()
        self._validate_actions()
        self._validate_prompts()
        self._validate_examples()
        self._validate_policy()

    def _validate_metadata(self) -> None:
        metadata = self.payload["metadata"]
        required = {
            "capability_id",
            "name",
            "source_domain",
            "target_domain",
            "target_agent_ids",
            "category",
            "risk_level",
            "version",
            "created_at",
            "expires_at",
            "status",
        }
        missing = [key for key in required if key not in metadata]
        if missing:
            raise CapabilityPackError(f"metadata 缺少字段: {missing}")

        if metadata["source_domain"] != "SIQQIS_CORE":
            raise CapabilityPackError("source_domain 必须为 SIQQIS_CORE")
        if metadata["target_domain"] != "OneTake":
            raise CapabilityPackError("target_domain 必须为 OneTake")
        if metadata["risk_level"] not in RISK_LEVELS:
            raise CapabilityPackError("risk_level 非法")
        if not metadata["target_agent_ids"]:
            raise CapabilityPackError("target_agent_ids 不能为空")
        if metadata["status"] not in {"draft", "active", "deprecated", "revoked"}:
            raise CapabilityPackError("status 非法")

    def _validate_contract(self) -> None:
        contract = self.payload["contract"]
        if "inputs" not in contract or "outputs" not in contract:
            raise CapabilityPackError("contract 必须包含 inputs 与 outputs")

    def _validate_actions(self) -> None:
        actions = self.payload["actions"]
        if not isinstance(actions, list) or not actions:
            raise CapabilityPackError("actions 必须为非空列表")
        for action in actions:
            if "action" not in action or "allowed" not in action:
                raise CapabilityPackError("action 条目缺少 action/allowed")

    def _validate_prompts(self) -> None:
        prompts = self.payload["prompts"]
        if "system_summary" not in prompts:
            raise CapabilityPackError("prompts 缺少 system_summary")

    def _validate_examples(self) -> None:
        if not isinstance(self.payload["examples"], list):
            raise CapabilityPackError("examples 必须为列表")

    def _validate_policy(self) -> None:
        policy = self.payload["policy"]
        required = {"bind_mode", "runtime_scope", "memory_scope", "audit_required", "human_review_required"}
        missing = [key for key in required if key not in policy]
        if missing:
            raise CapabilityPackError(f"policy 缺少字段: {missing}")
        if policy["runtime_scope"] != "business_only":
            raise CapabilityPackError("runtime_scope 必须为 business_only")
        if policy["memory_scope"] != "onetake_only":
            raise CapabilityPackError("memory_scope 必须为 onetake_only")


def build_capability_pack(payload: dict[str, Any]) -> CapabilityPack:
    return CapabilityPack(payload)
