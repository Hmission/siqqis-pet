"""统一评估面 / TaskHandle / 主桥指数采样三大合同检查（surface 层）。

从 governance_health_check.py 拆出。外部接口：
- check_evaluation_surface_matrix(policy)
- check_task_handle_contract(policy)
- check_main_bridge_index_sampling(policy)
- _parse_iso_utc(s)（其它模块亦有使用）

含以下只读采样 helper，负责把路由状态/会话运行时投影为「MBI 指数」：
- _sample_handoff_packets / _sample_progress_cards / _sample_task_handle_views
- _sample_evaluation_task_handle_aggregation
- _build_main_bridge_index_snapshot
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _get_data_root, get_session_runtime_root as _get_session_runtime_root

    DATA_ROOT = _get_data_root()
    SESSION_RUNTIME_ROOT = _get_session_runtime_root()
except Exception:
    DATA_ROOT = BASE_DIR / "data"
    SESSION_RUNTIME_ROOT = BASE_DIR / "data" / "session_runtime"

EVALUATION_SURFACE_SPEC = BASE_DIR / "docs" / "platform" / "SIQQIS_UNIFIED_EVALUATION_SURFACE_EXECUTION_PLAN.md"
EVALUATION_SURFACE_REQUIRED_SECTIONS = (
    "## 七、EvaluationSurfaceMatrix 合同定义",
    "### 7.1 最小矩阵（Wave 72-1 落地版）",
    "### 7.4 任务类型判定锚点",
    "### 7.5 主链消费入口",
)
EVALUATION_SURFACE_REQUIRED_TASK_TYPES = (
    "代码变更",
    "状态契约 / 工作流契约",
    "路由治理 / 主权链",
    "纯文档 / 规划",
    "浏览器 / 前端交付",
    "多模态 / 内容质量",
)
EVALUATION_SURFACE_REQUIRED_REFERENCES = (
    "spot_check_auto.py",
    "workflow_contract_validator.py",
    "test_agent_router_ownership.py",
    "doc_governance_sync.py",
    "browser-debug.mdc",
    "quality_control/validators/*",
)
EVALUATION_SURFACE_REQUIRED_ENTRYPOINTS = (
    "governance_health_check.py",
    "`return`",
    "`PATROL` / 母图摘要",
)
TASK_HANDLE_SPEC = BASE_DIR / "docs" / "platform" / "SIQQIS_TASK_HANDLE_UNIFICATION_EXECUTION_PLAN.md"
TASK_HANDLE_REQUIRED_SECTIONS = (
    "## 七、TaskHandle 合同定义",
    "### 7.1 最小结构",
    "### 7.4 主链只读摘要",
    "### 2.4 当前主链消费入口（Wave 72-2）",
)
TASK_HANDLE_REQUIRED_LAYERS = (
    "定位层",
    "主权层",
    "执行层",
    "工作区层",
)
TASK_HANDLE_REQUIRED_REFERENCES = (
    "build_control_plane_snapshot()",
    "governance_health_check.py",
    "activation-first",
    "execution_id",
    "session_id",
    "git_worktree_root",
)
MAIN_BRIDGE_INDEX_SPEC = BASE_DIR / "docs" / "platform" / "SIQQIS_MAIN_BRIDGE_INDEX_SAMPLING_EXECUTION_PLAN.md"
MAIN_BRIDGE_INDEX_REQUIRED_SECTIONS = (
    "## 三、输出格式",
    "## 四、MBI 采样合同",
    "### 4.1 指数口径与门槛",
    "### 4.2 最小证据路径",
    "### 4.3 治理入口",
)
MAIN_BRIDGE_INDEX_REQUIRED_REFERENCES = (
    "governance_health_check.py",
    "MBI-H",
    "MBI-P",
    "MBI-E",
    "MBI-T",
    "HandoffMinPack",
    "ProgressCard",
    "EvaluationSurfaceMatrix",
    "TaskHandle",
)
ROUTING_STATE_FILE = DATA_ROOT / "king_evolution" / "agent_routing_state.json"
ROUTING_SESSION_STATE_DIR = DATA_ROOT / "king_evolution" / "sessions"
# SESSION_RUNTIME_ROOT — 已在上方 try/except 中通过 get_session_runtime_root() 初始化为本地路径（ADR-0232）
MAX_ROUTER_SESSION_STATE_SAMPLES = 200
MAX_PROGRESS_CARD_SCAN = 500


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(BASE_DIR)).replace("\\", "/")
    except ValueError:
        return str(path)


def _extract_frontmatter_version(raw: str) -> str:
    match = re.search(r'^\s*version:\s*"([^"]+)"', raw, flags=re.MULTILINE)
    return match.group(1) if match else "unknown"


def check_evaluation_surface_matrix(policy: Dict) -> Dict:
    path = EVALUATION_SURFACE_SPEC
    if not path.exists():
        return {
            "check": "evaluation_surface_matrix",
            "status": "fail",
            "message": "统一评估面 SSOT 缺失",
            "path": _display_path(path),
            "missing_sections": list(EVALUATION_SURFACE_REQUIRED_SECTIONS),
            "missing_task_types": list(EVALUATION_SURFACE_REQUIRED_TASK_TYPES),
            "missing_references": list(EVALUATION_SURFACE_REQUIRED_REFERENCES),
            "missing_entrypoints": list(EVALUATION_SURFACE_REQUIRED_ENTRYPOINTS),
        }

    raw = path.read_text(encoding="utf-8", errors="replace")
    missing_sections = [item for item in EVALUATION_SURFACE_REQUIRED_SECTIONS if item not in raw]
    missing_task_types = [item for item in EVALUATION_SURFACE_REQUIRED_TASK_TYPES if item not in raw]
    missing_references = [item for item in EVALUATION_SURFACE_REQUIRED_REFERENCES if item not in raw]
    missing_entrypoints = [item for item in EVALUATION_SURFACE_REQUIRED_ENTRYPOINTS if item not in raw]

    missing_parts = []
    if missing_sections:
        missing_parts.append(f"sections={len(missing_sections)}")
    if missing_task_types:
        missing_parts.append(f"task_types={len(missing_task_types)}")
    if missing_references:
        missing_parts.append(f"references={len(missing_references)}")
    if missing_entrypoints:
        missing_parts.append(f"entrypoints={len(missing_entrypoints)}")

    if missing_parts:
        status = "fail"
        message = "统一评估面矩阵缺关键项: " + ", ".join(missing_parts)
    else:
        status = "pass"
        message = "统一评估面矩阵完整，主链消费入口已对齐"

    return {
        "check": "evaluation_surface_matrix",
        "status": status,
        "message": message,
        "path": _display_path(path),
        "doc_version": _extract_frontmatter_version(raw),
        "task_types_total": len(EVALUATION_SURFACE_REQUIRED_TASK_TYPES),
        "missing_sections": missing_sections,
        "missing_task_types": missing_task_types,
        "missing_references": missing_references,
        "missing_entrypoints": missing_entrypoints,
    }


def check_task_handle_contract(policy: Dict) -> Dict:
    path = TASK_HANDLE_SPEC
    if not path.exists():
        return {
            "check": "task_handle_contract",
            "status": "fail",
            "message": "TaskHandle SSOT 缺失",
            "path": _display_path(path),
            "missing_sections": list(TASK_HANDLE_REQUIRED_SECTIONS),
            "missing_layers": list(TASK_HANDLE_REQUIRED_LAYERS),
            "missing_references": list(TASK_HANDLE_REQUIRED_REFERENCES),
        }

    raw = path.read_text(encoding="utf-8", errors="replace")
    missing_sections = [item for item in TASK_HANDLE_REQUIRED_SECTIONS if item not in raw]
    missing_layers = [item for item in TASK_HANDLE_REQUIRED_LAYERS if item not in raw]
    missing_references = [item for item in TASK_HANDLE_REQUIRED_REFERENCES if item not in raw]

    missing_parts = []
    if missing_sections:
        missing_parts.append(f"sections={len(missing_sections)}")
    if missing_layers:
        missing_parts.append(f"layers={len(missing_layers)}")
    if missing_references:
        missing_parts.append(f"references={len(missing_references)}")

    if missing_parts:
        status = "fail"
        message = "TaskHandle 合同缺关键项: " + ", ".join(missing_parts)
    else:
        status = "pass"
        message = "TaskHandle 合同完整，主链只读摘要入口已对齐"

    return {
        "check": "task_handle_contract",
        "status": status,
        "message": message,
        "path": _display_path(path),
        "doc_version": _extract_frontmatter_version(raw),
        "layer_count": len(TASK_HANDLE_REQUIRED_LAYERS),
        "missing_sections": missing_sections,
        "missing_layers": missing_layers,
        "missing_references": missing_references,
    }


def _read_json_dict(path: Path) -> Dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (json.JSONDecodeError, OSError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _iter_router_states() -> List[Tuple[Path, Dict[str, Any]]]:
    payloads: List[Tuple[Path, Dict[str, Any]]] = []
    for path in [ROUTING_STATE_FILE]:
        if path.exists():
            payload = _read_json_dict(path)
            if payload:
                payloads.append((path, payload))
    if ROUTING_SESSION_STATE_DIR.exists():
        for idx, path in enumerate(ROUTING_SESSION_STATE_DIR.glob("*.json")):
            if idx >= MAX_ROUTER_SESSION_STATE_SAMPLES:
                break
            payload = _read_json_dict(path)
            if payload:
                payloads.append((path, payload))
    return payloads


def _sample_handoff_packets() -> Tuple[int, List[str]]:
    sample_ids = set()
    evidence_paths: List[str] = []
    for path, payload in _iter_router_states():
        packets = payload.get("activation_packets") or {}
        if not isinstance(packets, dict):
            continue
        for activation_id, packet in packets.items():
            if not isinstance(packet, dict):
                continue
            handoff_min_pack = packet.get("handoff_min_pack")
            if isinstance(handoff_min_pack, dict) and handoff_min_pack:
                sample_ids.add(str(activation_id))
                if len(evidence_paths) < 3:
                    evidence_paths.append(_display_path(path))
    return len(sample_ids), list(dict.fromkeys(evidence_paths))


def _sample_progress_cards() -> Tuple[int, List[str]]:
    if not SESSION_RUNTIME_ROOT.exists():
        return 0, []
    sample_paths: List[str] = []
    count = 0
    scanned = 0
    for path in SESSION_RUNTIME_ROOT.rglob("progress_card*.json"):
        scanned += 1
        if scanned > MAX_PROGRESS_CARD_SCAN:
            break
        payload = _read_json_dict(path)
        if not payload:
            continue
        if any(payload.get(key) for key in ("goal", "done", "risks", "next_recommendation", "verify_targets")):
            count += 1
            if len(sample_paths) < 3:
                sample_paths.append(_display_path(path))
    return count, sample_paths


def _sample_task_handle_views() -> Tuple[int, List[str]]:
    matched = 0
    evidence_paths: List[str] = []
    for path, payload in _iter_router_states():
        session_views = payload.get("session_views") or {}
        active_agents = payload.get("active_agents") or []
        if not isinstance(session_views, dict) or not isinstance(active_agents, list):
            continue
        for session_id, session_view in session_views.items():
            if not isinstance(session_view, dict):
                continue
            activation_id = str(session_view.get("current_activation_id") or "").strip()
            if not activation_id:
                continue
            matched_entry = next(
                (
                    item
                    for item in active_agents
                    if isinstance(item, dict)
                    and str(item.get("activation_id") or "").strip() == activation_id
                    and str(item.get("owner_session") or "").strip() == str(session_id).strip()
                    and str(item.get("trace_id") or "").strip()
                ),
                None,
            )
            if matched_entry is not None:
                matched += 1
                if len(evidence_paths) < 3:
                    evidence_paths.append(_display_path(path))
    return matched, list(dict.fromkeys(evidence_paths))


def _infer_evaluation_task_type_from_agent_entry(agent: Dict[str, Any]) -> str | None:
    """
    只读：将 active_agents 单条记录映射到 EvaluationSurfaceMatrix 中的任务类型（尽力而为）。
    需同时具备 activation_id 与 trace_id，才视为可聚合的 task_handle 锚点。
    """
    if not isinstance(agent, dict):
        return None
    if not str(agent.get("activation_id") or "").strip():
        return None
    if not str(agent.get("trace_id") or "").strip():
        return None

    caps = agent.get("capability_matches") if isinstance(agent.get("capability_matches"), list) else []
    path_blob = " ".join(str(c.get("file") or "") for c in caps if isinstance(c, dict)).lower()

    ft = agent.get("failure_taxonomy") if isinstance(agent.get("failure_taxonomy"), dict) else {}
    primary = str(ft.get("primary") or "").lower()
    labels = ft.get("labels") if isinstance(ft.get("labels"), list) else []
    label_blob = " ".join(str(x) for x in labels).lower()

    chain = agent.get("chain_decision") if isinstance(agent.get("chain_decision"), dict) else {}
    rec = str(chain.get("recommended_chain") or "")
    chain_blob = json.dumps(chain, ensure_ascii=False).lower()

    if any(
        x in path_blob
        for x in (
            "human_review",
            "web_ui",
            ".tsx",
            ".jsx",
            ".css",
            ".html",
            "static/js",
            "templates/",
        )
    ):
        return "浏览器 / 前端交付"

    if (
        any(
            x in path_blob
            for x in (
                "video_center",
                "quality_control",
                "aigc",
                "review_data",
                "operations/video",
            )
        )
        or "multimodal" in label_blob
    ):
        return "多模态 / 内容质量"

    if (
        any(
            x in path_blob
            for x in (
                "dispatch",
                "workflow",
                "pipeline",
                "storage_bridge",
                "state_manager",
            )
        )
        or "bc-" in chain_blob
    ):
        return "状态契约 / 工作流契约"

    if primary in ("sovereignty", "governance", "observability") or "ec-" in rec.lower():
        return "路由治理 / 主权链"

    if path_blob and all(ext not in path_blob for ext in (".py", ".ts", ".tsx", ".js", ".jsx")):
        if any(path_blob.endswith(s) or s in path_blob for s in (".md", ".mdc", "docs/")):
            return "纯文档 / 规划"

    if any(x in path_blob for x in (".py", ".ts", ".tsx", "api/", "services/", "scripts/")):
        return "代码变更"
    if str(agent.get("task_shape") or "") == "long":
        return "代码变更"

    return "路由治理 / 主权链"


def _sample_evaluation_task_handle_aggregation() -> Tuple[int, Dict[str, int], List[str]]:
    """
    只读：在路由状态中，按 (activation_id, trace_id) 去重，统计映射到矩阵任务类型的句柄数。
    供 MBI-E 消费，避免评估面仅停留在文档行数而缺少与 task_handle 的对齐样本。
    """
    by_type: Dict[str, int] = {}
    seen_keys: set[str] = set()
    evidence_paths: List[str] = []
    for path, payload in _iter_router_states():
        agents = payload.get("active_agents") or []
        if not isinstance(agents, list):
            continue
        for agent in agents:
            if not isinstance(agent, dict):
                continue
            aid = str(agent.get("activation_id") or "").strip()
            tid = str(agent.get("trace_id") or "").strip()
            if not aid or not tid:
                continue
            key = f"{aid}|{tid}"
            if key in seen_keys:
                continue
            etype = _infer_evaluation_task_type_from_agent_entry(agent)
            if not etype or etype not in EVALUATION_SURFACE_REQUIRED_TASK_TYPES:
                continue
            seen_keys.add(key)
            by_type[etype] = by_type.get(etype, 0) + 1
            if len(evidence_paths) < 3:
                evidence_paths.append(_display_path(path))
    return len(seen_keys), by_type, list(dict.fromkeys(evidence_paths))


def _build_main_bridge_index_snapshot(policy: Dict) -> Dict[str, Any]:
    evaluation_check = check_evaluation_surface_matrix(policy)
    task_handle_check = check_task_handle_contract(policy)
    handoff_count, handoff_paths = _sample_handoff_packets()
    progress_count, progress_paths = _sample_progress_cards()
    task_handle_count, task_handle_paths = _sample_task_handle_views()
    eh_mapped, eh_by_type, eh_paths = _sample_evaluation_task_handle_aggregation()
    generated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    matrix_rows = int(evaluation_check.get("task_types_total", 0))
    mbi_e_live_present = bool(evaluation_check.get("status") == "pass") and (eh_mapped > 0 or matrix_rows > 0)

    indices = {
        "MBI-H": {
            "bridge": "handoff",
            "live_sample_count": handoff_count,
            "threshold_hint": "连续 2 周能稳定统计恢复耗时与缺字段原因",
            "evidence_paths": handoff_paths or ["data/king_evolution/agent_routing_state.json"],
            "live_sample_present": handoff_count > 0,
        },
        "MBI-P": {
            "bridge": "progress",
            "live_sample_count": progress_count,
            "threshold_hint": "至少 10 个长任务样本能比较“有卡/无卡”差异",
            "evidence_paths": progress_paths or ["data/session_runtime/**/progress_card*.json"],
            "live_sample_present": progress_count > 0,
        },
        "MBI-E": {
            "bridge": "evaluation",
            "live_sample_count": matrix_rows,
            "task_handle_mapped_count": eh_mapped,
            "by_evaluation_task_type": eh_by_type,
            "threshold_hint": "假完成案例可按任务类型归因",
            "evidence_paths": [evaluation_check.get("path", _display_path(EVALUATION_SURFACE_SPEC))] + (eh_paths or []),
            "live_sample_present": mbi_e_live_present,
        },
        "MBI-T": {
            "bridge": "task_handle",
            "live_sample_count": task_handle_count,
            "threshold_hint": "能判定一次失败是“句柄丢失”还是别的根因",
            "evidence_paths": task_handle_paths or [task_handle_check.get("path", _display_path(TASK_HANDLE_SPEC))],
            "live_sample_present": task_handle_count > 0,
        },
    }
    return {
        "_type": "main_bridge_index_snapshot",
        "generated_at": generated_at,
        "indices": indices,
        "evaluation_task_handle_aggregation": {
            "unique_handles_mapped": eh_mapped,
            "by_evaluation_task_type": eh_by_type,
            "evidence_paths": eh_paths or [],
        },
    }


def check_main_bridge_index_sampling(policy: Dict) -> Dict:
    path = MAIN_BRIDGE_INDEX_SPEC
    if not path.exists():
        return {
            "check": "main_bridge_index_sampling",
            "status": "fail",
            "message": "主桥指数采样 SSOT 缺失",
            "path": _display_path(path),
            "missing_sections": list(MAIN_BRIDGE_INDEX_REQUIRED_SECTIONS),
            "missing_references": list(MAIN_BRIDGE_INDEX_REQUIRED_REFERENCES),
        }

    raw = path.read_text(encoding="utf-8", errors="replace")
    missing_sections = [item for item in MAIN_BRIDGE_INDEX_REQUIRED_SECTIONS if item not in raw]
    missing_references = [item for item in MAIN_BRIDGE_INDEX_REQUIRED_REFERENCES if item not in raw]
    if missing_sections or missing_references:
        return {
            "check": "main_bridge_index_sampling",
            "status": "fail",
            "message": "主桥指数采样合同缺关键项",
            "path": _display_path(path),
            "doc_version": _extract_frontmatter_version(raw),
            "missing_sections": missing_sections,
            "missing_references": missing_references,
        }

    snapshot = _build_main_bridge_index_snapshot(policy)
    live_missing = [
        name for name, item in (snapshot.get("indices") or {}).items() if not bool(item.get("live_sample_present"))
    ]
    message = "主桥指数采样合同完整，已生成统一快照"
    if live_missing:
        message += f"；live sample 仍为空: {', '.join(live_missing)}"
    return {
        "check": "main_bridge_index_sampling",
        "status": "pass",
        "message": message,
        "path": _display_path(path),
        "doc_version": _extract_frontmatter_version(raw),
        "indices_total": len((snapshot.get("indices") or {}).keys()),
        "live_missing_indices": live_missing,
        "snapshot": snapshot,
    }


def _parse_iso_utc(s: Any) -> datetime | None:
    if not s or not isinstance(s, str):
        return None
    try:
        normalized = s.replace("Z", "+00:00") if s.endswith("Z") else s
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None
