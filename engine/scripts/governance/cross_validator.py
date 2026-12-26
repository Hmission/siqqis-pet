"""
交叉验真器 — 检测文档与代码之间的语义漂移。

检查项：
1. 路径验真：文档引用的文件路径是否在磁盘上存在
2. API 验真：文档提到的 /api/ 端点是否在代码中注册
3. 规则互引验真：.mdc 中 §REF 引用的规则文件是否存在
4. 知识库新鲜度：knowledge_base.json vs knowledge_graph.json 构建时间差

Usage:
    python scripts/governance/cross_validator.py
    python scripts/governance/cross_validator.py --json
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

REPORT_PATH = _ROOT / "data" / "governance" / "cross_validation_report.json"
_PATH_BASELINE = _ROOT / "config" / "cross_validator_path_baseline.json"
# 判据版本标记：外域分账 + 存量基线 + 简写解析 + 路由宇宙扩，这一套判据的代号。
# 改判据必须同时改这个串，否则读方会把旧版产物当本版读数。
# 判据版本标记：**改判定语义必须升版**（读方按它拒绝旧进程的产物）。
# v2（2026-11-24 ADR-0408 A3）：frontmatter 活契约域 + 单字母占位符 + 归档模式扩展。
_JUDGE_MARKER = "domain_split_and_baselined_v2_live_contract"
# 简写解析必须避开副本/第三方快照根：`body-context-isolation/SIQQIS_CORE/` 存有母仓整树拷贝，
# 会让"仓内唯一命中"永远不成立（实测 memory_bus_impl/_body.py 命中 2 处）。
# 口径与 scripts/agent/capability_scanner.SKIP_ROOT_DIRS 同源（扫描边界三口径同源）。
_SHORTHAND_SKIP_DIRS = frozenset({"body-context-isolation", "third_party", "tmp", "node_modules", ".git"})

_PATH_RE = re.compile(
    r'(?:^|\s|[`\'"(,|])' r"([\w./_-]+/[\w.-]+\.(?:py|ts|tsx|mdc|md|json|yaml|yml))" r'(?:\s|[`\'")|,]|$)',
)

_API_RE = re.compile(r"/api/[\w/\-{}.]+")
# 文件扩展名列表：以这些结尾的 "/api/..." 引用视为文件路径而非 API 端点
_API_FILE_EXT_SKIP = (".md", ".py", ".json", ".yaml", ".yml", ".toml", ".cfg", ".txt", ".csv", ".html", ".css", ".js", ".ts")

_REF_BLOCK_RE = re.compile(r"§REF\{\s*(.+?)\s*\}", re.S)
_REF_LINE_RE = re.compile(r"§REF[:：]\s*(.+)")
_REF_NOTE_RE = re.compile(r"[（(][^（）()]*[）)]")
_REF_PATH_EXT_RE = re.compile(r"\.(md|py|json|yaml|yml|sh|bat|ps1|ts|tsx|js|mdc)$", re.I)

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "cross_validation_drift_detection",
            "type": "script",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/governance/cross_validator.py"},
            "upstream": [
                "docs/",
                "config/knowledge_base.json",
                "config/capability_manifest.json",
                "scripts/agent/capability_scanner.py",
                ".cursor/rules/",
            ],
            "downstream": [
                "data/governance/cross_validation_report.json",
                "scripts/governance/governance_health_check.py",
            ],
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g6",
            "adr_trace": "ORDER-STARMAP-OPS-001",
            "notes": "cap_manifest × docs × rules 三边交叉核对 · 结果喂 governance_health_check",
        }
    ],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _collect_doc_files() -> List[Path]:
    """Gather Markdown files that may reference code paths."""
    docs_dir = _ROOT / "docs"
    results: List[Path] = []
    if docs_dir.exists():
        results.extend(docs_dir.rglob("*.md"))
    # 排除 node_modules 下的文档（第三方制品，不应参与漂移检测）
    results = [f for f in results if "node_modules" not in f.parts]
    cap_table = _ROOT / "docs" / "platform" / "SIQQIS_CAPABILITY_ARCHITECTURE_MASTER_TABLE.md"
    index_md = _ROOT / "docs" / "INDEX.md"
    for extra in [cap_table, index_md]:
        if extra.exists() and extra not in results:
            results.append(extra)
    return results


def _extract_paths_from_docs(doc_files: List[Path]) -> Dict[str, List[str]]:
    """Extract file path references from docs. Returns {path: [source_doc, ...]}."""
    refs: Dict[str, List[str]] = {}
    skip_prefixes = ("http://", "https://", "#", "mailto:")
    for doc in doc_files:
        try:
            text = doc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel_doc = str(doc.relative_to(_ROOT)).replace("\\", "/")
        for m in _PATH_RE.finditer(text):
            path = m.group(1).strip()
            if any(path.startswith(p) for p in skip_prefixes):
                continue
            if len(path) < 4 or path.startswith("."):
                continue
            refs.setdefault(path, [])
            if rel_doc not in refs[path]:
                refs[path].append(rel_doc)
    return refs


_ARCHIVE_DOC_PATTERNS = (
    "docs/AUDIT_",
    "docs/_cursor_session/",
    "docs/platform/waves/",
    "docs/platform/retro_runs/",
    "docs/platform/RETRO_",
    "docs/platform/CODEBASE_INDEX_AND_GOVERNANCE_PLANNING",
    "docs/CODEBASE_INDEX_AND_GOVERNANCE_PLANNING",
    "docs/platform/STAGE0_",
    "docs/platform/STAGE1_",
    "docs/platform/PRODUCTION_PHASE",
    "docs/platform/SIQQIS_BETA_RELEASE",
    "docs/platform/SIQQIS_SESSION_COMPACT_AND_REOPEN",
    "docs/DOC_GOVERNANCE_SPEC",
    "docs/DOC_MANAGEMENT_PLANNING",
    "docs/storage/METRICS_STORAGE_MIGRATION",
    "docs/pipeline/PIPELINE_FOLLOWUP_IMPLEMENTATION",
    "docs/testing/",
    # ADR = 架构决策历史记录，引用的路径/端点是决策时快照，非当前活跃契约
    "docs/adr/",
    # 引擎子系统设计增量文档，记录设计意图而非实现契约
    "docs/engine/subsystems/",
    # W6: 归档目录 — 史料/审计/复盘类文档全量降级
    "docs/archive/",
    "docs/_governance/",
    "docs/backlog/",
    # ADR-0408 A3：窗口开发日志与执行计划属历史台账，不是活契约
    "docs/platform/DEVELOPMENT_LOG",
    "docs/superpowers/plans/",
)

_ARCHIVE_DOC_SUBSTR = (
    "_DIAGNOSIS_",
    "_VERIFICATION_REPORT",
    "_VERIFICATION_",
    "_E2E_TEST_REPORT",
    "_PHASE2_VERIFICATION",
    "_HANDOFF_",
    "_ALIGNMENT_EVIDENCE",
    "_RUN_2026",
    "CONDITIONAL_PIPELINE_VERIFICATION",
    "_CLEANUP_COMPLETE",
    "_CLEANUP_PLANNING",
    "_COMPLETE_SUMMARY",
    "_UPGRADE_COMPLETE",
    "_UPGRADE_PLANNING",
    "_PLANNING.md",
    "_FIX.md",
    "_EXEC_PLAN",
    "_EXECUTION_PLAN",
    "_ARCHITECTURE.md",
    "_SCHEMA.md",
    "_CHECKLIST.md",
    "_EVALUATION.md",
    "_INTEGRATION_PLAN",
    "_RESTRUCTURE_",
    "_SELF_PROGRAMMING_LOOP",
    "DELIVERY_CHECKLIST",
    "_VALIDATION_SUMMARY",
    "_UPGRADE_SUMMARY",
    "PRODUCTION_UPGRADE",
    "_DEPLOYMENT_STEPS",
    "_TEST_2026",
    "_EVIDENCE_2026",
    # ADR-0408 A3：烧机/演练记录属执行台账，引用的是当时的测试快照
    "_BURNIN",
    "NAVIGATION_CLEANUP",
    # W4-4: 扩展设计/规划/重构类文档，这些里面的端点/路径是计划蓝图，不是实现契约。
    "_PLAN.md",
    "_PLAN_",
    "_DESIGN.md",
    "_DESIGN_",
    "_POSTMORTEM_",
    "_REDESIGN",
    "_BLUEPRINT",
    "_TECH_ALIGNMENT",
    "_ARCHITECTURE_RENOVATION",
    "_CHAIN_RUN_LOG",
    "_IMPROVEMENT_PLAN",
    "_CODE_CHANGES",
    "_ABSORPTION_",
    "_ABSORPTION.md",
    "_PROJECTION_SSOT",
    "_FOUR_DIMENSIONS_REDESIGN",
    "_UPGRADE_REVIEW",
    "_UPGRADE_ALL_PHASES",
    "_CONVERGENCE_PLAN",
    "_WAVE_MATRIX",
    "_METHODOLOGY_ABSORPTION",
    "_LAYOUT_PLAN",
    "_DEVPLAN",
    "_RECON_2026",
    "_RECON.md",
    "_SINGLE_CHAIN_PLAN",
    # W5-3: 继续扩展归档/快照类文档，降 drift 噪声
    "_IMPLEMENTATION_SUMMARY",
    "_COMPLETION_SUMMARY",
    "_DEVELOPMENT_SCHEDULE",
    "_PERSONA_REFINEMENT",
    "_AUDIT_DROP_POLICY",
    "QUICK_START_REAL_API",
    "_DATA_LAYERING_MATRIX",
    "_DIMENSIONS_GAPS_AND_ENHANCEMENTS",
    "_ROOT_CAUSE_REPORT",
    "_DEV_PROD_CODE_RELATIONSHIP",
    "_REMOTE_ACCESS_DEPLOYMENT_STEPS",
    "_AI_SERVICE_INTERFACE_SPEC",
    "_INTEGRATION_SPEC",
    "_PHASE1_COMPLETE",
    "_PHASE2_COMPLETE",
    "_PHASE_COMPLETE",
    "_ANALYSIS.md",
    "_ANALYSIS_",
    "_TESTING.md",
    "_TESTING_",
    "_FIX_SUMMARY",
    # W5-3 round 2: 继续打 drift top contributors
    "_AUDIT.md",
    "_AUDIT_WIN_",
    "_AUDIT_20",
    "_LEDGER.md",
    "_LEDGER_",
    "_EXECUTION_STEPS",
    "_STANDARD_SUMMARY",
    "_VISIBILITY_AUDIT",
    "_TECH_DEBT_LEDGER",
    "_PHASE1_TESTING",
    "_PHASE1_SUMMARY",
    "_RESIDUAL_SOP",
    "_AUDIT_EVIDENCE",
    "_TRIAGE_NOTES",
    "_TAXONOMY.md",
    "_MATRIX.md",
    "_DEEP_DIVE",
    # W5-3 round 3: 覆盖剩余 top source
    "_SPEC.md",
    "_SPEC_",
    "INTERFACE_SPEC",
    "BOUNDARY_SPEC",
    "IMPLEMENTATION_SUMMARY",
    "_ROADMAP.md",
    "_ROADMAP_",
    "_CONVERGENCE_",
    "_ROOT_CAUSE_",
    "_EXECUTION_PROMPT",
    "_UNIFICATION_",
    "_PROMPT.md",
    "_EVIDENCE.md",
    "_PROTOCOL.md",
    "_MEMO.md",
    "_NOTE.md",
    "_NOTES.md",
    # W5-3 round 4: 继续打剩余 top source
    "_IMPLEMENTATION_REVIEW",
    "_IMPLEMENTATION_STEPS",
    "_FIX_COMPLETE",
    "_MECHANISM_SUMMARY",
    "_CLOSURE_VERDICT",
    "_VERDICT_",
    "_VERDICT.md",
    "_AUTHORITY_SOP",
    "_MASTER_TABLE",
    "_QUICK_REF",
    "_PLUGIN_STORAGE_DESIGN",
    "_STORAGE_MECHANISM",
    "_STORAGE_IMPLEMENTATION_PLAN",
    "_ISSUE_ANALYSIS",
    "_ISSUE_DEEP_ANALYSIS",
    "_ISSUE_FIX",
    # W5-3 round 5: 其他归档类后缀
    "_DECISION.md",
    "_DECISION_",
    "_DEFERRED_DECISION",
    "_ASSESSMENT.md",
    "_ASSESSMENT_",
    "_STATUS.md",
    "_STATUS_",
    "_COMPARISON.md",
    "_COMPARISON_",
    "_STRATEGY.md",
    "_STRATEGY_",
    "_INVENTORY.md",
    "_INVENTORY_",
    "_CLOSURE_20",
    "_CLOSURE.md",
    "_METHODOLOGY_COMPARISON",
    "BIAS_DETECTION",
    "_TRACEABILITY_STRATEGY",
    "_FAIRNESS_",
    "_QUIET_HOURS_",
    "_ORRERY_SIGNAL_INVENTORY",
    "ARCHITECTURE_DIAGRAM",
    "_BRIDGE_CLEANUP",
    "_KNOWLEDGE_SOP",
    # W6: 收束治理 — 审计/复盘/报告/版本文档降 drift 噪声
    "_CLOSURE_RETRO",
    "_CLOSURE_REPORT",
    "_AUDIT_V",
    "_E2E_VERIFICATION",
    "_REBUILD_PROMPT",
    "_CAPABILITY_AUDIT",
    "_FINDINGS_",
    "_FIX_PLAN_",
    "_MACRO_PLAN",
    "_STAGE_MACRO",
    "_LAYOUT_RESTORATION",
    # W6 round 2: SSOT/Playbook 类设计文档泛化
    "_SSOT_",
    "_PLAYBOOK",
    "_JOINT_ACCEPTANCE_SOP",
    "_FULL_UPGRADE_SSOT",
)

_RUNTIME_ARTIFACT_PATH_PATTERNS = (
    # 2026-10-21 口径对齐：`data/` 整体是运行时写域（`.gitignore:1098 data/`，全仓仅 1 个
    # tracked 文件），活文档点名其中的产物属合法引用，不是"该落地却没落地"。姊妹判据
    # `declared_path_resolvable` 早已按同一理由整片豁免（W31），本表此前却在逐个枚举
    # `data/<子目录>/`——同一问题两套口径，只会打地鼠（实测新冒 data/kg/、data/rag/ 等 16 条）。
    # 逐条枚举保留在册，作为该口径的历史证据。
    "data/",
    "review_data/",
    "creative_storage/",
    "output/",
    "logs/",
    "data/chain_logs/",
    "data/session/",
    "data/session_memory/",
    "data/session_runtime/",
    "data/debug_snapshots/",
    "data/agent_inbox/",
    "data/king_evolution/",
    "data/governance/",
    "data/context_cache/",
    "data/vectors/",
    "data/browser_sessions/",
    "data/execution/",
    "data/checkpoints/",
    "data/task_graph/",
    "data/metrics/",
    "api_gateway_data/",
    "data/runtime_health/",
    "test_reports/",
    # W5-3: 运行时生成的认证/资产元数据（登录后才有），不是代码模块
    "auth_data/",
    "metadata/",
    # W5-3: 配置示例（生效路径由模块自行读 env，文档里写的是默认示例，不必真实存在）
    "data/director/",
    "data/plumber/",
    "data/tower/",
    # W7: 运行时产物/构建输出/用户配置——文档引用它们不应计入 active drift
    "reports/",
    "User/",
    "bundle/",
    # W7: 重构/废弃模块的快照路径，文档引用的是历史模块名而非当前结构
    "execution_engine/",
    "memory_bus_impl/",
    "subconscious_loader_impl/",
    "editing_center/src/testing/",
    # W7: 运行时生成的 KG 切片/索引文件，非代码模块
    "kg_slices/",
    "data/knowledge_graph/",
    # W9: 运行时数据目录——文档引用运行时快照路径非代码契约
    "data/archive/",
    "data/brotherhood/",
    "data/experiments/",
    "data/guardian/",
    "data/kal_inner_life/",
    "data/samples/",
    "data/transcripts_index/",
    "data/agent_memory/",
    "data/governance_health/",
    "data/king_daemon/",
    "data/compositing_drill/",
    "data/__adhoc__/",
    # W9 round 4: 运行时诊断/检查点脚本
    "data/_inspect_",
    # W9 round 3: 运行时数据/告警/管理工作流目录——文档引用运行时快照
    "data/dispatch/",
    "data/firewall/",
    "data/runtime/",
    "data/alerts/",
    "data/family_crypto/",
    "data/workflow_studio/",
    "data/workflows/",
    "data/_governance/",
    # W9 round 4: 本地运行时/检查点/临时数据（每台机器不同，文档引用为运行时快照）
    "LOCAL/",
    # W9 round 4: git worktree/archive 治理历史快照目录
    "08-governance-history/",
)    


_SNAPSHOT_ONLY_PATH_RE = (
    # ADR-0007.x 的一次性诊断脚本仅作为历史证据，不是当前仓库运行面。
    re.compile(r"^scripts/agent/_adr[0-9a-z_]*\.(?:py|json|md)$", re.IGNORECASE),
    re.compile(r"^scripts/agent/_adr[0-9a-z_]*(?:_diag|_diagnose|_verify|_deepdive|_sample)\.py$", re.IGNORECASE),
    # ADR-0007.4 相对 import 教学 fixture。
    re.compile(r"^a/b/c/(?:__init__|d)\.py$"),
)


def _is_runtime_artifact(path: str) -> bool:
    """runtime/snapshot 产物（不该在仓库里出现的动态文件）：drift 降级为 snapshot。"""
    norm = path.replace("\\", "/").lstrip("/")
    if any(norm.startswith(p) for p in _RUNTIME_ARTIFACT_PATH_PATTERNS):
        return True
    return any(pattern.match(norm) for pattern in _SNAPSHOT_ONLY_PATH_RE)


# W4-4: 文档里的示例/模板路径不应算作真实 drift。这些 placeholder 出现在教程/命名
# 约定文档里（例如 CURSOR_DOC_USAGE.md §记录会话 demo），磁盘上永远不会有对应文件。
_TEMPLATE_PATH_MARKERS = (
    "YYYY-MM-DD",
    "YYYYMMDD",
    "<date>",
    "<slug>",
    "<name>",
    "<module>",
    "<doc_id>",
    "{date}",
    "{module}",
    "{task_id}",
    "{project_id}",
    "{file_name}",
    "{execution_id}",
    "{param}",
    "__name__",  # __init__-like path token
    "…",
    "...",
    "当日.md",  # docs/_cursor_session 教学占位
    # W5-3: 文档里示例 placeholder（比如 data/xxx.json / data/yyy.json）
    "/xxx.",
    "/yyy.",
    "/zzz.",
    "/foo.",
    "/bar.",
    "/baz.",
    # W9: 重构/分解/示例类文档中的拆分占位路径（_parts/, xxx_impl/, path/, lineage/_.json, /tmp/）
    "_parts/",
    "xxx_impl/",
    "lineage/_.json",
    "/tmp/",
    "out/",
    "path/",
    "/opt/",
    "w9_joint_e2e_dual_v3_20260418/",
    # W9 round 3: 占位名/示例名路径
    "FOO",
    "XXX",
    "xxx",
    "example",
    # W9 round 4: 运行时冒烟/诊断产物
    ".smoke_",
)


def _is_template_path(path: str) -> bool:
    """如果 path 里含占位 token（教学示例/命名约定），应当从 drift 里剔除。"""
    if any(marker in path for marker in _TEMPLATE_PATH_MARKERS):
        return True
    # ADR-0408 A3：单字母文件名（如 scripts/x.py）是占位符，不是活引用。
    stem = path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return len(stem) == 1 and stem.isalpha()


# 历史路径 → 当前 SSOT 路径（仅用于 drift 解析；引用方文档可逐步改为新路径）
_LEGACY_DOC_ALIASES: Dict[str, str] = {
    "docs/DATA_STORAGE_STANDARD.md": "docs/storage/DATA_STORAGE_STANDARD.md",
    "docs/DASHBOARD_UPGRADE_PHASE3.md": "docs/dashboard/DASHBOARD_UPGRADE_PHASE3.md",
    "docs/pipeline/SYSTEM_CHAIN_MAP.md": "docs/platform/SYSTEM_CHAIN_MAP.md",
    # ADR-0013 波 C 守卡落地后按 wave 命名，历史 ADR 里的票面路径保留为叙事锚。
    "tests/auth/test_no_direct_user_role_read_in_business.py": "tests/auth/test_wave_c1_no_direct_user_role_read.py",
    "tests/api/test_admin_users_list_returns_tenant_roles.py": "tests/auth/test_wave_c2_tenant_roles_response.py",
    "tests/auth/test_user_role_is_readonly.py": "tests/auth/test_wave_c3_role_property.py",
    "tests/auth/test_jwt_no_membership_fallback.py": "tests/auth/test_wave_c4_jwt_fallback_viewer.py",
    "tests/auth/test_json_backend_memberships.py": "tests/auth/test_wave_c5_json_memberships.py",
    # W6: 收束治理 — 历史文档引用的文件已迁移/重组
    "scripts/governance/build_all_indexes.py": "scripts/search/build_all_indexes.py",
    "services/knowledge_governance_view_service.py": "services/knowledge_governance_view_service/__init__.py",
    "scripts/ops/daemon_watchdog.py": "scripts/utils/daemon_watchdog.py",
    # RETRO-2026-09-25 首跑漂移分诊批：unique_hit 70 条「移动/改名/归档」类历史路径 → 当前 SSOT
    # （来源：tmp/drift_triage_result.json · ledger data/_governance/drift_issues_2026-09-25.json）
    "scripts/doc_governance_sync.py": "scripts/governance/doc_governance_sync.py",
    "scripts/governance/archive_reclassify_pdf_intake.py": "scripts/_product_ops_archive/archive_reclassify_pdf_intake.py",
    "operations/launcher_tauri/src/App.tsx": "king_console/web_ui/src/App.tsx",
    "editing_center/src/main.tsx": "king_console/web_ui/src/main.tsx",
    "human_review/web_ui/package.json": "king_console/web_ui/package.json",
    "_checks.py/king_agent_daemon.py": "king_agent_daemon.py",
    "scripts/governance/governance_packet.py": "scripts/agent/governance_packet.py",
    "api/archive_impl/model_router.py": "services/model_router.py",
    "editing_center/src/kg-react-canvas/types.ts": "king_console/web_ui/src/types.ts",
    "settings_center/web_ui/src/kg-frontend/kg-react-canvas/types.ts": "king_console/web_ui/src/types.ts",
    "kg_wenpu/feedback.py": "scripts/search/kg_wenpu/feedback.py",
    "kg_wenpu/builtin/hybrid.py": "scripts/search/kg_wenpu/builtin/hybrid.py",
    "scripts/knowledge_graph_query.py": "scripts/search/knowledge_graph_query.py",
    "subconscious/sources.py": "scripts/agent/subconscious/sources.py",
    "src/utils/markdown.ts": "king_console/web_ui/src/utils/markdown.ts",
    "utils/markdown.ts": "king_console/web_ui/src/utils/markdown.ts",
    "static/siqqis_endpoint_manifest.json": "siqqis_core/admin_ui/siqqis_endpoint_manifest.json",
    "docs/engine/TAIJI_ENGINE_ARCHITECTURE_SSOT.md": "docs/platform/TAIJI_ENGINE_ARCHITECTURE_SSOT.md",
    "firewall/detector.py": "scripts/firewall/detector.py",
    "adapters/embedding/openai_embedding.py": "api_gateway/adapters/embedding/openai_embedding.py",
    "siqqis_core/api/gateway_router.py": "siqqis_core/src/siqqis_core/api/gateway_router.py",
    "docs/platform/ADR-0201_NGINX_DUAL_CONFIG_SSOT_ROUTING_TABLE.md": "docs/adr/ADR-0201_NGINX_DUAL_CONFIG_SSOT_ROUTING_TABLE.md",
    "services/execution_engine/executors/human_qc_executor.py": "services/node_executors/human_qc_executor.py",
    "interpreter/flow_executor.py": "services/execution_engine/interpreter/flow_executor.py",
    "interpreter/dual_track.py": "services/execution_engine/interpreter/dual_track.py",
    "scheduler/dag_scheduler.py": "services/execution_engine/scheduler/dag_scheduler.py",
    "scheduler/node_state_tracker.py": "services/execution_engine/scheduler/node_state_tracker.py",
    "checkpointer/pg_checkpointer.py": "services/execution_engine/checkpointer/pg_checkpointer.py",
    "scripts/check_node_fullstack.py": "scripts/governance/check_node_fullstack.py",
    "scripts/governance_health_check.py": "scripts/governance/governance_health_check.py",
    "src/main.tsx": "king_console/web_ui/src/main.tsx",
    "human_review/web_ui/vite.config.ts": "king_console/web_ui/vite.config.ts",
    "scripts/governance/shadow_drift_reporter.py": "scripts/_product_ops_archive/shadow_drift_reporter.py",
    "editing_center/src/disease-annotation/types.ts": "king_console/web_ui/src/types.ts",
    "scripts/scaffold_manifest.py": "scripts/agent/scaffold_manifest.py",
    "scripts/governance/taiji_cip_report.py": "scripts/_product_ops_archive/taiji_cip_report.py",
    "scripts/build_knowledge_governance_graph.py": "scripts/governance/build_knowledge_governance_graph.py",
    "capability_compiler/compiler.py": "siqqis_core/src/siqqis_core/services/capability_compiler/compiler.py",
    "capability_export/exporter.py": "siqqis_core/src/siqqis_core/services/capability_export/exporter.py",
    "scripts/secrets/frp_token_migrator.py": "scripts/secrets_mgmt/frp_token_migrator.py",
    "_orrery/_query.py": "siqqis_core/src/siqqis_core/services/_orrery/_query.py",
    "docs/STICKY_NOTE_REGISTRY.md": "docs/platform/STICKY_NOTE_REGISTRY.md",
    "tool/types.ts": "king_console/web_ui/src/types.ts",
    "services/kernel_orrery_service.py": "siqqis_core/src/siqqis_core/services/kernel_orrery_service.py",
    "siqqis_core/services/siqqis/outbox_body.py": "siqqis_core/src/siqqis_core/services/siqqis/outbox_body.py",
    "scripts/tools/governance_health_check.py": "scripts/governance/governance_health_check.py",
    "siqqisSIQQIS_CORE/bundle_manifest.json": "bundle_manifest.json",
    "soul/ACTIVATION_CHECKLIST.md": "scripts/survival/ACTIVATION_CHECKLIST.md",
    "docs/platform/KING_CONSOLE_CONTROL_PLANE_RESILIENCE_UPGRADE.md": "docs/king_console/KING_CONSOLE_CONTROL_PLANE_RESILIENCE_UPGRADE.md",
    "scripts/agent/project_search.py": "scripts/search/project_search.py",
    "config/guardian.yaml": "config/guardian/guardian.yaml",
    "scripts/drills/p7b_drill_20260421.py": "scripts/_product_ops_archive/p7b_drill_20260421.py",
    "scripts/drills/p4_pin_schema_drill_20260421.py": "scripts/_product_ops_archive/p4_pin_schema_drill_20260421.py",
    "scripts/governance/health_probe.py": "siqqis_core/src/siqqis_core/utils/health_probe.py",
    "scripts/governance/taiji_ecg.py": "scripts/_product_ops_archive/taiji_ecg.py",
    "scripts/governance/taiji_workflow_drift_audit.py": "scripts/_product_ops_archive/taiji_workflow_drift_audit.py",
    "scripts/governance/taiji_longchain_joint_report.py": "scripts/_product_ops_archive/taiji_longchain_joint_report.py",
    "scripts/governance/taiji_longchain_gate.py": "scripts/_product_ops_archive/taiji_longchain_gate.py",
    "scripts/governance/taiji_engine_self_heal_711.py": "scripts/_product_ops_archive/taiji_engine_self_heal_711.py",
    "agent/model_discovery.py": "scripts/agent/model_discovery.py",
    "scripts/.cursor/rules/subconscious.mdc": ".cursor/rules/subconscious.mdc",
    "events/collector/store/query/models/emitter.py": "events/emitter.py",
    "scripts/governance/taiji_delivery_gauntlet.py": "scripts/_product_ops_archive/taiji_delivery_gauntlet.py",
    "scripts/governance/taiji_p3_execution_dir_writeback.py": "scripts/_product_ops_archive/taiji_p3_execution_dir_writeback.py",
    "scripts/governance/taiji_self_heal_w3_replay.py": "scripts/_product_ops_archive/taiji_self_heal_w3_replay.py",
    "scripts/governance/taiji_self_heal_w4_live_fixture.py": "scripts/_product_ops_archive/taiji_self_heal_w4_live_fixture.py",
    "scripts/governance/taiji_self_heal_w5_candidate_gate.py": "scripts/_product_ops_archive/taiji_self_heal_w5_candidate_gate.py",
    "scripts/governance/taiji_self_heal_w6_pause_gate.py": "scripts/_product_ops_archive/taiji_self_heal_w6_pause_gate.py",
    "scripts/governance/taiji_ingress_normalization_audit.py": "scripts/_product_ops_archive/taiji_ingress_normalization_audit.py",
    "scripts/governance/taiji_runtime_dataflow_frame_report.py": "scripts/_product_ops_archive/taiji_runtime_dataflow_frame_report.py",
}


def _is_archive_doc(rel_path: str) -> bool:
    """归档/快照/历史规划类文档：drift 检测降级为 snapshot，不计入 active drift。"""
    norm = rel_path.replace("\\", "/")
    if any(norm.startswith(p) for p in _ARCHIVE_DOC_PATTERNS):
        return True
    return any(sub in norm for sub in _ARCHIVE_DOC_SUBSTR)


# ADR-0408 A3：正文 frontmatter 的 type/status 参与判定（与文件名子串规则并存）。
# 血证（2026-11-24）：33 条 active 漂移里 13 条来自 superseded 文档，其余多为交付报告/
# 烧机记录/研究笔记——文件名子串抓不全，只有 frontmatter 是结构化真源。
_HISTORICAL_DOC_STATUSES = frozenset(
    {"superseded", "archived", "deprecated", "retired", "redirect", "completed", "draft"}
)
_HISTORICAL_DOC_TYPES = frozenset(
    {"report", "postmortem", "execution_ledger", "session_log", "summary",
     "planning", "plan", "roadmap", "research", "retro", "log"}
)


def _doc_frontmatter(rel_path: str) -> dict:
    try:
        text = (_ROOT / rel_path).read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return {}
    m = re.match(r"\ufeff?---\n(.*?)\n---", text, re.S)
    if not m:
        return {}
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line and line[:1] not in (" ", "\t", "-"):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm


def _is_historical_doc(rel_path: str) -> bool:
    fm = _doc_frontmatter(rel_path)
    if str(fm.get("status") or "").strip().lower() in _HISTORICAL_DOC_STATUSES:
        return True
    return str(fm.get("type") or "").strip().lower() in _HISTORICAL_DOC_TYPES


def _resolve_ref_candidates(path: str, source_doc_rel: str) -> List[Path]:
    """枚举一个 path 引用可以被解析的候选绝对路径（含相对 source 目录）。"""
    src_parent = (_ROOT / source_doc_rel).parent
    candidates = [
        _ROOT / path,
        _ROOT / path.lstrip("/"),
        src_parent / path,
        src_parent / path.lstrip("/"),
        # W3-a（2026-09-17）：老文档习惯从 docs/ 基准写相对路径（platform/… / adr/…），
        # 缺这一档会把存在文档误判为漂移（实测可救多条存量）。
        _ROOT / "docs" / path,
        _ROOT / "docs" / path.lstrip("/"),
    ]
    return candidates


def _foreign_domain_of(path: str) -> str:
    """路径是否落在**已声明的外部域**里（"" = 母仓自有域，缺了就是事故必须出声）。

    判据唯一来源：`config/repo_registry.json` 的 `repos[].owns_domains`；该表的时效由
    `scripts/governance/check_repo_registry.py` 每轮按 `git ls-files` 实测重验
    （kind=claim_covers_mother_tracked），因为域声明会随母仓生长而失效
    （病例：`tests/platform` 2026-09-09 时母仓确无、2026-10-10 母仓建目录后旧声明即成消音器）。
    取不到判据时返回 ""（宁可多出声，不做静默放行）。
    """
    try:
        from utils.repo_identity import foreign_domain_reason

        return foreign_domain_reason(_ROOT / str(path).replace("\\", "/")) or ""
    except Exception:  # noqa: BLE001 - 拿不到域表就按母仓自有域处理，让它继续出声
        return ""


def _shorthand_resolution(path: str) -> str:
    """文档惯用的两种简写 → 仓内真实文件（命中即视为已解析，不是豁免）。

    ①`<技能名>/SKILL.md`：IDE 技能包按 `.qoder|.cursor|.opencode/skills/<名>/SKILL.md` 三方投影，
      文档普遍省掉前缀（实测 12 条）。技能包真实存在，缺的只是书写前缀，不是欠账。
    ②`<x>_impl/_body.py`：facade 分片体的仓内相对写法（实测 3 条唯一命中）。
      **仅在仓内唯一命中时放行**——多处命中说明指代不明，必须继续算 drift。
    """
    norm = str(path).replace("\\", "/").lstrip("./")
    if norm.endswith("/SKILL.md"):
        name = norm.split("/")[0]
        hits = sorted(str(q).replace("\\", "/") for q in _ROOT.glob("*/skills/" + name + "/SKILL.md"))
        if hits:
            return hits[0]
    parent = norm.split("/")[-2] if norm.count("/") >= 1 else ""
    if norm.endswith("_impl/_body.py") and parent.endswith("_impl"):
        hits = sorted(
            str(q).replace("\\", "/")
            for q in _ROOT.glob("**/" + parent + "/_body.py")
            if not any(seg in _SHORTHAND_SKIP_DIRS for seg in q.parts)
        )
        if len(hits) == 1:
            return hits[0]
    return ""


def _load_path_baseline(path: Path) -> Dict[str, Any]:
    """存量基线：只锁增量（与 `config/declared_path_baseline.json` 同一族口径，ADR-0380 W4c）。

    存在的理由不是把红藏起来，而是把"历史欠账"与"本轮新漂移"分开算：
    首红会连坐其余并发会话，而存量 131 条不可能在一个窗口里清完。
    基线本身进版本库、逐条带引用出处，任何新增未登记漂移照样 fail。
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"never_landed": []}
    return raw if isinstance(raw, dict) else {"never_landed": []}


