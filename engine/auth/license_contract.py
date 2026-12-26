"""
License contract model for SIQQIS_CORE release alignment.

Bridges sales/legal SKU language into runtime-readable limits without
hard-wiring contract terms into scattered endpoints.

修改前置条件:
- 若调整字段，需同步 `docs/platform/SIQQIS_SALES_QUOTE_AND_PACKAGES.md`、`docs/platform/SIQQIS_EULA_AND_SOURCE_AVAILABLE_SKELETON.md`

修改约束:
- 这里只定义运行时可消费的最小契约，不承载法律全文；默认配置文件缺失时必须显式报未配置，而不是伪造默认许可
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONTRACT_PATH = ROOT / "config" / "license_contract.enterprise-private.example.json"
CONTRACT_ENV = "SIQQIS_LICENSE_CONTRACT_FILE"


@dataclass(frozen=True)
class LicenseLimits:
    environments: int
    seats: int
    agent_cap: int
    workflow_cap: int


@dataclass(frozen=True)
class LicenseContract:
    sku: str
    contract_version: str
    deployment: str
    support_tier: str
    limits: LicenseLimits
    addons: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    source_path: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any], source_path: str = "") -> "LicenseContract":
        limits = data.get("limits") or {}
        missing = [
            key
            for key in ("sku", "contract_version", "deployment", "support_tier")
            if not data.get(key)
        ]
        missing_limits = [
            key
            for key in ("environments", "seats", "agent_cap", "workflow_cap")
            if limits.get(key) is None
        ]
        if missing or missing_limits:
            problems = []
            if missing:
                problems.append(f"missing fields: {', '.join(missing)}")
            if missing_limits:
                problems.append(f"missing limits: {', '.join(missing_limits)}")
            raise ValueError("; ".join(problems))

        return cls(
            sku=str(data["sku"]),
            contract_version=str(data["contract_version"]),
            deployment=str(data["deployment"]),
            support_tier=str(data["support_tier"]),
            limits=LicenseLimits(
                environments=int(limits["environments"]),
                seats=int(limits["seats"]),
                agent_cap=int(limits["agent_cap"]),
                workflow_cap=int(limits["workflow_cap"]),
            ),
            addons=[str(x) for x in (data.get("addons") or [])],
            notes=[str(x) for x in (data.get("notes") or [])],
            source_path=source_path,
        )

    def to_summary(self) -> Dict[str, Any]:
        return {
            "status": "configured",
            "sku": self.sku,
            "contract_version": self.contract_version,
            "deployment": self.deployment,
            "support_tier": self.support_tier,
            "limits": {
                "environments": self.limits.environments,
                "seats": self.limits.seats,
                "agent_cap": self.limits.agent_cap,
                "workflow_cap": self.limits.workflow_cap,
            },
            "addons": self.addons,
            "source_path": self.source_path,
        }


def resolve_contract_path(path: str | Path | None = None) -> Path:
    if path:
        return Path(path)
    raw = os.environ.get(CONTRACT_ENV)
    if raw:
        return Path(raw)
    return DEFAULT_CONTRACT_PATH


def load_license_contract(path: str | Path | None = None) -> LicenseContract:
    contract_path = resolve_contract_path(path)
    if not contract_path.is_absolute():
        contract_path = ROOT / contract_path
    if not contract_path.exists():
        raise FileNotFoundError(contract_path)

    data = json.loads(contract_path.read_text(encoding="utf-8"))
    return LicenseContract.from_dict(data, source_path=str(contract_path))
