#!/usr/bin/env python3
"""Register Evidence-Ceiling capabilities into capability_manifest.

Usage:
  python scripts/governance/register_evidence_ceiling_capabilities.py --dry-run
  python scripts/governance/register_evidence_ceiling_capabilities.py --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
MANIFEST = ROOT / "config" / "capability_manifest.json"

# 能力清单唯一落盘口 + 守卫异常元组（ADR-0377 §11 D20：四个写者必须走同一个口）
from scripts.agent.capability_scanner import (  # noqa: E402
    MANIFEST_GUARD_ERRORS,
    write_manifest_file,
)

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "register_evidence_ceiling_capabilities",
            "type": "script",
            "tier": "auxiliary",
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/governance/register_evidence_ceiling_capabilities.py",
            },
            "upstream": [
                "services/evidence_gate.py",
                "services/pin_contract_validator.py",
                "scripts/agent/evidence_tier_assess.py",
            ],
            "downstream": [
                "config/capability_manifest.json",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "CLI 脚本，写入 capability manifest。",
            },
            "notes": "Evidence Ceiling 三条主能力登记器（幂等）。",
        }
    ],
}

TARGET_CAPABILITIES: list[dict[str, Any]] = [
    {
        "id": "evidence_tier_assess_agent_script",
        "file": "scripts/agent/evidence_tier_assess.py",
        "type": "script",
        "tier": "core",
        "health_probe": {
            "method": "file_exists",
            "target": "scripts/agent/evidence_tier_assess.py",
        },
        "upstream": [
            "data/session_context/active_snapshot.json",
        ],
        "downstream": [
            "scripts/agent/session_mind_snapshot.py",
            "data/session_context/active_snapshot.json",
        ],
        "observability_surface": {
            "siqqis_panel": None,
            "api_endpoint": None,
            "rationale_if_none": "离线脚本，输入快照输出证据档位。",
        },
        "notes": "SIQQIS_CORE 证据分层评估器（E0-E3）。",
    },
    {
        "id": "evidence_gate_preflight_service",
        "file": "services/evidence_gate.py",
        "type": "service",
        "tier": "core",
        "health_probe": {
            "method": "file_exists",
            "target": "services/evidence_gate.py",
        },
        "upstream": [
            "api_gateway/config/service_type_templates.py",
            "services/pin_contract_validator.py",
        ],
        "downstream": [
            "services/execution_queue_runner.py",
            "human_review/api/review_api_task_decision_routes.py",
        ],
        "observability_surface": {
            "siqqis_panel": None,
            "api_endpoint": None,
            "rationale_if_none": "内核 preflight 组件，经 runner 日志可观测。",
        },
        "notes": "OneTake 执行前证据闸（shadow/enforce）。",
    },
    {
        "id": "pin_contract_evidence_profile_validator",
        # 【C9 血证】旧值写的是 services/pin_contract_validator.py —— 那是分身仓
        # <业务仓>（repo_registry role=limb）的路径，母仓查无此文件。
        # 本仓同名职责的实体是 api_gateway/pin_contracts.py（引脚合同治理辅助）。
        # 以前这条会被静默注进母仓清单并标成 core 能力，现在 C9 直接拒写。
        "file": "api_gateway/pin_contracts.py",
        "type": "service",
        "tier": "core",
        "health_probe": {
            "method": "file_exists",
            "target": "api_gateway/pin_contracts.py",
        },
        "upstream": [
            "api_gateway/config/service_type_templates.py",
        ],
        "downstream": [
            "services/execution_queue_runner.py",
            "services/evidence_gate.py",
        ],
        "observability_surface": {
            "siqqis_panel": None,
            "api_endpoint": None,
            "rationale_if_none": "契约校验组件，产物是校验结果。",
        },
        "notes": "Pin contract 的 evidence_profile 结构校验（母仓实体 = api_gateway/pin_contracts.py）。",
    },
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _load_manifest() -> dict[str, Any]:
    if not MANIFEST.exists():
        raise FileNotFoundError(f"manifest not found: {MANIFEST}")
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _ensure_governance_dim(data: dict[str, Any]) -> dict[str, Any]:
    dims = data.setdefault("dimensions", {})
    gov = dims.get("governance")
    if not isinstance(gov, dict):
        gov = {"name": "治理", "capabilities": []}
        dims["governance"] = gov
    gov.setdefault("capabilities", [])
    return gov


def apply_changes(*, write: bool) -> dict[str, Any]:
    data = _load_manifest()
    gov = _ensure_governance_dim(data)
    caps = gov.get("capabilities")
    if not isinstance(caps, list):
        raise ValueError("dimensions.governance.capabilities must be a list")

    # 【幂等判定必须看全清单】旧写法只在 governance 一个 dim 里查 id/file：一条能力如果
    # 按语义登记在别的 dim（证据闸属 verification 不属 governance），本器会认为它“未登记”
    # 再注一份 → 同 id 双条目、能力数虚增。这是清单历史长出重复条目的一个真入口。
    existing_ids = {
        str(c.get("id")) for blk in (data.get("dimensions") or {}).values()
        for c in (blk or {}).get("capabilities") or [] if isinstance(c, dict) and c.get("id")
    }
    existing_files = {
        str(c.get("file")) for blk in (data.get("dimensions") or {}).values()
        for c in (blk or {}).get("capabilities") or [] if isinstance(c, dict) and c.get("file")
    }

    added: list[str] = []
    skipped: list[str] = []
    for entry in TARGET_CAPABILITIES:
        if entry["id"] in existing_ids or entry["file"] in existing_files:
            skipped.append(entry["id"])
            continue
        caps.append(entry)
        existing_ids.add(entry["id"])
        existing_files.add(entry["file"])
        added.append(entry["id"])

    if write and added:
        data["last_scan"] = _now_iso()
        scan_stats = data.setdefault("scan_stats", {})
        scan_stats["evidence_ceiling_registered_utc"] = _now_iso()
        scan_stats["evidence_ceiling_added"] = len(added)
        # 【必须走统一落盘口】旧写法自己 write_text + 尾随换行，C2/C9 守卫对这本写者形同不存在。
        write_manifest_file(data)

    return {
        "manifest": str(MANIFEST),
        "dry_run": not write,
        "target_count": len(TARGET_CAPABILITIES),
        "added_count": len(added),
        "added_ids": added,
        "skipped_ids": skipped,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Register evidence ceiling capabilities")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = apply_changes(write=bool(args.apply))
    except MANIFEST_GUARD_ERRORS as exc:
        print(f"[register_evidence_ceiling] [GUARD-REJECT {type(exc).__name__}] {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