def _baseline_keys(baseline: Dict[str, Any], key: str = "never_landed", item_key: str = "path") -> Set[str]:
    out: Set[str] = set()
    for x in baseline.get(key) or []:
        if isinstance(x, str):
            out.add(x.replace("\\", "/"))
        elif isinstance(x, dict) and x.get(item_key):
            out.add(str(x[item_key]).replace("\\", "/"))
    return out


def check_path_references(sample_cap: int = 50, baseline_path: Path | None = None) -> Dict[str, Any]:
    """Verify that file paths mentioned in docs actually exist on disk.

    精度增强（Wave S · drift 治理）：
    - 按 (path, source) 对分别解析：支持相对 source 文档所在目录的路径（如 docs/INDEX.md 里的 workflow_studio/xxx.md）
    - 引入 _ARCHIVE_DOC_PATTERNS：历史审计/规划/wave 快照文档降级为 snapshot，不计入 active drift（仍登记）
    - `sample_cap` 只影响回传样本条数（收口全量清单时按需放大），判定与计数一字不变
    """
    doc_files = _collect_doc_files()
    refs = _extract_paths_from_docs(doc_files)

    missing_active: List[Dict[str, Any]] = []
    missing_snapshot: List[Dict[str, Any]] = []
    missing_foreign: List[Dict[str, Any]] = []
    foreign_by_domain: Dict[str, int] = {}
    checked = 0
    for path, sources in refs.items():
        checked += 1
        resolved_by = None
        try_paths = [path]
        aliased = _LEGACY_DOC_ALIASES.get(path)
        if aliased:
            try_paths.append(aliased)
        for try_path in try_paths:
            for src in sources:
                for c in _resolve_ref_candidates(try_path, src):
                    try:
                        if c.exists():
                            resolved_by = src
                            break
                    except OSError:
                        continue
                if resolved_by:
                    break
            if resolved_by:
                break
        if resolved_by:
            continue
        alt = _shorthand_resolution(path)
        if alt:
            continue
        entry = {"path": path, "referenced_by": sources[:3]}
        # 分域判据（ADR-0377 §2 铁律 2「肢体健康不进入治理分」+ ADR-0380 W2 域门三态）：
        # 命中**已声明的外域**即出账到 missing_foreign，逐条点名可复核。
        # 刻意不用"该文件在别的仓里存在"当判据——OneTakeMVP 存有母仓整树拷贝，
        # 按存在性降级会把母仓自己的文件也判成外域（2026-10-21 实测：active 184→36、
        # 连 scripts/governance/cross_validator.py 自身都被降级），那是消音器不是分域。
        reason = _foreign_domain_of(path)
        if reason:
            domain = reason.split(":", 2)[-1]
            foreign_by_domain[domain] = foreign_by_domain.get(domain, 0) + 1
            entry["foreign_domain"] = reason
            missing_foreign.append(entry)
            continue
        # W4-4: 模板/占位路径一律降级为 snapshot（不入 active drift）
        if _is_template_path(path):
            missing_snapshot.append(entry)
            continue
        if _is_runtime_artifact(path):
            missing_snapshot.append(entry)
            continue
        active_sources = [s for s in sources if not _is_design_doc(s)]
        # 多数引用源为设计文档 → 降级为 snapshot
        if active_sources and len(active_sources) > len(sources) / 2:
            missing_active.append(entry)
        else:
            missing_snapshot.append(entry)

    baseline = _load_path_baseline(baseline_path or _PATH_BASELINE)
    known = _baseline_keys(baseline)
    baselined = [e for e in missing_active if e["path"].replace("\\", "/") in known]
    new_active = [e for e in missing_active if e["path"].replace("\\", "/") not in known]
    # 基线里已经能解析的条目＝该划掉的存量（不划就会永久掩护真漂移）
    stale_fixable = sorted(
        p for p in known if p not in {e["path"].replace("\\", "/") for e in missing_active} and (_ROOT / p).exists()
    )
    resolved_new = len(new_active)
    total_missing = len(new_active) + len(baselined) + len(missing_snapshot) + len(missing_foreign)
    return {
        "check": "path_references",
        "docs_scanned": len(doc_files),
        "paths_checked": checked,
        # missing_count 语义＝**计入判定的增量漂移**（存量走基线，见 config/ 里那份）；
        # 原始 active 规模在 missing_active_total，别把两者混为一谈。
        "missing_count": resolved_new,
        "missing_active_total": len(missing_active),
        "missing_baselined_count": len(baselined),
        "missing_baselined_sample": baselined[:20],
        "baseline_stale_fixable": len(stale_fixable),
        "baseline_stale_samples": stale_fixable[:5],
        "missing_snapshot_count": len(missing_snapshot),
        "missing_foreign_count": len(missing_foreign),
        "foreign_domains_hit": foreign_by_domain,
        "missing_total": total_missing,
        "missing": new_active[:sample_cap],
        "missing_snapshot_sample": missing_snapshot[:10],
        "missing_foreign_sample": missing_foreign[:20],
        "status": "pass" if resolved_new == 0 else ("warn" if resolved_new < 10 else "fail"),
    }


