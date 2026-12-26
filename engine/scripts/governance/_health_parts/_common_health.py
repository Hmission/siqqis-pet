"""
治理健康检查脚本（Governance Health Check）。

读取 config/governance_policy.json 策略卡，逐项执行检查，输出结构化报告。
守护进程定时调用此脚本，也可手动运行。

用法：
  python scripts/governance/governance_health_check.py --quick   # 快检（< 5s）
  python scripts/governance/governance_health_check.py --full    # 全检（< 30s）
  python scripts/governance/governance_health_check.py --json    # JSON 格式输出

quick 模式含长短链协同探针：`supervision_alerts_stream`（獬豸督查 JSONL）、`governance_telemetry_freshness`（谛听质检/ cursor_health 新鲜度）。

UI / 模板 / static/css 变更的「是否已附浏览器证据包」轻量信号见 `scripts/governance/spot_check_auto.py` 的 `WARN_UI`（非 fail）；周趋势与 return 可选字段约定见 `docs/platform/GOVERNANCE_RETURN_TELEMETRY_SSOT.md`。本脚本不内联解析该 WARN，以免扩大 health 核心逻辑面（Wave 71 文档级挂钩）。

修改前置条件:
- 调整 `chain_execution_stability` 输出前先确认 `latest_check.json` 与 `/api/siqqis/execution-stability` 兼容（含 `missing_core_detail` / `missing_core_reasons`）
- 新增治理开关或回滚条件前先同步 `config/governance_policy.json`

修改约束:
- `execution_stability_packet` 仍是具身治理唯一 SSOT，健康检查只读镜像与链路落盘
- 本脚本只输出 rollout/rollback 判定，不直接执行 destructive rollback
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# BASE_DIR injected by __init__.py as _PROJECT_ROOT; skip auto-compute
BASE_DIR = Path(_PROJECT_ROOT)
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.thinking.thinking_framework_pulse import suggest_for_context

try:  # ADR-0007.2 L1
    from siqqis_core import binds
except Exception:  # pragma: no cover

    def binds(**_kwargs):
        def _identity(fn):
            return fn

        return _identity


try:
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _get_data_root

    DATA_ROOT = _get_data_root()
except Exception:
    DATA_ROOT = BASE_DIR / "data"

from scripts.governance.governance_dformat import text_has_dformat_version_marker
from scripts.governance.governance_health_runtime_support import (
    check_execution_stability_health as _runtime_check_execution_stability_health,
    check_memory_bus_health as _runtime_check_memory_bus_health,
    check_rule_conflicts as _runtime_check_rule_conflicts,
    check_runtime_contract as _runtime_check_runtime_contract,
    check_thinking_audit as _runtime_check_thinking_audit,
    _has_actionable_execution_drift as _runtime_has_actionable_execution_drift,
    _load_recent_execution_stability_records as _runtime_load_recent_execution_stability_records,
)
from scripts.governance.governance_health_chain_checks import (
    check_chain_completeness,
    check_chain_continuity,
)
from scripts.governance.uncommitted_changes_core import (
    collect_uncommitted_changes_metrics,
    matches_exclude as _matches_exclude,
)
from scripts.governance.workspace_growth_scanner import classify_workspace_growth, scan_workspace_growth
from scripts.governance.governance_health_surface_checks import (
    check_evaluation_surface_matrix,
    check_task_handle_contract,
    _parse_iso_utc,
)
from scripts.governance import governance_health_surface_checks as _surface_checks
from scripts.governance.governance_health_misc_checks import (
    check_plan_digest_index,
    check_confidence_calibration,
    check_unknown_unknowns,
    check_engine_codex_health,
)
from scripts.governance.governance_health_format import format_text_report
from scripts.governance.governance_health_pulse_closure import (
    refresh_execution_stability_pulse as _refresh_execution_stability_pulse,
    sync_latest_check_to_nas as _sync_latest_check_to_nas,
)

MAIN_BRIDGE_INDEX_SPEC = _surface_checks.MAIN_BRIDGE_INDEX_SPEC
ROUTING_STATE_FILE = _surface_checks.ROUTING_STATE_FILE
ROUTING_SESSION_STATE_DIR = _surface_checks.ROUTING_SESSION_STATE_DIR
SESSION_RUNTIME_ROOT = _surface_checks.SESSION_RUNTIME_ROOT


def check_main_bridge_index_sampling(policy: Dict) -> Dict:
    """Facade wrapper kept for tests and legacy monkeypatch callers."""
    _surface_checks.MAIN_BRIDGE_INDEX_SPEC = MAIN_BRIDGE_INDEX_SPEC
    _surface_checks.ROUTING_STATE_FILE = ROUTING_STATE_FILE
    _surface_checks.ROUTING_SESSION_STATE_DIR = ROUTING_SESSION_STATE_DIR
    _surface_checks.SESSION_RUNTIME_ROOT = SESSION_RUNTIME_ROOT
    _surface_checks.check_evaluation_surface_matrix = check_evaluation_surface_matrix
    _surface_checks.check_task_handle_contract = check_task_handle_contract
    return _surface_checks.check_main_bridge_index_sampling(policy)


POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"
DEFAULT_FILE_LINE_EXCLUDES = (
    "data/debug_snapshots/*",
    "data/session_runtime/*",
    "data/session_memory/*",
    # ADR-0406 R2：构建产物不是人类代码。output/ 全量被 .gitignore 忽略（tracked=0），
    # 实测 xref-*.html 7654 行被当行数债——量具量错对象。阈值不动，只纠扫描面。
    "output/*",
    # 2026-10-20 治理低分修复 W4.6：与 capability_scanner.SKIP_ROOT_DIRS、
    # import_graph_audit.TOP_SKIP 同口径——母仓隔离副本、外部源码快照、临时区都不是
    # 「母仓运行模块」，计入行数债会把同一份文件的双胞胎各记一笔 debt；
    # 母仓真实大文件（scripts/governance/_health_parts/_checks.py 等）仍照记。
    "body-context-isolation/*",
    "third_party/*",
    "tmp/*",
)
RESULTS_DIR = DATA_ROOT / "governance"

# ADR-0406 R1：skip 三分类（按操作员下一步动作切）。
#   not_applicable — 不做事（形态不要求测）
#   missing        — 造实体（子系统/注册表/仪器模块/依赖不存在）
#   unmeasured     — 跑测量（实体在，本轮没得到读数）
# 未声明 skip_kind 的 skip = 含义不明 = 仪器缺陷，归一为 warn（不制造恒红，但也绝不静默）。
SKIP_KINDS = ("not_applicable", "missing", "unmeasured")


def normalize_skip_triage(results: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """对全检结果统一做 skip 病因归一（ADR-0406 R1）。

    Returns:
        (normalized_results, triage)：triage =
        {"skip_breakdown": {kind: n..., "undeclared": n},
         "capability_gaps": [{check, reason}], "measurement_gaps": [{check, reason}]}
    """
    breakdown: Dict[str, int] = {k: 0 for k in SKIP_KINDS}
    breakdown["undeclared"] = 0
    capability_gaps: List[Dict[str, str]] = []
    measurement_gaps: List[Dict[str, str]] = []

    for r in results:
        if r.get("status") != "skip":
            continue
        kind = str(r.get("skip_kind") or "")
        if kind not in SKIP_KINDS:
            breakdown["undeclared"] += 1
            r["skip_kind"] = "undeclared"
            r["status"] = "warn"
            r["message"] = (
                f"skip 未分诊（ADR-0406 R1）：{r.get('message') or r.get('detail') or r.get('reason') or '无病因声明'}"
                " → 该读数含义不明，按仪器缺陷计 warn"
            )
            r["fix_hint"] = "补 skip_kind ∈ {not_applicable, missing, unmeasured}"
            continue
        breakdown[kind] += 1
        reason = str(r.get("message") or r.get("detail") or r.get("reason") or "")
        if kind == "missing":
            capability_gaps.append({"check": str(r.get("check") or "?"), "reason": reason[:200]})
        elif kind == "unmeasured":
            measurement_gaps.append({"check": str(r.get("check") or "?"), "reason": reason[:200]})

    return results, {
        "skip_breakdown": breakdown,
        "capability_gaps": capability_gaps,
        "measurement_gaps": measurement_gaps,
    }
SOVEREIGNTY_SPEC = BASE_DIR / "docs" / "platform" / "SIQQIS_AGENT_SOVEREIGNTY_ACCEPTANCE_SPEC.md"

# ── SSOT Fix Routing 元规则（GOVERNANCE_FIX_SSOT_ROUTING.md · 2026-05-11）──
# 每个 check 对应的权威修复主产地（fix_anchor），注入到 latest_check.json 每条结果中。
_FIX_ANCHOR_ROUTING: Dict[str, Dict] = {
    "governance_telemetry_freshness": {
        "fix_anchor_primary": "scripts/agent/agent_router_hooks.py DEFERRED_HOOKS",
        "fix_anchor_secondary": "scripts/hooks/__init__.py thinking_chain_audit注册",
        "fix_anchor_layer": "engine_code",
    },
    "file_lines": {
        "fix_anchor_primary": ".cursor/rules/code-hygiene.mdc §5_BIG_FILE_HARD_CONSTRAINT",
        "fix_anchor_secondary": "*/manifest.py known_pitfalls",
        "fix_anchor_layer": "rule_doc",
    },
    "manifest_711": {
        "fix_anchor_primary": "scripts/governance/calc_711_maturity.py score_dimension",
        "fix_anchor_secondary": "*/manifest.py capabilities_711",
        "fix_anchor_layer": "engine_code",
    },
    "711_maturity_score": {
        "fix_anchor_primary": "scripts/governance/calc_711_maturity.py self_program/_get_d3_change_quality",
        "fix_anchor_secondary": "docs/platform/PARTY_BUILDING_711_SPEC.md §9.2",
        "fix_anchor_layer": "engine_code",
    },
    "log_health": {
        "fix_anchor_primary": "utils/writer_liveness.py WRITER_REGISTRY",
        "fix_anchor_secondary": "data/_governance/WRITER_LIVENESS_REGISTRY_SSOT.md",
        "fix_anchor_layer": "observability_ssot",
    },
    "chain_continuity": {
        "fix_anchor_primary": "data/cip_baseline.json (rebaseline) + scripts/governance/governance_health_chain_checks.py",
        "fix_anchor_secondary": "scripts/governance/cip_lock_health_monitor.py",
        "fix_anchor_layer": "engine_code",
    },
    "uncommitted_changes": {
        "fix_anchor_primary": ".cursor/rules/git-workflow.mdc §UNCOMMITTED_OWNERSHIP_ALARM",
        "fix_anchor_secondary": "scripts/governance/governance_health_check.py check_uncommitted_changes",
        "fix_anchor_layer": "rule_doc",
    },
}

# ─── ORDER-OBSERVABILITY-WRITER-003（2026-04-22 后夜 hei-xiong-jing）升级 ───
# 历史：此处为硬编码 set `EVENT_DRIVEN_STALE_LOGS`，仅二元白名单语义。
# 升级：分类法迁移至 `utils/writer_liveness.py::WRITER_REGISTRY`（SSOT）。
#       本文件保留 `EVENT_DRIVEN_STALE_LOGS` 作为向后兼容视图（frozenset），
#       但 stale 判定改走 `get_stale_threshold_hours` 以获得 kind-aware 阈值。
# 外部引用（本模块外仅测试契约文件使用）：
#   tests/platform/test_governance_log_health.py
try:
    from utils.writer_liveness import (  # type: ignore
        WriterKind,
        get_stale_threshold_hours,
        get_writer_kind,
        get_event_driven_paths,
    )

    _WRITER_REGISTRY_AVAILABLE = True
except Exception:  # pragma: no cover - 异常降级（registry 模块缺失时回退旧 set）
    _WRITER_REGISTRY_AVAILABLE = False
    WriterKind = None  # type: ignore

    def get_stale_threshold_hours(rel_path: str, default_hours: float):  # type: ignore
        return None if rel_path in _FALLBACK_EVENT_DRIVEN else float(default_hours)

    def get_writer_kind(rel_path: str):  # type: ignore
        return None

    _FALLBACK_EVENT_DRIVEN = {
        "data/king_evolution/lineage.jsonl",
        "data/governance/8099_change_events.jsonl",
        "data/governance/log_alerts.jsonl",
        "logs/runtime_gate.jsonl",
        "logs/subprocess_popup_tracker.jsonl",
        "logs/execution_stability_packets.jsonl",
    }

    def get_event_driven_paths():  # type: ignore
        return frozenset(_FALLBACK_EVENT_DRIVEN)


# 向后兼容视图：仍有契约测试按名字断言。现在它是"派生产物"而非 SSOT。
EVENT_DRIVEN_STALE_LOGS = get_event_driven_paths()

# ─── ORDER-OBSERVABILITY-WRITER-004（2026-04-22 zhuo-mu-niao 扩）─ probe 双维度 ───
# stale 判定之后再查 owner 进程存活性 · 两维合并做 severity 联合升级：
#   stale + probe_dead    → level="error"（真死 · 升级）
#   stale + probe_alive   → level="info" （writer 活着暂无事件 · 降级）
#   stale + probe_unknown → level="warn" （psutil 不可用 · 维持默认）
#   stale + probe_na      → level="warn" （未声明 owner · 维持默认）
try:
    from scripts.governance.writer_liveness_probe import (  # type: ignore
        probe_writer as _probe_writer,
        PROBE_ALIVE as _PROBE_ALIVE,
        PROBE_DEAD as _PROBE_DEAD,
        PROBE_UNKNOWN as _PROBE_UNKNOWN,
        PROBE_NA as _PROBE_NA,
    )

    _WRITER_PROBE_AVAILABLE = True
except Exception:  # pragma: no cover - probe 模块缺失时保守走 unknown
    _WRITER_PROBE_AVAILABLE = False
    _PROBE_ALIVE, _PROBE_DEAD, _PROBE_UNKNOWN, _PROBE_NA = "alive", "dead", "unknown", "n/a"

    def _probe_writer(rel_path: str, use_cache: bool = True):  # type: ignore
        return {"rel_path": rel_path, "probe_status": _PROBE_UNKNOWN, "reason": "probe_module_missing"}


def _level_for_stale(probe_status: Optional[str]) -> str:
    """stale + probe_status 联合 severity（ORDER-004 · 单点函数便于契约测）。"""
    if probe_status == _PROBE_DEAD:
        return "error"
    if probe_status == _PROBE_ALIVE:
        return "info"
    return "warn"


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(BASE_DIR)).replace("\\", "/")
    except ValueError:
        return str(path)


# Ensure project root on path for storage bridge import
import sys

sys.path.insert(0, str(BASE_DIR))
from utils.env_bootstrap import bootstrap

bootstrap(verbose=False)
from database.storage_bridge import storage

from siqqis_core.services.kernel_orrery_service import (
    bridge_health_score,
    build_capability_genome,
    evolution_history_metrics_from_genome,
)

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "governance_health_check",
            "type": "script",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "config/governance_policy.json"},
            "upstream": ["config/governance_policy.json"],
            "downstream": ["data/governance/governance_report.json"],
        }
    ],
}

# =============================================================
# 策略卡加载
# =============================================================


def load_policy() -> Dict[str, Any]:
    """加载治理策略卡。"""
    if not POLICY_FILE.exists():
        print(f"[ERROR] 策略卡不存在: {POLICY_FILE}")
        return {"rules": {}}
    with open(POLICY_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _embodied_rollout_rule(policy: Dict[str, Any]) -> Dict[str, Any]:
    rule = dict((policy.get("rules") or {}).get("embodied_rollout") or {})
    return {
        "enabled": bool(rule.get("enabled", False)),
        "phase": str(rule.get("phase", "disabled") or "disabled"),
        "required_execution_fields": list(rule.get("required_execution_fields") or []),
        "required_feedback_type": str(rule.get("required_feedback_type", "") or ""),
        "feedback_hours": int(rule.get("feedback_hours", 24) or 24),
        "rollback_on_missing_core": bool(rule.get("rollback_on_missing_core", True)),
        "rollback_on_feedback_gap": bool(rule.get("rollback_on_feedback_gap", True)),
    }


def _extract_embodied_posture(packet: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(packet, dict):
        return {}
    embodied = packet.get("embodied")
    if isinstance(embodied, dict) and embodied:
        return embodied
    summary = packet.get("summary") or {}
    posture = summary.get("embodied_posture") or packet.get("embodied_posture") or {}
    return posture if isinstance(posture, dict) else {}


def _missing_embodied_fields(embodied: Dict[str, Any], required_fields: List[str]) -> List[str]:
    if not required_fields:
        return []
    return [field for field in required_fields if not embodied.get(field)]


def _recent_feedback_count(feedback_type: str, hours: int) -> int:
    if not feedback_type:
        return 0
    try:
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()
        rows = svc.get_feedback(feedback_type=feedback_type, hours=hours, limit=20)
        return len(rows)
    except Exception:
        return 0


def _compress_embodied_rollout_view(embodied: Dict[str, Any]) -> Dict[str, Any]:
    if not embodied:
        return {}
    result = {
        "love_core": {
            "state": str(((embodied.get("love_core") or {}).get("state", "")) or ""),
        },
        "emotion_posture": {
            "label": str(((embodied.get("emotion_posture") or {}).get("label", "")) or ""),
        },
        "self_mirror": {
            "selected_mirror": str(((embodied.get("self_mirror") or {}).get("selected_mirror", "")) or ""),
        },
        "recovery_status": {
            "status": str(((embodied.get("recovery_status") or {}).get("status", "")) or ""),
            "needs_recovery": bool((embodied.get("recovery_status") or {}).get("needs_recovery")),
        },
        "old_wounds": {
            "open_count": int(((embodied.get("old_wounds") or {}).get("open_count", 0)) or 0),
        },
        "cerebellum_loop": {
            "health": str(((embodied.get("cerebellum_loop") or {}).get("health", "")) or ""),
        },
        "specialist_projection": {
            "specialist_id": str(((embodied.get("specialist_projection") or {}).get("specialist_id", "")) or ""),
        },
    }
    pulse = embodied.get("proprioceptive_pulse")
    if pulse and isinstance(pulse, dict):
        result["proprioceptive_pulse"] = {
            k: pulse[k]
            for k in (
                "v",
                "p",
                "l",
                "c",
                "t",
                "g",
                "s",
                "body_feeling",
                "ts",
                "trust_policy",
                # 真实度契约字段：削掉它们，读侧就无从分辨实测/推导/缺测，只能回补默认值。
                "measurement_quality",
                "growth_observation",
                "projection_freshness",
                "status_tone",
                "partial",
                # 成长证据族：页面成长行与"正向证据/债项/不完整来源"三分口径全靠这几个键，
                # 削掉后读侧只剩 g 一个裸数，无法区分"无新增"与"缺测"（契约 §一）。
                "growth_summary",
                "growth_components",
                "growth_partial_sources",
                "growth_verified_evidence",
            )
            if k in pulse
        }
    return result


# =============================================================
# 各项检查实现
# =============================================================
