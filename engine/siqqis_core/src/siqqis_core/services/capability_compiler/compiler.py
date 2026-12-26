"""
Compile SIQQIS_CORE source capabilities into OneTake capability packs.

修改前置条件:
- 必读 `docs/platform/SIQQIS_SIQQIS_ONE_WAY_ENABLEMENT_ARCHITECTURE.md`
- 必读 `docs/platform/SIQQIS_SIQQIS_CAPABILITY_PACK_AND_SYNC_SPEC.md`

修改约束:
- 只输出 OneTake 业务侧可消费产物
- 不导出 SIQQIS_CORE 原始主权 prompt / memory / rule
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .pack_schema import CapabilityPack, utc_now_iso
from siqqis_core.services.capability_policy import apply_policy_overrides, build_policy

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "domain": "capability_enablement",
    "capabilities": [
        {
            "id": "capability_pack_compiler",
            "type": "service",
            "tier": "core",
            "health_probe": "CapabilityCompiler.compile_pack",
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": (
                    "SIQQIS_CORE 库内编译服务 CapabilityCompiler.compile_pack · 无独立 HTTP 路由。"
                    "观测经 capability_scanner 汇入 config/capability_manifest.json · "
                    "硅炁「能力总览 / 技能树」面板间接展示 · 星图 build_starmap_projection + "
                    "check_starmap_bidirectional_alignment 兜底巡检。"
                    "SOP §八 C8 元元治理铁律已覆盖。"
                ),
            },
            "upstream": [
                "capability_pack_schema",
                "siqqis_core.services.capability_policy",
                "docs/platform/SIQQIS_SIQQIS_CAPABILITY_PACK_AND_SYNC_SPEC.md",
            ],
            "downstream": ["capability_exporter"],
        }
    ],
}


class CapabilityCompiler:
    """Minimal compiler for SIQQIS_CORE->OneTake capability packs."""

    def compile_pack(
        self,
        *,
        capability_id: str,
        name: str,
        target_agent_ids: list[str],
        category: str,
        risk_level: str,
        actions: list[dict[str, Any]],
        prompts: dict[str, str],
        examples: list[dict[str, Any]],
        contract: dict[str, Any],
        policy_overrides: dict[str, Any] | None = None,
        version: str = "1.0.0",
        status: str = "active",
        expires_at: str | None = None,
    ) -> CapabilityPack:
        agent_id = target_agent_ids[0]
        payload = {
            "metadata": {
                "capability_id": capability_id,
                "name": name,
                "source_domain": "SIQQIS_CORE",
                "target_domain": "OneTake",
                "target_agent_ids": target_agent_ids,
                "category": category,
                "risk_level": risk_level,
                "version": version,
                "created_at": utc_now_iso(),
                "expires_at": expires_at or "2099-12-31T23:59:59Z",
                "status": status,
            },
            "contract": deepcopy(contract),
            "actions": deepcopy(actions),
            "prompts": deepcopy(prompts),
            "examples": deepcopy(examples),
            "policy": build_policy(),
        }
        if policy_overrides:
            payload["policy"].update(policy_overrides)

        payload = apply_policy_overrides(payload, agent_id=agent_id)
        return CapabilityPack(payload)