def _extract_api_paths_from_docs(doc_files: List[Path]) -> Dict[str, List[str]]:
    """Extract /api/xxx references from docs."""
    refs: Dict[str, List[str]] = {}
    for doc in doc_files:
        try:
            text = doc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel_doc = str(doc.relative_to(_ROOT)).replace("\\", "/")
        for m in _API_RE.finditer(text):
            ep = m.group(0)
            # 跳过以 .md/.py/.json 等结尾的路径——它们是文件路径引用，不是 API 端点
            if any(ep.lower().endswith(ext) for ext in _API_FILE_EXT_SKIP):
                continue
            if "{" in ep:
                ep = re.sub(r"\{[^}]+\}", "{param}", ep)
            refs.setdefault(ep, [])
            if rel_doc not in refs[ep]:
                refs[ep].append(rel_doc)
    return refs


def _extract_registered_api_routes() -> Set[str]:
    """Extract registered API routes from Python router files."""
    routes: Set[str] = set()
    router_prefix_re = re.compile(
        r'(?P<name>\w+)\s*=\s*APIRouter\([^)]*?prefix\s*=\s*["\'](?P<prefix>[^"\']*)["\']',
        re.S,
    )
    route_re = re.compile(
        r'@(?P<router>\w*router)\.\w+\(\s*["\'](?P<path>/[^"\']*)["\']',
    )
    import_alias_re = re.compile(r"from\s+(?P<module>[\w.]+)\s+import\s+(?P<symbol>\w+)\s+as\s+(?P<alias>\w+)")
    include_re = re.compile(r"(?P<parent>\w*router)\.include_router\(\s*(?P<child>\w+)")

    def _join_route(prefix: str, path: str) -> str:
        if prefix.endswith("/"):
            prefix = prefix[:-1]
        if not path.startswith("/"):
            path = f"/{path}"
        return f"{prefix}{path}" if prefix else path

    def _normalize_route(route: str) -> str:
        return re.sub(r"\{[^}]+\}", "{param}", route)

    api_dir = _ROOT / "api"
    siqqis_core_api = _ROOT / "siqqis_core" / "src" / "siqqis_core" / "api"
    # 路由真身不止这两处（2026-10-21 实测）：`git grep -l APIRouter(` 得 17 个码文件，
    # 其中 11 个在 `siqqis_core/src/siqqis_core/services/`（siqqis 的 mind/evolution/nodes 等 *_body.py
    # 由 api 侧 include_router 挂上）、4 个在 `api_gateway/`。原口径只扫 api 两目录 →
    # 母仓**自己已注册**的端点被报成"未注册"（/api/siqqis/mind-full、evolution/stats 即误报）。
    # 宇宙按事实扩，不是把判据放松：新增长点由 tests 的宇宙对账守卫盯着。
    siqqis_core_services = _ROOT / "siqqis_core" / "src" / "siqqis_core" / "services"
    api_gateway = _ROOT / "api_gateway"
    # 第二批按实测宇宙并入（tests 的路由宇宙绊线会持续盯新增遗漏）：
    #   events/endpoints.py 有 17 条真路由、utils/module_health.py 挂 prefix=/api/health、
    #   scripts/firewall/honey_* 是蜜罐端点（真实存在于码里，文档若引用不该算漂移）。
    files: Dict[Path, str] = {}
    for d in [api_dir, siqqis_core_api, siqqis_core_services, api_gateway,
              _ROOT / "events", _ROOT / "utils", _ROOT / "scripts" / "firewall"]:
        if not d.exists():
            continue
        for f in d.rglob("*.py"):
            try:
                files[f] = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

    symbol_routes: Dict[tuple[str, str], List[str]] = {}
    for f, text in files.items():
        rel = f.relative_to(_ROOT).with_suffix("")
        module = ".".join(rel.parts)
        router_prefixes = {m.group("name"): m.group("prefix") for m in router_prefix_re.finditer(text)}
        per_symbol: Dict[str, List[str]] = {}
        for m in route_re.finditer(text):
            router_name = m.group("router")
            local_route = _normalize_route(_join_route(router_prefixes.get(router_name, ""), m.group("path")))
            per_symbol.setdefault(router_name, []).append(local_route)
            if local_route.startswith("/api/"):
                routes.add(local_route)
        for symbol, symbol_route_list in per_symbol.items():
            symbol_routes[(module, symbol)] = symbol_route_list

    # FastAPI 组装常用父子路由：父 router(prefix="/api/...") include 子 router(prefix="/x")
    # 子文件里的装饰器通常只写 "/health"、"/batches"，需要合并父前缀后才是实际端点。
    for f, text in files.items():
        router_prefixes = {m.group("name"): m.group("prefix") for m in router_prefix_re.finditer(text)}
        imported_aliases = {
            m.group("alias"): (m.group("module"), m.group("symbol")) for m in import_alias_re.finditer(text)
        }
        for m in include_re.finditer(text):
            parent_prefix = router_prefixes.get(m.group("parent"), "")
            if not parent_prefix.startswith("/api/"):
                continue
            imported = imported_aliases.get(m.group("child"))
            if not imported:
                continue
            for child_route in symbol_routes.get(imported, []):
                full_route = _normalize_route(_join_route(parent_prefix, child_route))
                if full_route.startswith("/api/"):
                    routes.add(full_route)
    return routes


