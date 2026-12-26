#!/usr/bin/env python3
"""
Ensure minimal SIQQIS_CORE data-plane directories / seed files exist after bundle unpack.

Safe to run repeatedly (idempotent). Intended for siqqisSIQQIS_CORE post-install or CI smoke prep.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _mkdir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _siqqis_core_only_registry_payload() -> dict:
    """SIQQIS_CORE-only 模块登记表（发行包与母仓同源）。

    描述面字段全部按盘上实物登记，宁缺不编：
    - `state_authority_doc` 只收 `status: active` 的 SSOT/spec；SSOT 旧表指向的
      `GROUP_CHAT_MESSAGE_ROUTING_PLANNING.md` 已 superseded，故 message_bus 留空并把
      欠账写进 `state_authority_note`，不拿退休文档当权威。
    - `docs_roots` 只收模块名/模块目录圈定的范围，不用 `docs/platform/*` 这种整目录凑数。
    - `aspect: true` 沿用 `cognitive_map._compute_clarity_score` 文档串点名切面的原话
      （error_handling / platform_config / message_bus）：切面无独立入口是设计使然。
    - `chain_ids` 一律留空：`chain_map.json` 仍含 34 条引用本仓外文件的链（app 域），
      注册表却是 SIQQIS_CORE-only；证据推导只有 14/59 可归属，而 SOP 的 PASS 门要求 coverage=1.0，
      硬塞会把"未评估"翻成永久 FAIL（治理 warn→fail）。归属语义待域裁决，见
      docs/platform/MODULE_KNOWLEDGE_MAP_SSOT.md。
    """
    return {
        "generated_at": "",
        "version": "2.2.0-siqqis_core-only",
        "description": "SIQQIS_CORE-only bundle module registry (business modules removed); 描述面按盘上实物登记，链路归属留空待域裁决。",
        "tiers": {
            "business": [],
            "platform": [
                "autonomous_system",
                "governance_kernel",
                "message_bus",
                "platform_config",
                "error_handling",
                "siqqis_admin",
                "king_console",
                "king_daemon",
            ],
        },
        "modules": [
            {
                "id": "autonomous_system",
                "name": "自治演化",
                "tier": "platform",
                "code_roots": ["siqqis_core/", "scripts/agent/"],
                "chain_ids": [],
                "docs_roots": [
                    "docs/platform/SIQQIS_AGENT_*.md",
                    "docs/platform/SIQQIS_711_SELF_EVOLUTION_MASTER_PLAN.md",
                ],
                "state_authority_doc": "docs/platform/SIQQIS_AGENT_SOVEREIGNTY_ACCEPTANCE_SPEC.md",
                "pitfall_categories": ["agent-router"],
            },
            {
                "id": "governance_kernel",
                "name": "治理内核",
                "tier": "platform",
                "code_roots": ["scripts/governance/", "scripts/platform/"],
                "chain_ids": [],
                "docs_roots": [
                    "docs/governance/",
                    "docs/sop/GOVERNANCE_CONSOLE_SOP.md",
                    "docs/sop/DOC_GOVERNANCE_ENTRY_SOP.md",
                ],
                "state_authority_doc": "docs/platform/NINE_CHAIN_GOVERNANCE_FULL_DIMENSION_SSOT.md",
                "pitfall_categories": ["governance"],
            },
            {
                "id": "message_bus",
                "name": "消息总线",
                "tier": "platform",
                "code_roots": ["services/execution_event_bus.py", "services/unified_event_bus.py"],
                "chain_ids": [],
                "docs_roots": ["docs/platform/MEMORY_BUS_*.md", "docs/platform/GROUP_CHAT_*.md"],
                "state_authority_doc": "",
                "state_authority_note": "SSOT 原指 GROUP_CHAT_MESSAGE_ROUTING_PLANNING.md（status: superseded），在版权威文档待补",
                "aspect": True,
            },
            {
                "id": "platform_config",
                "name": "平台配置",
                "tier": "platform",
                "code_roots": ["config/", "schemas/"],
                "chain_ids": [],
                "docs_roots": ["docs/config/", "docs/sop/API_CONFIG_*.md"],
                "state_authority_doc": "docs/platform/API_CONFIG_UNIFIED_DISPATCHER_UPGRADE_SPEC.md",
                "pitfall_categories": ["config"],
                "aspect": True,
            },
            {
                "id": "error_handling",
                "name": "错误处理",
                "tier": "platform",
                "code_roots": ["siqqis_core/exceptions.py", "scripts/agent/exception_*.py"],
                "chain_ids": [],
                "docs_roots": ["docs/troubleshooting/"],
                "state_authority_doc": "docs/platform/SYSTEM_CHAIN_MAP.md",
                "aspect": True,
            },
            {
                "id": "siqqis_admin",
                "name": "硅炁管理面",
                "tier": "platform",
                "code_roots": ["siqqis_core/src/siqqis_core/api/siqqis_router.py", "siqqis_core/src/siqqis_core/services/siqqis/"],
                "chain_ids": [],
                "docs_roots": [
                    "docs/sop/SIQQIS_*.md",
                    "docs/platform/SIQQIS_*.md",
                    "docs/siqqis_core_release/*.md",
                ],
                "state_authority_doc": "",
                "state_authority_note": "现名文档为 SOP/设计类，无自我声明的状态权威；待补",
                "entry_url": "/siqqis",
            },
            {
                "id": "king_console",
                "name": "King Console 8099",
                "tier": "platform",
                "code_roots": ["king_console/"],
                "chain_ids": [],
                "docs_roots": ["docs/king_console/"],
                "state_authority_doc": "",
                "state_authority_note": "KING_CONSOLE_BUSINESS_OVERVIEW.md 是业务总览而非状态权威契约；待补",
            },
            {
                "id": "king_daemon",
                "name": "King Daemon",
                "tier": "platform",
                "code_roots": ["king_agent_daemon.py", "daemon/"],
                "chain_ids": [],
                "docs_roots": [
                    "docs/adr/ADR-*DAEMON*.md",
                    "docs/platform/*PATROL*.md",
                ],
                "state_authority_doc": "",
                "state_authority_note": "巡逻/守护链无权威状态文档登记；SIQQIS_PATROL_SPEC.md 属规格非状态权威，待大王定口径",
            },
        ],
    }


def _normalize_module_registry_for_bundle(reg: Path) -> None:
    """For siqqisSIQQIS_CORE bundle only: enforce SIQQIS_CORE-only registry contract."""
    root_name = _ROOT.as_posix().lower()
    is_bundle_root = (_ROOT / "bundle_manifest.json").exists() or ("siqqissiqqis_core" in root_name)
    if not is_bundle_root:
        return
    payload = _siqqis_core_only_registry_payload()
    if reg.exists():
        try:
            current = json.loads(reg.read_text(encoding="utf-8"))
            tiers = current.get("tiers") if isinstance(current, dict) else {}
            business = tiers.get("business") if isinstance(tiers, dict) else []
            if not business:
                has_business_module = any(
                    isinstance(m, dict) and str(m.get("tier", "")).lower() == "business"
                    for m in (current.get("modules") or [])
                )
                if not has_business_module:
                    return
        except Exception:
            pass
    reg.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    data = _ROOT / "data"
    targets = [
        data / "chain_logs",
        data / "king_evolution",
        data / "siqqis_core_capability_exports",
        data / "thinking_framework",
        data / "agent_memory",
        data / "governance",
        data / "session_context",
        data / "guardian",
        data / "agent_inbox",
    ]
    for t in targets:
        _mkdir(t)
        readme = t / "README_SIQQIS_BUNDLE_SEED.txt"
        if not readme.exists():
            readme.write_text(
                "SIQQIS_CORE bundle minimal seed placeholder.\n" "Runtime writers may populate JSON/JSONL here.\n",
                encoding="utf-8",
            )

    reg = data / "module_registry.json"
    if not reg.exists():
        reg.write_text(
            json.dumps(
                {
                    "schema": "siqqis_core.module_registry.seed.v1",
                    "modules": [],
                    "note": "Fresh bundle placeholder — populated by governance/runtime.",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    _normalize_module_registry_for_bundle(reg)

    # 2026-09-12 灵芝·自愈医师：冷根 bundle seed 加 `_hot_root_pointer` 指针。
    # 根因：ADR-0380 W1 有意分层——king_evolution 域的真实写入者（daemon.heartbeat
    # / organization_layer 等）通过 utils.storage_roots.get_king_evolution_root()
    # 一律走热根 `_hot_data/data/king_evolution/`；仓库冷根 `data/king_evolution/` 下的
    # seed 是 bundle 打包留下的"路径存在性占位"，运行期永远不会有进程去覆盖。
    # 结果：任何按字面路径读 `data/king_evolution/heartbeat.json` 的外部工具/UI/审计
    # 都会拿到 46B 假象 `{"status":"unknown","seed":true}` → 误判"心脏停搏 52h"。
    # 修法：给带热根对应物的 seed payload 加 `_hot_root_pointer` 字段，读侧看到即跳热根。
    # 只有 king_evolution 域有热根镜像；governance/agent_inbox 的冷根数据是活的。
    seed_json: list[tuple[Path, dict]] = [
        (
            data / "governance" / "evolution_loop_health.json",
            {
                "ok": True,
                "seed": True,
                "loop_health": {"overall": "unknown", "completeness_pct": 0},
            },
        ),
        (
            data / "governance" / "latest_check.json",
            {
                "governance_score": 0,
                "passed": 0,
                "failed": 0,
                "checks": [],
                "seed": True,
                "timestamp": "",
            },
        ),
        (
            data / "agent_inbox" / "system_state.json",
            {"log_alerts": [], "seed": True},
        ),
        (
            data / "king_evolution" / "heartbeat.json",
            {
                "status": "unknown",
                "seed": True,
                "_hot_root_pointer": "_hot_data/data/king_evolution/heartbeat.json",
                "_hot_root_hint": (
                    "SIQQIS_CORE bundle seed placeholder. Real daemon heartbeat is written "
                    "every 30s under hot root via daemon.KING_DIR (ADR-0380 W1). "
                    "Readers MUST resolve utils.storage_roots.get_king_evolution_root() "
                    "instead of trusting this file's literal path."
                ),
            },
        ),
        (
            data / "king_evolution" / "organization_layer.json",
            {
                "seed": True,
                "wired": False,
                "layers": [],
                "_hot_root_pointer": "_hot_data/data/king_evolution/organization_layer.json",
                "_hot_root_hint": (
                    "SIQQIS_CORE bundle seed placeholder. Real organization_layer is written "
                    "by daemon patrol under hot root (ADR-0380 W1)."
                ),
            },
        ),
    ]
    for path, payload in seed_json:
        if not path.exists():
            path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        elif path.parent.name == "king_evolution" and "_hot_root_pointer" in payload:
            # 已存在的旧 seed（无 _hot_root_pointer）→ 幂等补打指针，不覆盖其他字段
            try:
                current = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                current = None
            if isinstance(current, dict) and current.get("seed") and "_hot_root_pointer" not in current:
                current.update(
                    {k: v for k, v in payload.items() if k.startswith("_hot_root_")}
                )
                path.write_text(
                    json.dumps(current, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

    mu = data / "model_usage_unified.jsonl"
    if not mu.exists():
        mu.write_text("", encoding="utf-8")

    ke = data / "governance" / "kernel_events.jsonl"
    if not ke.exists():
        ke.write_text("", encoding="utf-8")

    snap_md = data / "session_context" / "active_snapshot.md"
    if not snap_md.exists():
        snap_md.write_text(
            "# active_snapshot (seed)\n\nSIQQIS_CORE bundle placeholder — refresh from mother repo or runtime.\n",
            encoding="utf-8",
        )

    cerebellum = data / "governance" / "cerebellum_health.json"
    if not cerebellum.exists():
        cerebellum.write_text(
            json.dumps({"ok": True, "seed": True, "layers": {}}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print("[ensure_siqqis_core_bundle_data_seeds] ok:", data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
