# --- ADR-0230 P10+12: body from agent_router_command_helpers.py (模式A) ---
"""Route command helper functions shared by agent_router_commands.

修改前置条件:
- 理解 session_views 是观测层，active_agents 才是状态真相源
- 理解 activation-first 主权协议和 gate/runtime_gate 审计语义

修改约束:
- 不改变 cmd_* 的输入输出契约，只下沉辅助逻辑
- gate/runtime_gate 审计字段保持兼容，避免破坏治理报表
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from utils.storage_roots import get_log_root

# ADR-0230 模式A 拆分后多了一层 _impl/，根需上溯 4 级：_body.py → _impl → agent → scripts → 仓根。
# 旧写三级会落在 <母仓>\scripts，使路由辅助器读不到 config/数据而静默回落（同 subconscious_loader 类缺陷）。
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_PROJECT_ROOT)

from scripts.agent.agent_router_registry import AGENT_REGISTRY
from scripts.agent.agent_router_state import (
    BASE_DIR,
    HOST,
    get_git_head,
    get_session_scope,
    get_session_id,
    now,
    read_state,
)

HOST_DISPLAY_NAMES = {
    "cursor": "Cursor",
    "qoder": "Qoder",
    "dsh": "DeepSeek Harness",
    "host_8099": "8099",
    "host_8001": "8001",
    "system": "system",
    "unknown": "unknown",
}

HOST_SOURCE_MAP = {
    "web": "host_8099",
    "king_console": "host_8099",
    "8099": "host_8099",
    "api": "host_8001",
    "8001": "host_8001",
    "cursor": "cursor",
    "qoder": "qoder",
    "dsh": "dsh",
    "task": "cursor",
    "governance": "cursor",
    "system": "system",
}


def normalize_host_id(host_id: str | None = None, source: str | None = None) -> str:
    """标准化宿主 ID，避免各层重复定义 host 字符串。

    显式 host_id 优先；未显式给出时退回当前进程检测到的宿主（HOST），
    使 route/return 的 host_transition 记录真实宿主（cursor/qoder/dsh）。
    """
    raw = str(host_id or "").strip().lower()
    if not raw:
        raw = str(source or "").strip().lower()
    if not raw:
        return HOST
    if raw in ("task", "governance"):
        # 任务/治理源没有宿主语义 → 退回当前宿主
        return HOST
    return HOST_SOURCE_MAP.get(raw, raw)


def build_host_descriptor(host_id: str | None) -> dict:
    normalized = normalize_host_id(host_id)
    return {
        "host_id": normalized,
        "host_name": HOST_DISPLAY_NAMES.get(normalized, normalized),
    }


def ensure_control_plane(state: dict, session_id: str | None = None) -> dict:
    """确保 state 里存在统一宿主控制平面字段。"""
    session_id = session_id or get_session_id()
    control_plane = state.setdefault("control_plane", {})
    control_plane.setdefault("current_host", HOST)
    control_plane.setdefault("previous_host", None)
    control_plane.setdefault("control_mode", "exclusive")
    control_plane.setdefault("control_owner", session_id)
    control_plane.setdefault("fallback_level", "none")
    control_plane.setdefault("fallback_pending", False)
    control_plane.setdefault("history", [])
    return control_plane


def suggest_route_from_graph_memory(query: str, top_k: int = 3) -> dict | None:
    """从 WorkflowGraph 查询历史路由记忆，返回最佳推荐。
    
    在 route 决策前调用，辅助决定路由到哪个专工。
    返回值: {suggested_agent, confidence, avg_score, match_count, reason} | None
    """
    try:
        from scripts.agent.workflow_graph import WorkflowGraph

        wg = WorkflowGraph()
        hits = wg.lookup(query)
        if not hits:
            return None
        # 按 specialist 聚合
        by_sp: dict[str, dict] = {}
        for h in hits:
            sp = h.get("specialist", "")
            if not sp:
                continue
            entry = by_sp.setdefault(sp, {"hits": [], "scores": []})
            entry["hits"].append(h)
            if h.get("score") is not None:
                entry["scores"].append(h["score"])
        if not by_sp:
            return None
        # 选最佳
        scored_sp = []
        for sp, entry in by_sp.items():
            avg_sc = sum(entry["scores"]) / max(len(entry["scores"]), 1) if entry["scores"] else 0.5
            scored_sp.append((avg_sc, len(entry["hits"]), sp, entry))
        scored_sp.sort(key=lambda x: (-x[0], -x[1]))
        best_avg, best_count, best_sp, best_entry = scored_sp[0]
        if best_avg < 0.3 and best_count < 2:
            return None  # 证据太弱，不推荐
        return {
            "suggested_agent": best_sp,
            "confidence": round(best_avg, 3),
            "avg_score": round(best_avg, 3),
            "match_count": best_count,
            "source": "workflow_graph_memory",
            "reason": (
                f"图记忆历史路由: {best_sp} 路由 {best_count} 次, 均分 {best_avg:.2f}"
                if best_avg > 0.5
                else f"图记忆参考: {best_sp} 历史均分 {best_avg:.2f}, 建议结合当前任务判断"
            ),
        }
    except Exception:
        return None


def record_host_transition(
    state: dict,
    *,
    to_host: str | None,
    session_id: str | None = None,
    source: str | None = None,
    reason: str,
    control_mode: str | None = None,
    fallback_level: str | None = None,
    fallback_pending: bool | None = None,
) -> dict:
    """记录宿主控制权切换或接力事件。"""
    session_id = session_id or get_session_id()
    control_plane = ensure_control_plane(state, session_id=session_id)
    target_host = normalize_host_id(to_host, source=source)
    previous_host = control_plane.get("current_host")
    transition = {
        "at": now(),
        "from_host": previous_host,
        "to_host": target_host,
        "reason": reason,
        "source": source or "system",
        "control_mode": control_mode or control_plane.get("control_mode", "exclusive"),
        "control_owner": session_id,
        "fallback_level": fallback_level or control_plane.get("fallback_level", "none"),
        "fallback_pending": (
            control_plane.get("fallback_pending", False) if fallback_pending is None else bool(fallback_pending)
        ),
    }
    control_plane["previous_host"] = previous_host
    control_plane["current_host"] = target_host
    control_plane["control_owner"] = session_id
    control_plane["control_mode"] = transition["control_mode"]
    control_plane["fallback_level"] = transition["fallback_level"]
    control_plane["fallback_pending"] = transition["fallback_pending"]
    history = control_plane.setdefault("history", [])
    history.append(transition)
    if len(history) > 20:
        control_plane["history"] = history[-20:]
    control_plane["last_transition"] = transition
    return transition


def _first_non_empty(*values):
    for value in values:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped:
                return stripped
            continue
        if value not in (None, "", [], {}):
            return value
    return None


def _compact_mapping(payload: dict) -> dict:
    return {key: value for key, value in payload.items() if value not in (None, "", [], {})}


def build_task_handle_snapshot(
    state: dict,
    session_id: str | None = None,
    *,
    current_activation_id: str | None = None,
) -> dict:
    """构建统一 TaskHandle 只读摘要，不引入新的状态真相源。"""
    session_id = session_id or get_session_id()
    session_scope = get_session_scope(session_id)
    session_view = dict(((state.get("session_views") or {}).get(session_id)) or {})
    active_agents = list(state.get("active_agents") or [])

    activation_id = _first_non_empty(current_activation_id, session_view.get("current_activation_id"))
    entry = None
    if activation_id:
        entry = next(
            (item for item in active_agents if str(item.get("activation_id") or "") == str(activation_id)),
            None,
        )
    if entry is None:
        session_entries = [item for item in active_agents if str(item.get("owner_session") or "").strip() == session_id]
        if len(session_entries) == 1:
            entry = session_entries[0]
        elif session_entries:
            current_agent = str(state.get("current_agent") or "").strip()
            if current_agent:
                entry = next(
                    (
                        item
                        for item in session_entries
                        if str(item.get("agent_id") or item.get("id") or "").strip() == current_agent
                    ),
                    session_entries[0],
                )

    activation_id = _first_non_empty(activation_id, entry.get("activation_id") if entry else None)
    activation_packet = {}
    if activation_id:
        activation_packet = dict(((state.get("activation_packets") or {}).get(activation_id)) or {})

    execution_trace = activation_packet.get("execution_trace")
    if not isinstance(execution_trace, dict):
        execution_trace = {}

    task_handle = {
        "_type": "task_handle",
        "activation": _compact_mapping(
            {
                "activation_id": activation_id,
                "parent_activation_id": _first_non_empty(
                    entry.get("parent_activation_id") if entry else None,
                    activation_packet.get("parent_activation_id"),
                ),
            }
        ),
        "sovereignty": _compact_mapping(
            {
                "session_id": session_id,
                "owner_session": _first_non_empty(
                    entry.get("owner_session") if entry else None,
                    session_view.get("owner_session"),
                    activation_packet.get("session_id"),
                    session_id,
                ),
                "current_activation_id": _first_non_empty(
                    session_view.get("current_activation_id"),
                    activation_id,
                ),
            }
        ),
        "execution": _compact_mapping(
            {
                "trace_id": _first_non_empty(
                    entry.get("trace_id") if entry else None,
                    session_view.get("current_trace_id"),
                    activation_packet.get("trace_id"),
                    state.get("trace_id"),
                ),
                "execution_id": _first_non_empty(
                    activation_packet.get("execution_id"),
                    execution_trace.get("execution_id"),
                    entry.get("execution_id") if entry else None,
                    state.get("execution_id"),
                ),
                "workflow_id": _first_non_empty(
                    activation_packet.get("workflow_id"),
                    execution_trace.get("workflow_id"),
                    entry.get("workflow_id") if entry else None,
                    state.get("workflow_id"),
                ),
            }
        ),
        "workspace": _compact_mapping(
            {
                "git_branch": _first_non_empty(
                    entry.get("git_branch") if entry else None,
                    session_scope.get("git_branch"),
                ),
                "git_worktree_root": _first_non_empty(
                    entry.get("git_worktree_root") if entry else None,
                    session_scope.get("git_worktree_root"),
                ),
                "git_worktree_name": _first_non_empty(
                    entry.get("git_worktree_name") if entry else None,
                    session_scope.get("git_worktree_name"),
                ),
            }
        ),
    }
    return {
        "_type": "task_handle",
        "activation": task_handle["activation"],
        "sovereignty": task_handle["sovereignty"],
        "execution": task_handle["execution"],
        "workspace": task_handle["workspace"],
    }


def build_control_plane_snapshot(state: dict, session_id: str | None = None) -> dict:
    """导出统一宿主控制平面快照，供 gate/status/API/前台共用。"""
    session_id = session_id or get_session_id()
    control_plane = ensure_control_plane(state, session_id=session_id)
    current_host = build_host_descriptor(control_plane.get("current_host"))
    previous_host = (
        build_host_descriptor(control_plane.get("previous_host")) if control_plane.get("previous_host") else None
    )
    last_transition = control_plane.get("last_transition")
    return {
        "control_plane": {
            "current_host": current_host,
            "previous_host": previous_host,
            "control_mode": control_plane.get("control_mode", "exclusive"),
            "control_owner": control_plane.get("control_owner") or session_id,
            "fallback_level": control_plane.get("fallback_level", "none"),
            "fallback_pending": bool(control_plane.get("fallback_pending", False)),
            "last_transition": last_transition,
            "recent_transitions": list((control_plane.get("history") or [])[-5:]),
        },
        "task_handle": build_task_handle_snapshot(state, session_id=session_id),
    }


def build_node_context(agent_id: str, task_hint: str = "") -> dict | None:
    """为画布相关专工构建节点上下文推送。"""
    canvas_agents = {"qing-she-ya-tou", "zhuo-mu-niao", "hong-yan"}
    if agent_id not in canvas_agents:
        return None

    try:
        registry_path = BASE_DIR / "data" / "node_registry.json"
        if not registry_path.exists():
            return None

        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        stats = registry.get("coverage_stats", {})
        total = registry.get("total_nodes", 0)

        context = {
            "total_nodes": total,
            "doc_coverage": stats,
            "doc_gap_nodes": total - stats.get("full", 0) - stats.get("partial", 0),
            "hint": f"📋 {total} 种节点已注册，{stats.get('full', 0)} 有完整文档。用 project_search.py --node <关键词> 查询。",
        }

        if task_hint:
            nodes = registry.get("nodes", [])
            for node in nodes:
                nid = node.get("node_type_id", "")
                name = node.get("name", "")
                if nid in task_hint or name in task_hint:
                    context["matched_node"] = {
                        "node_type_id": nid,
                        "name": name,
                        "category": node.get("category"),
                        "design_docs": node.get("design_docs", []),
                        "registration_file": node.get("registration_file"),
                        "frontend": node.get("frontend"),
                        "doc_coverage": node.get("doc_coverage"),
                    }
                    break

        return context
    except Exception:
        return None


def guess_module_from_id(node_id: str) -> str:
    """从 node id 提取模块（code_ 前缀时取首段）。"""
    if node_id.startswith("code_"):
        parts = node_id[5:].split("_")
        return parts[0] if parts else ""
    return ""


AGENT_MODULE_MAP = {
    # "liu-yi-fei": merged into qing-she-ya-tou
    "hu-mei-ren": ["editing_center", "static"],
    "hei-xiong-jing": ["api", "services", "database"],
    "qing-she-ya-tou": [
        "editing_center",
        "static/js",
        "pipeline",
        "agents",
        "services/node_executors",
        "services/workflow_flatten_*",
    ],
    # "chuan-shan-jia": removed
}


def get_active_agents(state: dict) -> list[dict]:
    """获取当前所有活跃智能体列表（兼容旧格式）。"""
    return state.get("active_agents", [])


def add_active_agent(
    state: dict,
    agent_id: str,
    subtask_id: str | None = None,
    parallel: bool = False,
    owner_session: str | None = None,
    parent_activation_id: str | None = None,
    trace_id: str | None = None,
    parent_trace_id: str | None = None,
) -> dict:
    """向 active_agents 列表添加一个智能体（含会话主权标识）。"""
    if "active_agents" not in state:
        state["active_agents"] = []
    entry = {
        "id": agent_id,
        "agent_id": agent_id,
        "activation_id": f"act-{uuid.uuid4().hex[:8]}",
        "owner_session": owner_session or get_session_id(),
        "generation": len(state.get("active_agents") or []) + 1,
        "last_heartbeat": now(),
        "routed_at": now(),
        "trace_id": trace_id or uuid.uuid4().hex[:8],
        "parent_trace_id": parent_trace_id,
        "git_head_at_route": get_git_head(),
        "subtask_id": subtask_id,
        "parallel": parallel,
        "parent_activation_id": parent_activation_id,
        "status": "active",
        "phase": "executing",
    }
    session_scope = get_session_scope(entry["owner_session"])
    entry["git_branch"] = session_scope.get("git_branch")
    entry["git_worktree_root"] = session_scope.get("git_worktree_root")
    entry["git_worktree_name"] = session_scope.get("git_worktree_name")
    state["active_agents"].append(entry)
    return entry


def remove_active_agent(state: dict, agent_id: str) -> dict | None:
    """从 active_agents 列表移除指定智能体，返回被移除的条目。"""
    agents = state.get("active_agents", [])
    for i, agent in enumerate(agents):
        if agent["id"] == agent_id:
            return agents.pop(i)
    return None


def find_session_agent(state: dict, session_id: str) -> dict | None:
    """Find the active agent owned by this session."""
    for agent in state.get("active_agents", []):
        if agent.get("owner_session") == session_id:
            return agent
    return None


def find_session_agents(state: dict, session_id: str) -> list[dict]:
    """Find all active agents owned by this session."""
    return [agent for agent in state.get("active_agents", []) if agent.get("owner_session") == session_id]


def find_activation_entry(state: dict, activation_id: str | None) -> dict | None:
    """Find an active entry by activation_id."""
    if not activation_id:
        return None
    for agent in state.get("active_agents", []):
        if agent.get("activation_id") == activation_id:
            return agent
    return None


def remove_active_agent_by_activation(state: dict, activation_id: str | None) -> dict | None:
    """Remove an active entry by activation_id without touching same-agent siblings."""
    if not activation_id:
        return None
    agents = state.get("active_agents", [])
    for i, entry in enumerate(agents):
        if entry.get("activation_id") == activation_id:
            return agents.pop(i)
    return None


def get_other_sessions(state: dict, session_id: str) -> list[dict]:
    """Get active agents owned by other sessions (read-only visibility)."""
    return [
        agent
        for agent in state.get("active_agents", [])
        if agent.get("owner_session") and agent.get("owner_session") != session_id
    ]


def build_session_observability(
    state: dict,
    session_id: str,
    current_activation_id: str | None = None,
) -> dict:
    """构建 Wave 0 只读会话视图，不参与命令决策。"""
    raw_views = state.get("session_views", {})

    def _decorate_view(owner_session: str, view: dict) -> dict:
        active_agents = []
        for entry in view.get("active_agents", []):
            agent_id = entry.get("agent_id") or entry.get("id")
            active_agents.append(
                {
                    "activation_id": entry.get("activation_id"),
                    "agent_id": agent_id,
                    "trace_id": entry.get("trace_id"),
                    "parent_trace_id": entry.get("parent_trace_id"),
                    "agent_name": AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id),
                    "parallel": bool(entry.get("parallel")),
                    "routed_at": entry.get("routed_at"),
                    "last_heartbeat": entry.get("last_heartbeat"),
                    "status": entry.get("status", "active"),
                    "phase": entry.get("phase", "executing"),
                }
            )
        return {
            "session_id": owner_session,
            "current_activation_id": view.get("current_activation_id"),
            "current_trace_id": view.get("current_trace_id"),
            "active_activation_ids": view.get("active_activation_ids", []),
            "active_trace_ids": view.get("active_trace_ids", []),
            "active_agents": active_agents,
        }

    current_view = _decorate_view(session_id, raw_views.get(session_id, {}))
    if current_activation_id:
        current_view["current_activation_id"] = current_activation_id
        if current_activation_id not in current_view["active_activation_ids"]:
            current_view["active_activation_ids"].append(current_activation_id)

    other_views = [
        _decorate_view(owner_session, view) for owner_session, view in raw_views.items() if owner_session != session_id
    ]
    return {
        "current_activation_id": current_view.get("current_activation_id"),
        "session_views": {
            "current_session": current_view,
            "other_sessions": other_views,
        },
    }


def get_session_current_entry(state: dict, session_id: str) -> dict | None:
    """Resolve current session focus from derived activation view first."""
    session_view = (state.get("session_views") or {}).get(session_id, {})
    current_activation_id = session_view.get("current_activation_id")
    if current_activation_id:
        entry = find_activation_entry(state, current_activation_id)
        if entry:
            return entry
    return find_session_agent(state, session_id)


def sync_legacy_focus_fields(state: dict, session_id: str) -> dict | None:
    """Keep legacy global focus fields aligned with the current session focus."""
    current_entry = get_session_current_entry(state, session_id)
    if current_entry:
        state["current_agent"] = current_entry.get("id") or current_entry.get("agent_id")
        state["routed_at"] = current_entry.get("routed_at")
        state["trace_id"] = current_entry.get("trace_id")
        return current_entry
    state["current_agent"] = None
    state["routed_at"] = None
    state["trace_id"] = None
    state["git_head_at_route"] = None
    return None


def slim_hook_results(hook_results: dict) -> dict:
    """精简 hook_results：只保留决策信号，纯计数器省略。"""
    slim = {}
    tca = hook_results.get("thinking_chain_audit")
    if tca:
        summary = {"quality_score": tca.get("quality_score")}
        if tca.get("audit_alert"):
            summary["audit_alert"] = True
        if tca.get("findings"):
            summary["findings"] = tca["findings"][:2]
        slim["thinking_chain_audit"] = summary

    validation = hook_results.get("validation")
    if validation and validation.get("has_errors"):
        slim["validation"] = {"total_errors": validation.get("total_errors", 0), "has_errors": True}

    auto_test = hook_results.get("auto_test")
    if auto_test and auto_test.get("failed", 0) > 0:
        slim["auto_test"] = {"passed": auto_test.get("passed", 0), "failed": auto_test["failed"]}

    checkpoint = hook_results.get("checkpoint")
    if checkpoint and checkpoint.get("saved"):
        slim["checkpoint"] = "saved"

    moe_stats = hook_results.get("moe_stats")
    if moe_stats:
        slim["moe_stats"] = {
            "local_success_rate": moe_stats.get("local_success_rate", 0),
            "tokens_saved": moe_stats.get("tokens_saved", 0),
        }

    full_path = BASE_DIR / "data" / "debug_snapshots" / "default" / "last_hook_results.json"
    try:
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(json.dumps(hook_results, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass

    return slim


def _auto_trace_summary_and_conclusion(
    *,
    agent_id: str,
    phase: str,
    changed_files: list[str],
    validation_ok: bool | None,
    test_ok: bool | None,
    collected_errors: list[str],
    next_suggestion: str | None,
) -> tuple[str, str]:
    agent_name = str(AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id) or agent_id)
    phase_label = {
        "recon": "侦查",
        "governance": "治理",
        "exec": "执行",
    }.get(phase, "执行")
    changed_count = len(changed_files)
    if collected_errors or validation_ok is False or test_ok is False:
        summary = f"{agent_name}{phase_label}回归需复核"
    elif changed_count > 0:
        summary = f"{agent_name}完成{changed_count}项变更收口"
    else:
        summary = f"{agent_name}完成{phase_label}收口"

    status_parts: list[str] = []
    if validation_ok is True:
        status_parts.append("校验通过")
    elif validation_ok is False:
        status_parts.append("校验未过")
    if test_ok is True:
        status_parts.append("测试通过")
    elif test_ok is False:
        status_parts.append("测试待复核")
    if not status_parts:
        status_parts.append("待进一步验证")

    base_conclusion = f"{phase_label}阶段已收口，{'，'.join(status_parts)}"
    if isinstance(next_suggestion, str) and next_suggestion.strip():
        conclusion = f"{base_conclusion}；下一步：{next_suggestion.strip()}"
    else:
        conclusion = base_conclusion
    return summary[:40], conclusion[:60]


def build_auto_trace(
    agent_id: str,
    routed_at: str | None,
    changed_files: list[str],
    hook_results: dict,
    trace_id: str = "unknown",
    trace_override: dict | None = None,
) -> dict:
    """从已有数据自动构建 trace，零 LLM 参与。"""
    breadcrumb_file = BASE_DIR / "data" / "thinking_breadcrumbs.jsonl"

    phase = "exec"
    if not changed_files:
        phase = "recon"
    elif any("governance" in file or "pitfall" in file for file in changed_files):
        phase = "governance"

    recon_tools = []
    if routed_at and breadcrumb_file.exists():
        try:
            for line in breadcrumb_file.read_text(encoding="utf-8").strip().split("\n")[-30:]:
                record = json.loads(line)
                if record.get("ts", "") >= routed_at:
                    recon_tools.append(f"{record.get('tool', '?')}({record.get('mode', '')})")
        except Exception:
            pass

    validation_ok = None
    test_ok = None
    validation = hook_results.get("validation", {})
    if not validation.get("skipped"):
        validation_ok = validation.get("total_errors", 0) == 0
    auto_test = hook_results.get("auto_test", {})
    if not auto_test.get("skipped"):
        test_ok = auto_test.get("passed", False)

    code_ext = {".py", ".js", ".ts", ".tsx", ".jsx"}
    code_files = [file for file in changed_files if Path(file).suffix in code_ext]
    data_files = [file for file in changed_files if file.startswith("data/")]

    collected_errors = []
    for hook_name, hook_value in hook_results.items():
        if isinstance(hook_value, dict):
            if hook_value.get("error"):
                collected_errors.append(f"{hook_name}: {hook_value['error']}")
            if hook_value.get("total_errors", 0) > 0:
                for err in hook_value.get("details", [])[:3]:
                    collected_errors.append(f"{hook_name}: {err}")

    confidence = 0.8 if validation_ok else (0.5 if validation_ok is None else 0.3)
    risk = "medium" if collected_errors or (validation_ok is False) or (test_ok is False) else "low"
    next_suggestion = (trace_override or {}).get("next_suggestion") or (trace_override or {}).get("next_hint")

    auto_summary, auto_conclusion = _auto_trace_summary_and_conclusion(
        agent_id=agent_id,
        phase=phase,
        changed_files=changed_files,
        validation_ok=validation_ok,
        test_ok=test_ok,
        collected_errors=collected_errors,
        next_suggestion=next_suggestion,
    )

    auto_trace = {
        "_d_format": "v1",
        "_type": "return_feedback",
        "trace_id": trace_id,
        "agent_id": agent_id,
        "phase": phase,
        "auto_generated": True,
        "files_summary": {
            "total": len(changed_files),
            "code": len(code_files),
            "data": len(data_files),
        },
        "recon_tools": recon_tools[:10] if recon_tools else None,
        "confidence": confidence,
        "errors": collected_errors,
        "risk": risk,
        "summary": auto_summary,
        "conclusion": auto_conclusion,
        "next_suggestion": next_suggestion,
        "changed_files": changed_files[:20] if changed_files else None,
    }
    if trace_override:
        summary = trace_override.get("summary")
        auto_trace["summary"] = summary[:40] if summary else auto_summary
        conclusion = trace_override.get("conclusion")
        auto_trace["conclusion"] = conclusion[:60] if conclusion else auto_conclusion
        auto_trace["next_suggestion"] = (
            trace_override.get("next_suggestion")
            or trace_override.get("next_hint")
            or auto_trace.get("next_suggestion")
        )
    if validation_ok is not None:
        auto_trace["validation_passed"] = validation_ok
    if test_ok is not None:
        auto_trace["test_passed"] = test_ok
    return auto_trace


def normalize_context_gain_notes_for_chain_extra(raw: object) -> str | list[str] | None:
    """
    将 return trace 中的 context_gain_notes 规范化为可写入 chain_log extra 的结构。

    - 字符串：去空白，最长 400 字符。
    - 列表/元组：最多 5 条非空短句。
    - 空值：返回 None（不占用 extra 键位）。
    """
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        out: list[str] = []
        for x in raw:
            s = str(x).strip()
            if s and s not in out:
                out.append(s[:200])
        out = out[:5]
        return out or None
    s = str(raw).strip()
    if not s:
        return None
    return s[:400]


def _context_gain_note_add(notes: list[str], text: object, *, limit: int = 5) -> None:
    s = str(text or "").strip()
    if not s:
        return
    s = " ".join(s.split())[:200]
    if s and s not in notes and len(notes) < limit:
        notes.append(s)


def synthesize_context_gain_notes_for_chain_extra(
    trace_data: dict | None,
    *,
    hook_results: dict | None = None,
    changed_files: list[str] | None = None,
    state: dict | None = None,
) -> str | list[str] | None:
    """Return explicit or synthesized context-gain notes for chain log extra.

    Explicit `context_gain_notes` in return trace remains the SSOT. When absent,
    synthesize a short non-blocking note from the evidence that actually shaped
    return: declared source refs, verification hooks, framework use, runtime
    perception, and changed-file impact.
    """
    trace_data = trace_data if isinstance(trace_data, dict) else {}
    explicit = normalize_context_gain_notes_for_chain_extra(trace_data.get("context_gain_notes"))
    if explicit is not None:
        return explicit

    notes: list[str] = []
    source_ref = trace_data.get("source_ref")
    if isinstance(source_ref, (list, tuple)):
        source_ref = ", ".join(str(x) for x in source_ref[:3])
    _context_gain_note_add(notes, f"source_ref 锚定判断: {source_ref}" if source_ref else "")

    packet = trace_data.get("cognitive_activation_packet")
    if isinstance(packet, dict):
        packet_source = packet.get("source_ref") or packet.get("anchor") or packet.get("validators")
        if isinstance(packet_source, (list, tuple)):
            packet_source = ", ".join(str(x) for x in packet_source[:3])
        _context_gain_note_add(notes, f"认知包补齐切面: {packet_source}" if packet_source else "")

    hook_results = hook_results if isinstance(hook_results, dict) else {}
    validation_seen = trace_data.get("validation_passed")
    test_seen = trace_data.get("test_passed")
    for value in hook_results.values():
        if isinstance(value, dict):
            if validation_seen is None and "validation_passed" in value:
                validation_seen = value.get("validation_passed")
            if test_seen is None and "test_passed" in value:
                test_seen = value.get("test_passed")
            if value.get("status") in {"pass", "passed", "success"}:
                validation_seen = True if validation_seen is None else validation_seen
    if validation_seen is not None or test_seen is not None:
        pieces = []
        if validation_seen is not None:
            pieces.append(f"validation={bool(validation_seen)}")
        if test_seen is not None:
            pieces.append(f"test={bool(test_seen)}")
        _context_gain_note_add(notes, "验证反馈修正收尾姿态: " + ", ".join(pieces))

    framework_usage = hook_results.get("framework_usage")
    if isinstance(framework_usage, dict) and framework_usage.get("framework_tag"):
        _context_gain_note_add(notes, f"思考框架提供切角: {framework_usage.get('framework_tag')}")

    risk = trace_data.get("risk")
    if isinstance(risk, (list, tuple)):
        risk = ", ".join(str(x) for x in risk[:2])
    if risk and str(risk).strip().lower() not in {"low", "info"}:
        _context_gain_note_add(notes, f"risk 信号改变执行边界: {risk}")

    perception = (state or {}).get("perception") if isinstance(state, dict) else None
    if isinstance(perception, dict):
        body_feeling = perception.get("body_feeling") or perception.get("auto_brief")
        _context_gain_note_add(notes, f"gate.perception 校准态势: {body_feeling}" if body_feeling else "")

    files = [x for x in (changed_files or []) if isinstance(x, str) and x]
    if files:
        sample = ", ".join(files[:3])
        _context_gain_note_add(notes, f"变更清单暴露影响面: {len(files)} files · {sample}")

    if not notes:
        summary = trace_data.get("summary") or trace_data.get("conclusion")
        _context_gain_note_add(notes, f"return 摘要形成短记忆锚: {summary}" if summary else "")
    return notes or None


def extract_cognitive_packet(trace_data: dict | None) -> dict | None:
    """提取与 activation 绑定的结构化认知副产物。"""
    if not isinstance(trace_data, dict):
        return None
    packet = {}
    explicit_6d = {
        "chain": trace_data.get("chain"),
        "cluster": trace_data.get("cluster"),
        "surface": trace_data.get("surface"),
        "anchor": trace_data.get("anchor"),
        "state": trace_data.get("state"),
        "strategy": trace_data.get("strategy"),
        "validators": trace_data.get("validators"),
        "source_ref": trace_data.get("source_ref"),
        "ttl": trace_data.get("ttl"),
    }
    explicit_6d = {key: value for key, value in explicit_6d.items() if value}
    if explicit_6d and not trace_data.get("cognitive_activation_packet"):
        packet["cognitive_activation_packet"] = explicit_6d
    for key in (
        "conclusion",
        "risk",
        "next_hint",
        "next_suggestion",
        "why_now",
        "source_ref",
        "ttl",
        "decision_summary",
        "state_transition",
        "campaign_summary",
        "cognitive_activation_packet",
    ):
        value = trace_data.get(key)
        if value:
            packet[key] = value
    # 上下文增益：允许短字符串或短列表，进入认知包与后续路由
    cgn = trace_data.get("context_gain_notes")
    if cgn is not None:
        norm = normalize_context_gain_notes_for_chain_extra(cgn)
        if norm is not None:
            packet["context_gain_notes"] = norm
    return packet or None


_HIGH_ORDER_EXPLICIT_KEYWORDS = (
    "高维",
    "全域",
    "全局",
    "天观",
    "6d",
    "6d包",
    "mechanism",
    "global",
    "high-order",
)

_HIGH_ORDER_MAINLINE_KEYWORDS = (
    "主线",
    "贯通",
    "断点",
    "mainline",
)

_HIGH_ORDER_MECHANISM_KEYWORDS = (
    "机制",
    "契约",
    "根因",
    "机制化",
    "fan-in",
    "fanout",
    "扇入",
    "扇出",
    "lifecycle",
    "生命周期",
)

_HIGH_ORDER_LOOP_STATUSES = {"failed", "partial", "force_returned"}
_HIGH_ORDER_PITFALL_HINTS = ("EXP-HO-001", "high_order", "高维")


def task_context_fingerprint(text: str | None) -> str:
    raw = " ".join(str(text or "").split()).strip()
    if not raw:
        return "0"
    import hashlib

    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def build_high_order_guard(
    task_context: str | None,
    *,
    history: list[dict] | None = None,
    perception: dict | None = None,
    long_chain_state: dict | None = None,
) -> dict:
    """构造 gate/route/return 共用的轻量高维触发信号。"""
    raw_context = str(task_context or "")
    lower_context = raw_context.lower()
    reasons: list[str] = []

    if any(keyword in lower_context for keyword in _HIGH_ORDER_EXPLICIT_KEYWORDS):
        reasons.append("explicit_high_order_request")

    mainline_hit = any(keyword in raw_context for keyword in _HIGH_ORDER_MAINLINE_KEYWORDS)
    mechanism_hit = any(keyword in lower_context for keyword in _HIGH_ORDER_MECHANISM_KEYWORDS)
    if mainline_hit and mechanism_hit:
        reasons.append("mainline_mechanism_risk")

    recent_history = [entry for entry in list(history or []) if isinstance(entry, dict)][-4:]
    troubled = sum(1 for entry in recent_history if str(entry.get("status") or "").strip() in _HIGH_ORDER_LOOP_STATUSES)
    repeated_agents = len(
        {
            str(entry.get("agent") or entry.get("agent_id") or "").strip()
            for entry in recent_history
            if str(entry.get("agent") or entry.get("agent_id") or "").strip()
        }
    )
    if troubled >= 2:
        reasons.append("recent_loop_failures")
    if troubled >= 2 and repeated_agents <= 2 and recent_history:
        reasons.append("local_retry_churn")

    pitfall_hits = []
    for item in list(((perception or {}).get("high_severity_pitfalls") or []))[:5]:
        token = str(item or "")
        if any(hint.lower() in token.lower() for hint in _HIGH_ORDER_PITFALL_HINTS):
            pitfall_hits.append(token[:40])
    if pitfall_hits:
        reasons.append("pitfall_high_order_protocol")

    continuation_decision = str((long_chain_state or {}).get("continuation_decision") or "")
    if mainline_hit and continuation_decision in {"continue_current_wave", "continue_chain"} and troubled >= 1:
        reasons.append("mainline_stalled")

    deduped_reasons: list[str] = []
    for reason in reasons:
        if reason not in deduped_reasons:
            deduped_reasons.append(reason)

    should_escalate = bool(deduped_reasons)
    return {
        "_type": "high_order_guard",
        "should_escalate": should_escalate,
        "reasons": deduped_reasons[:3],
        "anchor_needed": bool(should_escalate or troubled >= 1),
        "suggested_mode": "recon_6d" if should_escalate else "",
        "ttl": "current_route",
        "task_fingerprint": task_context_fingerprint(task_context),
    }


def select_high_order_guard(state: dict | None, task_context: str | None) -> dict | None:
    if not isinstance(state, dict):
        return None
    guard = state.get("last_high_order_guard")
    if not isinstance(guard, dict):
        return None
    guard_fp = str(guard.get("task_fingerprint") or "")
    if guard_fp and guard_fp != task_context_fingerprint(task_context):
        return None
    return dict(guard)


def compress_high_order_context(packet: dict | None, *, minimal: bool = False) -> dict | None:
    if not isinstance(packet, dict):
        return None
    context = {}
    governance_6d = compress_governance_6d(packet.get("cognitive_activation_packet"))
    if governance_6d:
        if minimal:
            governance_6d = {
                key: value for key, value in governance_6d.items() if key in {"surface", "anchor", "strategy", "ttl"}
            }
        context["governance_6d"] = governance_6d
    for key, cap in (
        ("decision_summary", 120 if minimal else 200),
        ("state_transition", 100 if minimal else 160),
        ("why_now", 100 if minimal else 160),
        ("source_ref", 120),
        ("ttl", 40),
    ):
        value = packet.get(key)
        if isinstance(value, str) and value:
            context[key] = value[:cap]
    return context or None


def compress_governance_6d(packet: dict | None) -> dict | None:
    if not isinstance(packet, dict):
        return None
    compressed = {}
    for key in ("chain", "cluster", "surface", "anchor", "state", "strategy"):
        value = packet.get(key)
        if isinstance(value, str) and value:
            compressed[key] = value[:80]
    validators = packet.get("validators")
    if isinstance(validators, list) and validators:
        compressed["validators"] = [str(value)[:80] for value in validators[:3]]
    return compressed or None


def packet_allows_route_injection(packet: dict | None) -> bool:
    """仅允许 current_route/current_handoff/legacy 包进入 route。"""
    if not isinstance(packet, dict):
        return False
    cognitive = packet.get("cognitive_activation_packet")
    if not isinstance(cognitive, dict) or not cognitive:
        return False
    ttl = cognitive.get("ttl")
    if ttl is None:
        ttl = packet.get("ttl")
    return ttl in (None, "", "current_route", "current_handoff")


def select_route_cognitive_packet(state: dict | None, activation_entry: dict | None) -> dict | None:
    """按 activation/handoff 作用域选择 route 可消费的认知包。"""
    if not isinstance(state, dict) or not isinstance(activation_entry, dict):
        return None

    packets = state.get("activation_packets")
    if not isinstance(packets, dict):
        packets = {}
    history = state.get("history")
    if not isinstance(history, list):
        history = []

    parent_activation_id = activation_entry.get("parent_activation_id")
    if isinstance(parent_activation_id, str) and parent_activation_id:
        packet = packets.get(parent_activation_id)
        if packet_allows_route_injection(packet):
            return packet

    parent_trace_id = activation_entry.get("parent_trace_id")
    if isinstance(parent_trace_id, str) and parent_trace_id:
        for packet in packets.values():
            if (
                isinstance(packet, dict)
                and packet.get("trace_id") == parent_trace_id
                and packet_allows_route_injection(packet)
            ):
                return packet

        for entry in reversed(history):
            if not isinstance(entry, dict) or entry.get("trace_id") != parent_trace_id:
                continue
            packet = entry.get("cognitive_packet")
            if packet_allows_route_injection(packet):
                return packet

    # 兼容老历史：部分历史条目没有 trace_id，但仍携带可注入的 route 认知包。
    for entry in reversed(history):
        if not isinstance(entry, dict):
            continue
        if entry.get("trace_id"):
            continue
        packet = entry.get("cognitive_packet")
        if packet_allows_route_injection(packet):
            return packet

    return None


def build_return_closure_packet(
    *,
    agent_id: str,
    activation_id: str | None,
    trace_id: str | None = None,
    routed_at: str | None = None,
    task_context: str | None = None,
    mainline_packet: dict | None = None,
    status: str = "pending",
    validation_status: str = "",
    transition_status: str = "",
    closure_status: str = "",
) -> dict | None:
    """构造 return 收尾契约包，显式提示本波应如何闭环。"""
    activation_id = str(activation_id or "").strip()
    if not activation_id:
        return None
    mainline_packet = dict(mainline_packet or {})
    mainline_goal = str(mainline_packet.get("goal", "") or "").strip()
    mainline_summary = str(mainline_packet.get("summary", "") or "").strip()
    task_context = str(task_context or "").strip()
    if not mainline_goal and task_context:
        mainline_goal = task_context[:160]
    if not mainline_summary and mainline_goal:
        mainline_summary = f"主线:{mainline_goal[:96]}"
    mainline_summary = _compact_mainline_summary_text(mainline_summary, goal=mainline_goal)

    packet = {
        "_type": "return_closure",
        "agent_id": agent_id,
        "activation_id": activation_id,
        "trace_id": str(trace_id or "")[:80],
        "routed_at": str(routed_at or "")[:48],
        "status": status[:40],
        "validation_status": validation_status[:40] if validation_status else "",
        "transition_status": transition_status[:40] if transition_status else "",
        "closure_status": closure_status[:40] if closure_status else "",
        "required_on_change": True,
        "command": f"python scripts/agent/agent_router.py return --activation-id {activation_id} --status success",
        "why": "实质变更后执行 return，刷新 thinking_quality、cursor_health、execution_stability_packet、feedback_persist。",
        "refresh_targets": [
            "thinking_quality",
            "cursor_health",
            "execution_stability_packet",
            "feedback_persist",
        ],
        "mainline_goal": mainline_goal[:120],
        "mainline_summary": mainline_summary[:144],
    }
    signal_summary = summarize_return_signal(packet)
    if signal_summary:
        packet["signal_summary"] = signal_summary
    return {key: value for key, value in packet.items() if value not in ("", [], {})}


def _compact_mainline_summary_text(summary: str, *, goal: str = "") -> str:
    raw = " ".join(str(summary or "").split()).strip(" |")
    parts = []
    if raw:
        for chunk in raw.split("|"):
            cleaned = " ".join(str(chunk or "").split()).strip(" ;；，,")
            if not cleaned:
                continue
            if cleaned.startswith("主线:"):
                parts.append(f"主线:{cleaned[3:43]}")
            elif cleaned.startswith("锚点:"):
                parts.append(f"锚点:{cleaned[3:21]}")
            elif cleaned.startswith("阶段:"):
                parts.append(f"阶段:{cleaned[3:21]}")
            elif cleaned.startswith("不做:"):
                parts.append(f"不做:{cleaned[3:19]}")
            if len(parts) >= 4:
                break
    if not parts and goal:
        parts.append(f"主线:{str(goal)[:40]}")
    return " | ".join(parts)[:144]


def resolve_return_validation_status(return_status: str, hook_results: dict | None = None) -> str:
    """归一 return 前台验收状态，只消费真实校验信号，不把治理旁路噪音并入前台。"""
    normalized_status = str(return_status or "").strip().lower()
    if normalized_status == "failed":
        return "failed"
    if normalized_status != "success":
        return "needs_review"

    hook_results = dict(hook_results or {})
    validation = hook_results.get("validation")
    if isinstance(validation, dict):
        if validation.get("has_errors") or int(validation.get("total_errors", 0) or 0) > 0:
            return "failed"
        if validation.get("error"):
            return "needs_review"

    # 2026-10-04 编剧小组·域内硬闸（双条件命中才产出结果；机检一票否决）
    bianju_gate = hook_results.get("bianju_chain_gate")
    if isinstance(bianju_gate, dict):
        if bianju_gate.get("has_errors") or int(bianju_gate.get("total_errors", 0) or 0) > 0:
            return "failed"
        if bianju_gate.get("error"):
            return "needs_review"

    auto_test = hook_results.get("auto_test")
    if isinstance(auto_test, dict):
        if int(auto_test.get("failed", 0) or 0) > 0:
            return "needs_review"
        if auto_test.get("passed") is False:
            return "needs_review"
        if auto_test.get("error"):
            return "needs_review"

    return "passed"


def summarize_return_signal(packet: dict | None) -> str:
    if not isinstance(packet, dict):
        return ""
    validation_status = str(packet.get("validation_status", "") or "").strip()
    transition_status = str(packet.get("transition_status", "") or "").strip()
    closure_status = str(packet.get("closure_status", "") or "").strip()
    parts = []
    if validation_status:
        parts.append(f"验收:{validation_status}")
    if transition_status:
        parts.append(f"闸门:{transition_status}")
    if closure_status:
        parts.append(f"闭环:{closure_status}")
    return " / ".join(parts)[:120]


def summarize_return_closure(packet: dict | None) -> str:
    if not isinstance(packet, dict):
        return ""
    status = str(packet.get("status", "") or "").strip()
    signal_summary = str(packet.get("signal_summary", "") or summarize_return_signal(packet) or "").strip()
    goal = _compact_mainline_summary_text(
        str(packet.get("mainline_summary", "") or ""),
        goal=str(packet.get("mainline_goal", "") or "").strip(),
    )
    parts = []
    if status:
        parts.append(f"收尾:{status}")
    if signal_summary:
        parts.append(signal_summary)
    if goal:
        parts.append(goal[:60])
    if packet.get("required_on_change"):
        parts.append("改完记得return")
    return " | ".join(parts)[:180]


def build_handoff_carry_context(packet: dict | None) -> dict | None:
    """对外返回给 handoff 的精简上下文，避免广播整包认知副产物。"""
    if not isinstance(packet, dict):
        return None

    carry = {}
    for key in ("conclusion", "risk", "next_hint", "next_suggestion"):
        value = packet.get(key)
        if isinstance(value, str) and value:
            carry[key] = value[:160]

    cognitive = packet.get("cognitive_activation_packet")
    compressed = compress_governance_6d(cognitive)
    if compressed:
        if isinstance(cognitive, dict):
            ttl = cognitive.get("ttl")
            if isinstance(ttl, str) and ttl:
                compressed["ttl"] = ttl[:40]
        carry["cognitive_activation_packet"] = compressed

    emotion_bias = packet.get("emotion_bias_packet") or packet.get("emotion_bias")
    if isinstance(emotion_bias, dict) and emotion_bias:
        carry["emotion_bias_packet"] = {
            "mode": str(emotion_bias.get("mode", "") or "")[:40],
            "biases": [str(item)[:80] for item in list(emotion_bias.get("biases") or [])[:4]],
            "ttl": str(emotion_bias.get("ttl", "") or "")[:40],
        }
    emotion_subject_id = packet.get("emotion_subject_id")
    if isinstance(emotion_subject_id, str) and emotion_subject_id:
        carry["emotion_subject_id"] = emotion_subject_id[:120]

    source_ref = packet.get("source_ref")
    if source_ref is None and isinstance(cognitive, dict):
        source_ref = cognitive.get("source_ref")
    if isinstance(source_ref, str) and source_ref:
        carry["source_ref"] = source_ref[:160]

    mainline_packet = packet.get("mainline_packet")
    if isinstance(mainline_packet, dict) and mainline_packet:
        carry["mainline_packet"] = {
            key: value
            for key, value in {
                "goal": str(mainline_packet.get("goal", "") or "")[:160],
                "anchor": str(mainline_packet.get("anchor", "") or "")[:120],
                "current_stage": str(mainline_packet.get("current_stage", "") or "")[:80],
                "non_goals": [str(item)[:100] for item in list(mainline_packet.get("non_goals") or [])[:3]],
                "summary": str(mainline_packet.get("summary", "") or "")[:200],
            }.items()
            if value not in ("", [], {})
        }
    existing_handoff_min_pack = packet.get("handoff_min_pack")
    existing_handoff_signal = ""
    if isinstance(existing_handoff_min_pack, dict):
        existing_handoff_signal = str(existing_handoff_min_pack.get("return_signal_summary", "") or "").strip()
    return_closure = packet.get("return_closure")
    if isinstance(return_closure, dict) and return_closure:
        closure_summary = summarize_return_closure(return_closure)
        signal_summary = summarize_return_signal(return_closure) or existing_handoff_signal
        carry["return_closure"] = {
            key: value
            for key, value in {
                "status": str(return_closure.get("status", "") or "")[:40],
                "validation_status": str(return_closure.get("validation_status", "") or "")[:40],
                "transition_status": str(return_closure.get("transition_status", "") or "")[:40],
                "closure_status": str(return_closure.get("closure_status", "") or "")[:40],
                "command": str(return_closure.get("command", "") or "")[:200],
                "summary": closure_summary,
                "signal_summary": signal_summary,
            }.items()
            if value not in ("", [], {})
        }
        if signal_summary:
            carry["return_signal_summary"] = signal_summary
    elif existing_handoff_signal:
        carry["return_signal_summary"] = existing_handoff_signal

    handoff_min_pack = build_handoff_min_pack(packet)
    if handoff_min_pack:
        carry["handoff_min_pack"] = handoff_min_pack

    return carry or None


def build_handoff_min_pack(packet: dict | None) -> dict | None:
    """从 activation packet 提取结构化 handoff 最小包。"""
    if not isinstance(packet, dict):
        return None

    source_ref = packet.get("source_ref")
    cognitive = packet.get("cognitive_activation_packet")
    if source_ref is None and isinstance(cognitive, dict):
        source_ref = cognitive.get("source_ref")

    existing_handoff_min_pack = packet.get("handoff_min_pack")
    existing_handoff_signal = ""
    if isinstance(existing_handoff_min_pack, dict):
        existing_handoff_signal = str(existing_handoff_min_pack.get("return_signal_summary", "") or "").strip()
    next_hint = packet.get("next_hint") or packet.get("next_suggestion")
    handoff_reason = packet.get("handoff_reason")
    next_specialist_hint = packet.get("next_specialist_hint")
    next_specialist_source = packet.get("next_specialist_source")
    progress_pointer = packet.get("progress_pointer")
    open_questions_raw = packet.get("open_questions")
    open_questions: list[str] = []
    if isinstance(open_questions_raw, list):
        for item in open_questions_raw:
            if isinstance(item, str) and item:
                open_questions.append(item[:160])

    specialist_decision = packet.get("specialist_decision")
    governance_packet = packet.get("governance_packet")
    mainline_packet = packet.get("mainline_packet")
    return_closure = packet.get("return_closure")
    return_signal_summary = (
        summarize_return_signal(return_closure if isinstance(return_closure, dict) else None) or existing_handoff_signal
    )
    emotion_bias = packet.get("emotion_bias_packet") or packet.get("emotion_bias")
    pack = {
        "_type": "handoff_min_pack",
        "trace_id": str(packet.get("trace_id") or "")[:80],
        "activation_id": str(packet.get("activation_id") or "")[:80],
        "parent_activation_id": str(packet.get("parent_activation_id") or "")[:80],
        "specialist_decision": dict(specialist_decision) if isinstance(specialist_decision, dict) else {},
        "governance_packet": dict(governance_packet) if isinstance(governance_packet, dict) else {},
        "mainline_packet": dict(mainline_packet) if isinstance(mainline_packet, dict) else {},
        "return_closure": dict(return_closure) if isinstance(return_closure, dict) else {},
        "return_signal_summary": return_signal_summary,
        "progress_pointer": progress_pointer[:240] if isinstance(progress_pointer, str) and progress_pointer else "",
        "open_questions": open_questions,
        "next_hint": next_hint[:160] if isinstance(next_hint, str) and next_hint else "",
        "handoff_reason": handoff_reason[:160] if isinstance(handoff_reason, str) and handoff_reason else "",
        "next_specialist_hint": (
            next_specialist_hint[:80] if isinstance(next_specialist_hint, str) and next_specialist_hint else ""
        ),
        "next_specialist_source": (
            next_specialist_source[:40] if isinstance(next_specialist_source, str) and next_specialist_source else ""
        ),
        "source_ref": source_ref[:160] if isinstance(source_ref, str) and source_ref else "",
        "emotion_mode": (
            str(emotion_bias.get("mode", "") or "")[:40]
            if isinstance(emotion_bias, dict) and emotion_bias.get("mode")
            else ""
        ),
        "emotion_biases": (
            [str(item)[:80] for item in list(emotion_bias.get("biases") or [])[:3]]
            if isinstance(emotion_bias, dict)
            else []
        ),
    }
    # 写入阶段直接收紧 bridge 契约，避免把无来源/派生来源的下一跳 hint 落成脏状态。
    pack = normalize_handoff_min_pack_bridge_fields(pack)
    pack = {key: value for key, value in pack.items() if value not in ("", [], {})}
    if len(pack) == 1 and pack.get("_type") == "handoff_min_pack":
        return None
    return pack


def build_handoff_activation_packet(
    packet: dict | None,
    *,
    agent_id: str,
    session_id: str,
    trace_id: str | None,
    handed_off_from: str | None,
    handoff_reason: str,
) -> dict | None:
    """构建写入 activation_packets 的精简 handoff 持久映射。"""
    carry = build_handoff_carry_context(packet)
    if not carry:
        return None

    persisted = {
        **carry,
        "agent_id": agent_id,
        "session_id": session_id,
        "trace_id": trace_id,
        "handed_off_from": handed_off_from,
        "handoff_reason": handoff_reason,
    }
    return {key: value for key, value in persisted.items() if value not in (None, "", [], {})}


def sanitize_bridge_text(value: object, *, max_len: int = 512) -> str:
    """读时净化：折叠空白、去 BOM/NUL、剥一次前缀 [bridge]、按上限截断，防脏 hint 再入 task/route。"""
    if not isinstance(value, str):
        return ""
    text = value.replace("\x00", "").replace("\ufeff", "")
    text = " ".join(text.split())
    if not text:
        return ""
    if text.lower().startswith("[bridge]"):
        text = text[8:].lstrip()
        if not text:
            return ""
    cap = max(1, int(max_len))
    if len(text) > cap:
        text = text[: cap - 1] + "…"
    return text


def compact_task_summary_text(value: object, *, max_len: int = 220) -> str:
    """将 task_context / progress_card.goal 压成前台可读短句，避免原始长串直接外露。"""
    raw = sanitize_bridge_text(value, max_len=max(512, max_len * 3))
    if not raw:
        return ""
    try:
        from scripts.agent.continuity_contract import build_task_context_contract

        parsed = dict((build_task_context_contract(raw) or {}).get("parsed") or {})
    except Exception:
        parsed = {}

    parts: list[str] = []
    goal = sanitize_bridge_text(parsed.get("goal"), max_len=72)
    if goal:
        parts.append(f"目标:{goal}")
    success = sanitize_bridge_text(parsed.get("success_criteria"), max_len=56)
    if success:
        parts.append(f"验收:{success}")
    non_goals = parsed.get("non_goals")
    if isinstance(non_goals, list) and non_goals:
        non_goal = sanitize_bridge_text(non_goals[0], max_len=24)
        if non_goal:
            parts.append(f"不做:{non_goal}")
    risks = parsed.get("risk")
    if isinstance(risks, list) and risks:
        risk = sanitize_bridge_text(risks[0], max_len=24)
        if risk:
            parts.append(f"风险:{risk}")
    if parts:
        return " | ".join(parts)[:max_len]
    return sanitize_bridge_text(raw, max_len=max_len)


def compact_progress_card_list_items(
    values: object,
    *,
    item_max_len: int = 96,
    limit: int = 3,
) -> list[str]:
    """压缩 progress_card 列表文本，避免 done/risks 把长句再次带回前台。"""
    if not isinstance(values, list):
        return []
    compacted: list[str] = []
    for item in values:
        if not isinstance(item, str):
            continue
        text = compact_task_summary_text(item, max_len=item_max_len)
        if not text:
            text = sanitize_bridge_text(item, max_len=item_max_len)
        if not text or text in compacted:
            continue
        compacted.append(text)
        if len(compacted) >= max(1, int(limit)):
            break
    return compacted


def compact_verify_target_text(value: object, *, max_len: int = 96) -> str:
    """压缩 verify_targets 中的长命令，保留关键动作与目标。"""
    raw = sanitize_bridge_text(value, max_len=max(256, max_len * 3))
    if not raw:
        return ""
    text = raw
    lower = text.lower()
    if lower.startswith("python -m pytest "):
        text = "pytest " + text[len("python -m pytest ") :].strip()
    else:
        if lower.startswith("python "):
            text = text[7:].strip()
            lower = text.lower()
    lower = text.lower()
    if lower.startswith("scripts/agent/agent_router.py "):
        parts = text.split()
        if len(parts) >= 2:
            text = "agent_router " + " ".join(parts[1:])
    elif lower.startswith("scripts/"):
        parts = text.split()
        script = parts[0].split("/")[-1] if parts else text
        if len(parts) >= 2:
            text = script + " " + " ".join(parts[1:])
        else:
            text = script
    return sanitize_bridge_text(text, max_len=max_len)


def normalize_progress_card_bridge_fields(progress_card: dict | None) -> dict:
    """清洗 bridge 相关进度卡字段，避免 synthetic route 提示反向污染下一轮。"""
    if not isinstance(progress_card, dict):
        return {}
    normalized = dict(progress_card)
    next_specialist_hint = normalized.get("next_specialist_hint")
    next_specialist_source = normalized.get("next_specialist_source")
    next_recommendation = normalized.get("next_recommendation")
    if (
        isinstance(next_specialist_hint, str)
        and next_specialist_hint
        and (not isinstance(next_specialist_source, str) or not next_specialist_source)
        and isinstance(next_recommendation, str)
        and next_recommendation == f"route:{next_specialist_hint}"
    ):
        normalized.pop("next_specialist_hint", None)
        normalized.pop("next_specialist_source", None)
        normalized.pop("next_recommendation", None)
    _pc_string_fields = (
        ("goal", 220),
        ("next_recommendation", 160),
        ("next_specialist_hint", 80),
        ("next_specialist_source", 40),
        ("phase", 96),
        ("trace_id", 80),
        ("updated_at", 96),
        ("source_ref", 160),
    )
    for key, mlen in _pc_string_fields:
        if key not in normalized:
            continue
        if key in {"goal", "next_recommendation"}:
            s = compact_task_summary_text(normalized.get(key), max_len=mlen)
        else:
            s = sanitize_bridge_text(normalized.get(key), max_len=mlen)
        if s:
            normalized[key] = s
        else:
            normalized.pop(key, None)
    risks_raw = normalized.get("risks")
    if isinstance(risks_raw, list):
        risks = compact_progress_card_list_items(risks_raw, item_max_len=120, limit=3)
        if risks:
            normalized["risks"] = risks
        else:
            normalized.pop("risks", None)
    done_raw = normalized.get("done")
    if isinstance(done_raw, list):
        done = compact_progress_card_list_items(done_raw, item_max_len=96, limit=3)
        if done:
            normalized["done"] = done
        else:
            normalized.pop("done", None)
    vt_raw = normalized.get("verify_targets")
    if isinstance(vt_raw, list):
        vt: list[str] = []
        for item in vt_raw:
            v = compact_verify_target_text(item, max_len=96)
            if v and v not in vt:
                vt.append(v)
            if len(vt) >= 3:
                break
        if vt:
            normalized["verify_targets"] = vt
        else:
            normalized.pop("verify_targets", None)
    return {key: value for key, value in normalized.items() if value not in (None, "", [], {})}


def normalize_handoff_min_pack_bridge_fields(handoff_min_pack: dict | None) -> dict:
    """清洗 handoff 最小包中的派生下一跳字段，避免旧派生值反向污染 route。"""
    if not isinstance(handoff_min_pack, dict):
        return {}
    normalized = dict(handoff_min_pack)
    next_specialist_hint = normalized.get("next_specialist_hint")
    next_specialist_source = normalized.get("next_specialist_source")
    if (
        isinstance(next_specialist_hint, str)
        and next_specialist_hint
        and (
            not isinstance(next_specialist_source, str)
            or not next_specialist_source
            or next_specialist_source == "specialist_decision"
        )
    ):
        normalized.pop("next_specialist_hint", None)
        normalized.pop("next_specialist_source", None)
    _hp_string_fields = (
        ("next_hint", 160),
        ("handoff_reason", 160),
        ("next_specialist_hint", 80),
        ("next_specialist_source", 40),
        ("source_ref", 160),
        ("progress_pointer", 240),
        ("trace_id", 80),
        ("activation_id", 80),
        ("parent_activation_id", 80),
    )
    for key, mlen in _hp_string_fields:
        if key not in normalized:
            continue
        s = sanitize_bridge_text(normalized.get(key), max_len=mlen)
        if s:
            normalized[key] = s
        else:
            normalized.pop(key, None)
    oq_raw = normalized.get("open_questions")
    if isinstance(oq_raw, list):
        oq = [sanitize_bridge_text(item, max_len=160) for item in oq_raw]
        oq = [q for q in oq if q]
        if oq:
            normalized["open_questions"] = oq
        else:
            normalized.pop("open_questions", None)
    return {key: value for key, value in normalized.items() if value not in (None, "", [], {})}


def append_gate_audit(result: str, agent_id: str | None, pending: dict | None, state: dict) -> None:
    """SIQQIS_CORE-GATE-1: 追加 gate 审计日志到 logs/gate_audit.jsonl + gov.gate_audit 表。"""
    trace_id = state.get("trace_id", "")
    audit_entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "gate_result": result,
        "current_agent": agent_id,
        "governance_blocked": bool(pending and pending.get("required")),
        "trace_id": trace_id,
    }
    audit_path = get_log_root() / "gate_audit.jsonl"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(audit_path, "a", encoding="utf-8") as file:
            file.write(json.dumps(audit_entry, ensure_ascii=False) + "\n")
    except OSError:
        pass
    try:
        from scripts.database.gov_db_utils import insert_gate_audit

        insert_gate_audit(result, agent_id, trace_id)
    except Exception:
        pass


def runtime_gate(
    caller_agent_id: str,
    target_agent_id: str,
    action: str,
    read_state_fn=read_state,
    get_session_id_fn=get_session_id,
) -> dict:
    """SIQQIS_CORE-GATE-1: 运行时权限门禁。"""
    state = read_state_fn()
    session_id = get_session_id_fn()
    current_entry = get_session_current_entry(state, session_id)
    current_agent = current_entry.get("id") if current_entry else state.get("current_agent")
    pending = state.get("governance_pending")

    active_ids = {
        agent["id"] for agent in get_active_agents(state) if (agent.get("owner_session") or "unknown") == session_id
    }
    if caller_agent_id not in AGENT_REGISTRY:
        result = {"allowed": False, "reason": f"unknown caller: {caller_agent_id}"}
    elif caller_agent_id != current_agent and caller_agent_id not in active_ids:
        result = {
            "allowed": False,
            "reason": f"caller {caller_agent_id} is not an active agent (active: {list(active_ids)})",
        }
    elif target_agent_id not in AGENT_REGISTRY:
        result = {"allowed": False, "reason": f"unknown target: {target_agent_id}"}
    elif pending and pending.get("required"):
        if target_agent_id not in pending["required"]:
            result = {"allowed": False, "reason": f"governance blocked: only {pending['required']} allowed"}
        else:
            result = {"allowed": True, "reason": "governance target permitted"}
    else:
        result = {"allowed": True, "reason": "ok"}

    log_entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "caller": caller_agent_id,
        "target": target_agent_id,
        "action": action,
        "result": result,
    }
    runtime_log_path = get_log_root() / "runtime_gate.jsonl"
    runtime_log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(runtime_log_path, "a", encoding="utf-8") as file:
            file.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
    except OSError:
        pass

    return result


def inspect_details(target: str) -> None:
    """按需查询路由链路详情。"""
    from scripts.agent.agent_router_governance import (
        scan_changed_files,
        AGENT_MODULE_MAP as GOVERNANCE_AGENT_MODULE_MAP,
    )

    state = read_state()

    if target == "impact":
        base_hash = state.get("git_head_at_route")
        changed = scan_changed_files(base_hash)
        graph = __import__("scripts.agent.agent_router_governance", fromlist=["_load_graph"])._load_graph()
        if not graph:
            print(json.dumps({"ok": False, "error": "知识图谱不可用"}, ensure_ascii=False))
            return
        nodes_by_id = {node["id"]: node for node in graph.get("nodes", [])}
        edges = graph.get("edges", [])
        from scripts.agent.agent_router_governance import _filepath_to_node_id

        changed_code_ids = set()
        for file in changed:
            node_id = _filepath_to_node_id(file.replace("\\", "/"))
            if node_id in nodes_by_id:
                changed_code_ids.add(node_id)
        reverse_imports: dict[str, list[str]] = {}
        for edge in edges:
            relation = edge.get("relation") or edge.get("type", "")
            if relation == "imports":
                reverse_imports.setdefault(edge["target"], []).append(edge["source"])
        directly_affected = set()
        for code_id in changed_code_ids:
            for importer in reverse_imports.get(code_id, []):
                if importer not in changed_code_ids:
                    directly_affected.add(importer)
        changed_modules = set()
        for code_id in changed_code_ids:
            mod = nodes_by_id.get(code_id, {}).get("meta", {}).get("module", "")
            if mod:
                changed_modules.add(mod)
        cross_module = []
        for affected_id in directly_affected:
            node = nodes_by_id.get(affected_id, {})
            mod = node.get("meta", {}).get("module", "")
            if mod and mod not in changed_modules:
                cross_module.append({"file": node.get("meta", {}).get("path", affected_id), "module": mod})
        result = {
            "ok": True,
            "action": "inspect",
            "target": "impact",
            "changed_in_graph": len(changed_code_ids),
            "directly_affected": len(directly_affected),
            "affected_files": [
                nodes_by_id.get(affected_id, {}).get("meta", {}).get("path", affected_id)
                for affected_id in directly_affected
            ],
            "cross_module_details": cross_module,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if target == "large-files":
        base_hash = state.get("git_head_at_route")
        changed = scan_changed_files(base_hash)
        code_exts = {".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css"}
        large = []
        for file in changed:
            ext = "." + file.rsplit(".", 1)[-1] if "." in file else ""
            if ext.lower() in code_exts:
                full = BASE_DIR / file
                if full.exists():
                    try:
                        line_count = sum(1 for _ in open(full, encoding="utf-8", errors="replace"))
                        if line_count > 800:
                            large.append({"file": file, "lines": line_count})
                    except Exception:
                        pass
        result = {"ok": True, "action": "inspect", "target": "large-files", "count": len(large), "files": large}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if target == "preflight":
        agent_id = state.get("current_agent")
        if not agent_id:
            print(json.dumps({"ok": False, "error": "当前无活跃智能体"}, ensure_ascii=False))
            return
        agent_modules = GOVERNANCE_AGENT_MODULE_MAP.get(agent_id, [])
        graph = __import__("scripts.agent.agent_router_governance", fromlist=["_load_graph"])._load_graph()
        if not graph:
            print(json.dumps({"ok": False, "error": "知识图谱不可用"}, ensure_ascii=False))
            return
        nodes_by_id = {node["id"]: node for node in graph.get("nodes", [])}
        edges = graph.get("edges", [])
        from scripts.agent.agent_router_governance import _filepath_to_node_id

        results = []
        for mod in agent_modules:
            mod_id = f"mod_{mod}"
            if mod_id not in nodes_by_id:
                continue
            code_files = []
            for edge in edges:
                relation = edge.get("relation") or edge.get("type", "")
                if edge["target"] == mod_id and relation == "belongs_to":
                    source = nodes_by_id.get(edge["source"], {})
                    if source.get("type") == "code_unit":
                        code_files.append(source.get("meta", {}).get("path", ""))
            module_code_ids = {_filepath_to_node_id(file) for file in code_files if file}
            cross_deps = []
            for edge in edges:
                relation = edge.get("relation") or edge.get("type", "")
                if relation == "imports" and edge["source"] in module_code_ids:
                    target_node = nodes_by_id.get(edge["target"], {})
                    target_module = target_node.get("meta", {}).get("module", "")
                    if target_module and target_module != mod:
                        cross_deps.append(
                            {
                                "from": nodes_by_id.get(edge["source"], {}).get("meta", {}).get("path", ""),
                                "to": target_node.get("meta", {}).get("path", ""),
                                "target_module": target_module,
                            }
                        )
            results.append({"module": mod, "code_files": len(code_files), "cross_deps": cross_deps})
        result = {"ok": True, "action": "inspect", "target": "preflight", "agent": agent_id, "modules": results}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if target == "hooks":
        hook_file = BASE_DIR / "data" / "debug_snapshots" / "default" / "last_hook_results.json"
        if hook_file.exists():
            try:
                data = json.loads(hook_file.read_text(encoding="utf-8"))
                result = {"ok": True, "action": "inspect", "target": "hooks", "hook_results": data}
            except (json.JSONDecodeError, OSError) as exc:
                result = {"ok": False, "error": f"读取失败: {exc}"}
        else:
            result = {"ok": False, "error": "无最近一次 hook_results 数据（需先执行一次 return）"}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    print(
        json.dumps(
            {"ok": False, "error": f"未知 inspect 目标: {target}，可选: impact | large-files | preflight | hooks"},
            ensure_ascii=False,
        )
    )