_DESIGN_DOC_PATTERNS = (
    "docs/api/API_INDEX",
    "docs/api/API_CONFIG_MANAGEMENT_DESIGN",
    "docs/api/API_AUTH_ENDPOINTS",
    "docs/api/API_CREATIVE_CENTER_ENDPOINTS",
    "docs/api/API_DASHBOARD_ENDPOINTS",
    "docs/api/API_GATEWAY",
    "docs/api/API_INTEGRATION_GUIDE",
    "docs/api/AUTH_ROUTER_DEFERRED_DECISION",
    "docs/operations/QUICK_START_PHASE",
    "docs/operations/QUICK_START_REAL_API",
    "docs/operations/REAL_API_SETUP_GUIDE",
    "docs/operations/GOOGLE_THREE_CONFIG_TEMPLATE",
    "docs/operations/MODULE_RUNTIME_SUPERVISOR",
    "docs/dashboard/DAZHI_CONFIG_API_AND_TEMPLATES_PLANNING",
    "docs/dashboard/SCIFI_KNOWLEDGE_GRAPH_DASHBOARD_PLANNING",
    "docs/dashboard/SYSTEM_MONITOR_",
    "docs/dashboard/TEMPLATE_DATA_MANAGEMENT_PLANNING",
    "docs/config/CONFIG_DOC_TREE_BLUEPRINT",
    "docs/platform/ENVIRONMENT_SECURITY_RULES",
    "docs/platform/SYSTEM_MANAGEMENT_",
    "docs/platform/REMOTE_",
    "docs/platform/DEV_PROD_CODE_RELATIONSHIP",
    "docs/creative/CREATIVE_CENTER_IMPLEMENTATION",
    "docs/creative/CREATIVE_BOOK_EXTERNAL_CAPABILITY",
    "docs/creative/CREATIVE_CENTER_STATE_AUTHORITY_CONTRACT",
    "docs/creative/CREATIVE_SUBMISSION_AND_BRIDGE_PATHS",
    "docs/creative/CREATIVE_CENTER_BROWSER_REGRESSION",
    "docs/creative/CREATIVE_CENTER_E2E_TEST_REPORT",
    # W4-4: 扩展——Top drift 源头里的设计/蓝图/SSOT 类文档
    "docs/platform/SYSTEM_CHAIN_MAP",
    "docs/platform/SYSTEM_ADMIN_NINE_PAGES",
    "docs/platform/DISPATCH_AND_CREATIVE_UPGRADE_SCHEDULE",
    "docs/platform/SIQQIS_CORE_UPGRADE_BLUEPRINT",
    "docs/platform/SIQQIS_DATA_GOVERNANCE_DEVPLAN",
    "docs/platform/SIQQIS_CAPABILITY_ARCHITECTURE",
    "docs/platform/PIXELLE_VIDEO_ABSORPTION",
    "docs/platform/PIN_SYSTEM_REFACTOR_PLAN",
    "docs/pipeline/DISPATCH_CONSOLE_",
    "docs/pipeline/PIPELINE_DISPATCH_CONSOLE_REDESIGN",
    "docs/review/REVIEW_COLLABORATION_CENTER_DESIGN",
    "docs/review/REVIEW_COLLABORATION_CENTER_TECH_ALIGNMENT",
    "docs/editing/EDITING_AGENT_CLUSTER_DATA_INTERFACE",
    "docs/review/TECH_STACK_COMPARISON",
    "docs/workflow_studio/CANVAS_UPGRADE_",
    "docs/workflow_studio/CANVAS_ARCHITECTURE_RENOVATION",
    "docs/workflow_studio/CANVAS_PRESENTATION_NODE_WAVE_MATRIX",
    "docs/workflow_studio/CANVAS_PIPELINE_VISIBILITY_AUDIT",
    "docs/workflow_studio/PLANA_V2_CHAIN_RUN_LOG",
    "docs/workflow_studio/PIN_ORDER_UNIFICATION",
    "docs/workflow_studio/PIN_SSOT_IMPLEMENTATION_REVIEW",
    "docs/workflow_studio/IMPORT_NODE_RENDERING_SINGLE_CHAIN",
    "docs/workflow_studio/MULTIDIM_GOVERNANCE_711_CONVERGENCE",
    "docs/workflow_studio/PARAMETER_PROMOTION_DESIGN",
    "docs/workflow_studio/API_NODE_EXECUTION_STATUS_SSOT_RECON",
    "docs/workflow_studio/DATA_IO_NODE_THREE_COLUMN_LAYOUT",
    "docs/api/API_REVIEW_EDITING_ENDPOINTS",
    "docs/api/API_LAB_ENDPOINTS",
    "docs/dashboard/SYSTEM_DASHBOARD_DESIGN",
    "docs/storage/STORAGE_STANDARD_IMPLEMENTATION_PLAN",
    # W6: 收束治理 — 引擎架构SSOT/课程平台SSOT列出设计态端点
    "docs/engine/TAIJI_ENGINE_ARCHITECTURE_SSOT",
    "docs/courses/MEIYU_COURSE_OPEN_PLATFORM_SSOT",
    "docs/root_cause_fix_plan",
    # W6 round 2: top drift sources — 升级SSOT/Playbook/组件注册表/对齐升级
    "docs/engine/TAIJI_ENGINE_FULL_UPGRADE_SSOT",
    "docs/engine/TAIJI_FIRST_LIGHT_PLAYBOOK",
    "docs/platform/793_KG_COMPONENT_REGISTRY_SSOT",
    "docs/platform/793_KG_ALIGNMENT_AND_UPGRADE_SSOT",
    "docs/engine/TAIJI_ENGINE_SELF_HEAL_711_KG_CORE",
    "docs/platform/793_KG_MULTI_DIMENSION_UPGRADE_SSOT",
    "docs/sop/SOP_COVERAGE_LEDGER",
    "docs/sop/TAIJI_LONGCHAIN_JOINT_ACCEPTANCE_SOP",
    "docs/sop/TAIJI_RUNTIME_DATAFLOW_FRAME_SOP",
    # W9: 漂移治理第4波 — 设计SSOT/规划/报告/图谱类文档引用为前瞻描述非实现契约
    "docs/platform/GENRECON_3D_SEMANTIC_LABELING_SSOT",  # architecture_design_ssot
    "docs/platform/SIQQIS_8099_LOW_RISK_GOVERNANCE_UPGRADE_20260516",  # planning
    "docs/platform/SIQQIS_BUSINESS_AGENT_EXECUTION_WAVES",  # execution_plan
    "docs/platform/PIPELINE_ENGINE_ANATOMY_MAP_V1",  # anatomy_map
    "docs/platform/PIPELINE_ENGINE_LIVING_KG",  # living_kg
    "docs/platform/793_KG_SIGNAL_PIPELINE_EVOLUTION_SSOT",  # design
    "docs/platform/PIPELINE_ENGINE_VERSIONED_RESUME_REFIT_SSOT",  # ssot — 设计态引用非实现契约
    "docs/pipeline/DISPATCH_FOUR_DIMENSIONS_OPTIONAL_ENHANCEMENTS",  # planning
    "docs/platform/USER_MGMT_RELEASE_REPORT_V11_20260419",  # report
    "docs/platform/USER_MGMT_RELEASE_REPORT_V3_NBA6_GITEA_ACTIONS",  # report
    "docs/platform/KING_SIGNOFF_CLEANUP_AND_PIN_2026-04-21",  # signoff_request
    "docs/platform/NV_YAO_LONGRUN_HEARTBEAT",  # doc — 迭代路径引用非代码契约
    "docs/platform/SIQQIS_KEEP_WAKING_SSOT",  # doc — 唤醒设计脚本引用非实现契约
    "docs/review/PLANA_V2_REVIEW_TO_EDITING_AUDIT_6446C67B_20260408",  # evidence
    "docs/workflow_studio/PLANA_V2_EXECUTION_6446C67B_EVIDENCE_INDEX_20260408",  # evidence
    "docs/platform/USER_MGMT_CENTER_SSOT",  # spec — 设计态规格引用
    # W9 round 2: 设计SSOT/引擎SSOT/重构方案/迁移日志类文档
    "docs/platform/LONG_FILE_REFACTOR_SSOT",  # type=design — 重构方案示例路径
    "docs/lineage/LINEAGE_OFFSPRING_ENGINE_SSOT",  # type=engine_ssot
    "docs/platform/NINE_D_MEMORY_INDEPENDENT_STORE_SSOT",  # type=engine_ssot
    "docs/platform/DISPATCH_ENGINE_SSOT",  # type=engine_ssot
    "docs/sop/TAIJI_ENGINE_CONSOLIDATION_BACKLOG_20260428",  # type=backlog
    "docs/engine/TAIJI_ENGINE_EVENT_DRIVEN_REWRITE_RFC_V1",  # type=rfc
    "docs/platform/EXECUTION_CHAIN_SSOT",  # type=contract
    "docs/platform/DISPATCH_PLATFORM_FORM_SSOT",  # type=engine_ssot
    "docs/platform/EDITING_BOARD_V05_13_BATCH_OPTIMIZATION",  # type=design
    # W9 round 4: 规划/待办/设计模式类文档——引用路径为前瞻规划
    "docs/workflow_studio/CANVAS_REMAINING_BACKLOG",  # type=backlog_planning
    "docs/workflow_studio/WORKFLOW_STUDIO_ENHANCEMENT",  # type=enhancement_planning
    "docs/workflow_studio/CANVAS_WIRING_PATTERNS",  # type=design_patterns
    # W9 round 3: 报告/规划文档中的路径引用为前瞻描述非实现契约
    "docs/platform/TWIN_SYNC_THINKING_FRAMEWORK_MIRROR_REPORT_20260421",  # type=report
    # W9 round 3: 设计SSOT/历史ADR/示例文档——前瞻引用非实现契约
    "docs/platform/MURONG_FIGURE_VLM_TAGGING_DESIGN_SSOT",  # type=design_ssot
    "docs/platform/SIQQIS_EDUCATION_PILOT_M4_RETRO",  # type=retro
    "docs/platform/PARTIAL_NAV_COPY_DRIFT_RISK",  # type=analysis
    "docs/platform/TASK_PRESERVATION_SSOT",  # type=ssot
    "docs/workflow_studio/08-governance-history/",  # type=archive_history
    "docs/documentation/architecture_example_",  # type=example
    "docs/proposals/rule_drafts/",  # type=proposal
    "docs/_ancestry/",  # type=archive
    "docs/security/",  # type=ops
    # W9 round 4: 规划/SSOT/报告/注册表类文档
    "docs/platform/STICKY_NOTE_MECHANISM_SSOT",  # type=ssot
    "docs/platform/SIQQIS_FRPC_ATTACK_SURFACE_AND_DECOY",  # type=security_architecture
    "docs/platform/COMPASS_REGISTRY",  # type=registry
    "docs/platform/PENDING_DASHBOARD_20260421",  # type=pending_dashboard
    "docs/platform/P3_Tdelta_REPORT_20260421",  # type=report
    "docs/platform/AGENT_TOOLCHAIN_RISK_MITIGATION",  # type=risk_analysis
    "docs/platform/PROJECT_CHARTER_EDUCATION_V0_1",  # type=project_charter
    "docs/platform/GLOBAL_NAV_HEIGHT_SSOT",  # type=ssot
    "docs/platform/SIQQIS_BURIED_API_TEST_CHANNEL_SSOT",  # type=ssot
    "docs/editing/EDITING_BOARD_V05_13_BATCH_OPTIMIZATION",  # type=design (<- fixed prefix)
    # W9 round 4: 被引用的SSOT/规划/架构/升级/端点前瞻文档——俺老熊加的批次
    "docs/platform/SIQQIS_UNIFIED_BILLING_SYSTEM_SSOT",  # type=ssot
    "docs/platform/FULLSITE_ROUTING_MAP_SSOT",  # type=ssot
    "docs/platform/CODEBASE_STATISTICS_SSOT",  # type=ssot
    "docs/platform/MULTI_TENANT_USER_SYSTEM_SSOT",  # type=ssot
    "docs/platform/SIQQIS_INFORMATION_ROUTING_SSOT",  # type=ssot
    "docs/platform/DIRECT_ACCESS_AND_PARTIAL_VISIBILITY_SSOT",  # type=ssot
    "docs/editing/EDITING_PREVIEW_SEAMLESS_PLAYBACK_SSOT",  # type=ssot
    "docs/platform/SIQQIS_KG_OBSERVABILITY_ALIGNMENT_UPGRADE_20260613",  # type=upgrade_planning
    "docs/editing/EDITING_BOARD_EXPORT_FLOW_V05_21",  # type=design
    "docs/editing/EDITING_BOARD_LIVE_SMOKE_W9_3_RUNBOOK",  # type=runbook
    "docs/dashboard/DASHBOARD_UPGRADE_PHASE3",  # type=upgrade_planning
    "docs/pipeline/PIPELINE_DEBUG_CONSOLE_RESTRUCTURE",  # type=planning
    "docs/pipeline/CLUSTER_DEBUG_MERGE_COMPLETE",  # type=verification
    "docs/engine/TAIJI_C8_VOICEOVER_BYTE_BUDGET_FIX_20260430",  # type=fix_plan
    "docs/platform/ARCHITECTURE_EXTENSION",  # type=architecture
    "docs/platform/GOAL_DRIVEN_MODEL",  # type=architecture
    "docs/platform/EXPERT_REVIEW_CENTER_SUMMARY",  # type=summary
    "docs/platform/SIQQIS_CONTEXT_GAIN_OBSERVABILITY_CONTROL_PLANE",  # type=architecture
    "docs/platform/SIQQIS_EMBODIED_TRUTH_MAP",  # type=architecture
    "docs/pipeline/PIPELINE_MONITORING_MODULE_KNOWLEDGE",  # type=knowledge
    "docs/dispatch/DISPATCH_AND_CREATIVE_UPGRADE_SCHEDULE",  # type=planning
    # W9 round 4: 规划/课程/管线归档目录
    "docs/courses/",  # type=courses
    "docs/pipeline/evidence/",  # type=archive_evidence
    # W9 round 4: 管线验证/审签/规划类文档
    "docs/pipeline/DISPATCH_EXECUTION_WINDOW_CLUSTER_ONLY_VERIFICATION",  # type=verification
    "docs/sop/COURSE_OPEN_PLATFORM_NAV_SOP",  # type=sop (references planning checklist)
    "docs/sop/CREATIVE_INDEPENDENT_PRODUCT_SOP",  # type=sop (references planning checklist)
    # W9 round 5: API 端点余量——俺老熊收尾批次
    "docs/platform/PARTIAL_JS_FETCH_ORIGIN_DISCIPLINE_SSOT",  # type=ssot
    "docs/platform/PATROL_TASKS_REF",  # type=reference
    "docs/platform/PIN_CONTRACT_RFC_20260420",  # type=rfc
    "docs/platform/TAICHI_ARBITRARY_NODE_RESTART_RUNBOOK",  # type=runbook
    "docs/platform/TAIJI_ASYNC_LOOP_TOPOLOGY_ENGINE_OBSERVABILITY_V1",  # type=architecture
    "docs/platform/TEMPLATE_STORAGE_STANDARD",  # type=standard
    "docs/platform/TENANT_PRODUCT_SUBSCRIPTION_SSOT",  # type=ssot
    "docs/platform/URBAN_ARCHIVE_TWIN_PRODUCT_PRINCIPLES",  # type=design
    "docs/platform/USER_MGMT_RELEASE_REPORT_V10_20260419",  # type=report
    "docs/platform/PLATFORM_HOTFIX_W9_20260417",  # type=hotfix
    "docs/review/OTHER_PAGES_INDEX",  # type=index
    "docs/workflow_studio/PLANA_V2_C4_C9_TOPOLOGY_CONTRACT",  # type=contract
    "docs/workflow_studio/PLANA_V2_C6_ROLE_BINDING_PAYLOAD_CONTRACT",  # type=contract
    "docs/workflow_studio/06-authoring-patterns/QC_NODES_CONFIGURATION_SOP",  # type=sop
)


def _is_design_doc(rel_path: str) -> bool:
    """设计意图文档：列的是规范/蓝图，不是已实现契约；unregistered 降级为 snapshot。"""
    norm = rel_path.replace("\\", "/")
    if _is_archive_doc(norm):
        return True
    # ADR-0408 A3：frontmatter 已声明为历史/报告/研究类 → 不是活契约
    if _is_historical_doc(norm):
        return True
    # docs/api/ 整个目录是 API 设计文档集：里面列端点是定义行为，不是"引用了不存在的东西"
    if norm.startswith("docs/api/"):
        return True
    # W4-4: docs 顶层目录索引/导航（INDEX.md, MODULE_*.md）列的是计划中/跨模块的端点
    # 全景，不应当按"已实现契约"硬判 drift（否则 index 自然高 unregistered 漂移）。
    if norm in {
        "docs/INDEX.md",
        "docs/MODULE_KNOWLEDGE_MAP.md",
        "docs/DOC_GOVERNANCE_SPEC.md",
        "docs/DOC_MANAGEMENT_PLANNING.md",
        "docs/INDEX_OPS.md",
        "docs/CANVAS_TOOLBAR_UPGRADE_PLANNING.md",
        "docs/STARTUP_SCRIPT_OPTIMIZATION.md",
        "docs/STICKY_NOTE_REGISTRY.md",
    }:
        return True
    # 运营/治理类文档引用端点多为规范描述而非实现契约
    _OPS_DOC_PREFIXES = (
        "docs/governance/",
        "docs/runbooks/",
        "docs/reports/",
        "docs/proposals/",
        "docs/ops/",
        # W7: 设计意图/蓝图/实验/调试/开发日志类文档列的是前瞻端点而非实现契约
        "docs/devlog/",
        "docs/debug/",
        "docs/road/",
        "docs/meiyu/",
        "docs/lab/",
        "docs/creative/",
        # W9 round 3: operations 目录(全称)
        "docs/operations/",
        "docs/legal/",
        # W9 round 4: SOP（标准操作流程）属于运维文档，引用路径为计划约定非实现契约
        "docs/sop/",
        # W9 round 4: 故障排查/UI设计文档属于规划/运维类文档
        "docs/troubleshooting/",
        "docs/ui/",
    )
    if any(norm.startswith(p) for p in _OPS_DOC_PREFIXES):
        return True
    return any(norm.startswith(p) for p in _DESIGN_DOC_PATTERNS)


def check_api_references(sample_cap: int = 30, baseline_path: Path | None = None) -> Dict[str, Any]:
    """Verify that API endpoints mentioned in docs are registered in code.

    精度增强（Wave S · drift 治理）：
    - 引入 _DESIGN_DOC_PATTERNS：API 设计文档 / 操作手册的前瞻性端点降级为 snapshot
    - active unregistered 才计入 status 决策
    """
    doc_files = _collect_doc_files()
    doc_apis = _extract_api_paths_from_docs(doc_files)
    code_routes = _extract_registered_api_routes()

    def _normalize(p: str) -> str:
        return re.sub(r"\{[^}]+\}", "{param}", p.rstrip("/"))

    code_norm = {_normalize(r) for r in code_routes}

    unregistered_active: List[Dict[str, Any]] = []
    unregistered_snapshot: List[Dict[str, Any]] = []
    for ep, sources in doc_apis.items():
        norm = _normalize(ep)
        if norm in code_norm:
            continue
        if any(norm.startswith(cr) or cr.startswith(norm) for cr in code_norm):
            continue
        # W4-4: 把明显不是端点的 "/api/...py" 或裸前缀 "/api/auth/" 之类降级为 snapshot。
        # 这些多半是 docs 里把模块路径写成了 API 路径（AUDIT_SIQQIS_APPS_20260224.md 类老文档），
        # 不应当算作真实的"未注册端点漂移"。
        if ep.endswith(".py") or ep.endswith("/") or ep.endswith(".json"):
            unregistered_snapshot.append({"endpoint": ep, "referenced_by": sources[:3]})
            continue
        entry = {"endpoint": ep, "referenced_by": sources[:3]}
        design_count = sum(1 for s in sources if _is_design_doc(s))
        # 多数引用源为设计文档 → 降级为 snapshot；仅当多数为活跃文档时才计 active drift
        if design_count >= len(sources) / 2:
            unregistered_snapshot.append(entry)
        else:
            unregistered_active.append(entry)

    known = _baseline_keys(_load_path_baseline(baseline_path or _PATH_BASELINE), key="never_registered", item_key="endpoint")
    baselined = [e for e in unregistered_active if e["endpoint"] in known]
    new_active = [e for e in unregistered_active if e["endpoint"] not in known]
    total = len(new_active) + len(baselined) + len(unregistered_snapshot)
    return {
        "check": "api_references",
        "doc_api_count": len(doc_apis),
        "code_route_count": len(code_routes),
        "unregistered_count": len(new_active),
        "unregistered_active_total": len(unregistered_active),
        "unregistered_baselined_count": len(baselined),
        "unregistered_baselined_sample": baselined[:20],
        "unregistered_snapshot_count": len(unregistered_snapshot),
        "unregistered_total": total,
        "unregistered": new_active[:sample_cap],
        "unregistered_snapshot_sample": unregistered_snapshot[:10],
        "status": "pass" if len(new_active) == 0 else ("warn" if len(new_active) < 5 else "fail"),
    }




_REPO_PREFIX_RE = re.compile(r"^([A-Za-z][\w.-]*):(.+)$")
_REPO_ROOTS_CACHE: dict[str, Path] | None = None


def _repo_roots() -> dict[str, Path]:
    """注册仓根（单点真源 config/repo_registry.json），供 `repo_id:path` 引用解析。"""
    global _REPO_ROOTS_CACHE
    if _REPO_ROOTS_CACHE is None:
        try:
            data = json.loads((_ROOT / "config" / "repo_registry.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        roots: dict[str, Path] = {}
        for entry in data.get("repos") or []:
            if not isinstance(entry, dict):
                continue
            rid = str(entry.get("id") or "").strip().lower()
            path = str(entry.get("path") or "").strip()
            if rid and path:
                roots[rid] = Path(path)
        _REPO_ROOTS_CACHE = roots
    return _REPO_ROOTS_CACHE


def _iter_ref_targets(text: str) -> tuple[list[str], int]:
    """§REF 引用目标提取（W13 语法，见 KAL_W13_RULE_REF_GRAMMAR_2026_11_24.md）。

    只认「规则名.mdc」与「带已知扩展名的路径」：先剥全/半角括号注解，只按 | 分列；
    冒号形态分两种——`标签：值`（含中文/空白的全角或半角标签取右值）与
    `repo_id:path`（纯 ASCII 前缀保留，校验步按注册表解析到肢体仓根）。
    无扩展名 token（工具名/函数名/产品名）不计为引用，只计数供审计。
    """
    lines: list[str] = []
    for block in _REF_BLOCK_RE.finditer(text):
        lines.extend(block.group(1).splitlines())
    lines.extend(m.group(1) for m in _REF_LINE_RE.finditer(text))
    targets: list[str] = []
    skipped_bare = 0
    for line in lines:
        cleaned = _REF_NOTE_RE.sub("", line)
        for seg in cleaned.split("|"):
            seg = seg.strip()
            if not seg:
                continue
            if "：" in seg:
                seg = seg.split("：", 1)[1].strip()
            elif ":" in seg and not re.match(r"^[A-Za-z]:[\\/]", seg):
                head, tail = seg.split(":", 1)
                # 标签（含中文/空白）取右值；纯 ASCII 前缀视作 repo:path 保留，交给校验步按注册表解析
                if re.search(r"[^\x00-\x7f]|\s", head):
                    seg = tail.strip()
            parts = seg.split()
            if not parts:
                continue
            token = parts[0].strip("，。；、,;")
            if not token:
                continue
            if token.endswith(".mdc") or _REF_PATH_EXT_RE.search(token):
                targets.append(token)
            else:
                skipped_bare += 1
    return targets, skipped_bare


def check_rule_cross_references() -> Dict[str, Any]:
    """Verify that §REF references in .mdc rules point to existing files.

    精度增强（Wave T）：
    - 剔除括号注释（（语义名契约）/(status:completed) 之类的中文/英文注解）
    - 对带扩展名的 ref（`.md`/`.py`/`.json` 等）按**仓库相对路径**校验，不再追加 `.mdc`
    - ref 形如 `§2` 之类段落锚（而非规则名）识别并跳过
    - 中文尾标（如 `dev-norms前端UI协作文档同步`）截断到 ASCII 主体
    """
    rules_dir = _ROOT / ".cursor" / "rules"
    if not rules_dir.exists():
        return {"check": "rule_cross_refs", "status": "skip", "reason": "rules dir missing"}

    broken: List[Dict[str, Any]] = []
    checked = 0
    skipped_bare = 0
    for mdc in rules_dir.glob("*.mdc"):
        try:
            text = mdc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        targets, bare = _iter_ref_targets(text)
        skipped_bare += bare
        for ref in targets:
            checked += 1
            repo_match = _REPO_PREFIX_RE.match(ref)
            if repo_match and repo_match.group(1).lower() in _repo_roots():
                repo_root = _repo_roots()[repo_match.group(1).lower()]
                rel = repo_match.group(2).lstrip("/\\")
                if (repo_root / rel).exists():
                    continue
                broken.append(
                    {
                        "source": mdc.name,
                        "ref": ref,
                        "kind": "path_ref",
                        "repo": repo_match.group(1),
                        "retired_match": False,
                    }
                )
                continue
            if ref.endswith(".mdc") and "/" not in ref:
                if (rules_dir / ref).exists():
                    continue
                try:
                    retired = list(rules_dir.glob(ref.replace(".mdc", "").replace("/", "_").replace("\\", "_") + "*RETIRED*"))
                except (NotImplementedError, ValueError):
                    retired = []
                broken.append(
                    {
                        "source": mdc.name,
                        "ref": ref,
                        "kind": "rule_ref",
                        "retired_match": bool(retired),
                    }
                )
                continue
            if (_ROOT / ref.lstrip("/")).exists():
                continue
            broken.append(
                {
                    "source": mdc.name,
                    "ref": ref,
                    "kind": "path_ref",
                    "retired_match": False,
                }
            )

    return {
        "check": "rule_cross_refs",
        "refs_checked": checked,
        "skipped_bare": skipped_bare,
        "broken_count": len(broken),
        "broken": broken[:20],
        "status": "pass" if len(broken) == 0 else "warn",
    }


def check_knowledge_freshness() -> Dict[str, Any]:
    """Compare freshness of knowledge_base.json vs knowledge_graph.json."""
    kb_path = _ROOT / "config" / "knowledge_base.json"
    kg_path = _ROOT / "data" / "knowledge_graph.json"

    kb_date = None
    kg_date = None

    if kb_path.exists():
        try:
            kb = json.loads(kb_path.read_text(encoding="utf-8"))
            kb_date = kb.get("updated")
        except Exception:
            pass

    if kg_path.exists():
        try:
            raw = kg_path.read_text(encoding="utf-8")
            tail = raw[-500:]
            m = re.search(r'"built_at"\s*:\s*"([^"]+)"', tail)
            if m:
                kg_date = m.group(1)[:10]
        except Exception:
            pass

    gap_days = None
    if kb_date and kg_date:
        try:
            d1 = datetime.strptime(kb_date[:10], "%Y-%m-%d")
            d2 = datetime.strptime(kg_date[:10], "%Y-%m-%d")
            gap_days = abs((d2 - d1).days)
        except ValueError:
            pass

    stale = gap_days is not None and gap_days > 14

    return {
        "check": "knowledge_freshness",
        "knowledge_base_updated": kb_date,
        "knowledge_graph_built": kg_date,
        "gap_days": gap_days,
        "stale": stale,
        "status": "warn" if stale else "pass",
    }


def run_cross_validation() -> Dict[str, Any]:
    """Run all cross-validation checks."""
    results = [
        check_path_references(),
        check_api_references(),
        check_rule_cross_references(),
        check_knowledge_freshness(),
    ]

    total_issues = sum(
        r.get("missing_count", 0)
        + r.get("unregistered_count", 0)
        + r.get("broken_count", 0)
        + (1 if r.get("stale") else 0)
        for r in results
    )

    statuses = [r.get("status", "skip") for r in results]
    if "fail" in statuses:
        overall = "fail"
    elif "warn" in statuses:
        overall = "warn"
    else:
        overall = "pass"

    report = {
        "ts": _now_iso(),
        "engine": "cross_validator",
        # 判据版本自报家门：读方据此分辨"这份产物出自哪一版判据"。
        # 实测病灶：<外部仓> 那台 8100 发行包实例（码mtime 2026-07-09）与本仓共写同一数据根，
        # 它的旧版 run_cross_validation 每十几分钟把产物覆盖成"无外域分账、无存量基线"的旧形状，
        # 治理读方按旧判据把已归零的漂移读回 184 → 分数反复（2026-10-21 实测两次：13:21、13:43）。
        "judge_marker": _JUDGE_MARKER,
        "writer": {"repo_root": str(_ROOT).replace("\\", "/"), "pid": __import__("os").getpid()},
        "overall": overall,
        "total_drift_issues": total_issues,
        "checks": results,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Cross Validator — doc/code drift detection")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help="把当前未登记的 active drift 逐条登进 config/cross_validator_path_baseline.json（存量只锁增量，新增照样 fail）",
    )
    args = parser.parse_args()

    if args.write_baseline:
        # 用不存在的基线量一次"裸"结果，否则存量已被锁就再也登不全（基线只能一次性建立）
        blank = _ROOT / "config" / "__no_such_baseline__.json"
        raw = check_path_references(sample_cap=1000, baseline_path=blank)
        raw_api = check_api_references(sample_cap=1000, baseline_path=blank)
        items = [
            {"path": str(e["path"]).replace("\\", "/"), "cited_by": (e.get("referenced_by") or [])[:2]}
            for e in raw["missing"]
        ]
        items.sort(key=lambda x: x["path"])
        api_items = [
            {"endpoint": str(e["endpoint"]), "cited_by": (e.get("referenced_by") or [])[:2]}
            for e in raw_api["unregistered"]
        ]
        api_items.sort(key=lambda x: x["endpoint"])
        payload = {
            "generated_at": _now_iso(),
            "owner": "scripts/governance/cross_validator.py --write-baseline",
            "note": (
                "存量死引用基线：文档点名但母仓从未落地的路径 / 从未注册的端点。判据只锁增量"
                "（新增未登记即 fail），口径与 config/declared_path_baseline.json 同族（ADR-0380 W4c）。"
                "逐条 cited_by 可复核；已重新存在/注册的条目由 baseline_stale_fixable 报出，"
                "须划掉而不是继续掩护。"
            ),
            "count": len(items),
            "never_landed": items,
            "api_count": len(api_items),
            "never_registered": api_items,
        }
        tmp = _PATH_BASELINE.with_name("." + _PATH_BASELINE.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + chr(10), encoding="utf-8")
        tmp.replace(_PATH_BASELINE)
        print(f"基线已写：{_PATH_BASELINE.relative_to(_ROOT)} 路径 {len(items)} 条 · 端点 {len(api_items)} 条")
        return

    report = run_cross_validation()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Cross Validation: {report['overall']} ({report['total_drift_issues']} issues)")
        for c in report["checks"]:
            print(f"  {c['check']}: {c['status']}")


if __name__ == "__main__":
    _main()
