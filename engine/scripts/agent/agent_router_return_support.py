"""Return command support module extracted from agent_router_commands."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from scripts.agent.agent_router_return_result_support import finalize_return_result as _finalize_return_result
from scripts.agent.agent_router_sovereignty import resolve_mutation_target


def _ownership_audit(record: dict) -> None:
    """ADR-0399：归属拒绝/逃生留痕（只增不改，失败不阻断）。"""
    try:
        from pathlib import Path

        from scripts.agent.host_window import ROOT

        path = Path(ROOT) / "logs" / "return_ownership_audit.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def decide_window_ownership(
    entries: list[dict],
    *,
    activation_id: str | None,
    caller_host_sid: str | None,
    bucket_shared: bool,
    allow_implicit: bool = False,
) -> tuple[str, dict]:
    """ADR-0399 闸二的纯判据（可单测，不做 IO/不退出）。

    返回 (verdict, detail)：verdict ∈ ok / window_mismatch / shared_bucket_implicit_reject / implicit_override。
    """
    if activation_id:
        entry = next((e for e in entries if str(e.get("activation_id") or "") == activation_id), None)
        owner = str((entry or {}).get("owner_host_sid") or "").strip()
        if owner and caller_host_sid and owner != caller_host_sid:
            return "window_mismatch", {"activation_id": activation_id,
                                       "owner_host_sid": owner, "caller_host_sid": caller_host_sid}
        return "ok", {"reason": "explicit_activation"}
    if allow_implicit:
        return ("implicit_override" if bucket_shared else "ok"), {"reason": "override"}
    if caller_host_sid is None and bucket_shared:
        return "shared_bucket_implicit_reject", {"reason": "identity_unresolved_in_shared_bucket"}
    return "ok", {"reason": "single_window_or_identity_known"}


def enforce_window_ownership(
    state: dict,
    *,
    session_id: str,
    activation_id: str | None,
    command: str = "return",
) -> None:
    """ADR-0399 闸二：共桶下的窗口级归属硬校验（拒绝即 exit 1）。

    D2a 显式归属：目标激活记录 owner_host_sid，调用方窗口 sid 可解析且不同 → 拒。
    D2b 共桶隐性关闭：桶内 ≥2 窗、未带 activation-id、调用方身份不可解析 → 拒（逃生 SIQQIS_ALLOW_IMPLICIT_RETURN=1）。
    单窗桶 / 身份不可解析但带 id → 保持旧行为（兼容）。
    """
    try:
        from scripts.agent.host_window import bucket_is_shared, current_window_sid

        caller = current_window_sid()
        shared = bucket_is_shared(session_id)
    except Exception:
        return
    verdict, detail = decide_window_ownership(
        list(state.get("active_agents") or []),
        activation_id=activation_id,
        caller_host_sid=caller,
        bucket_shared=shared,
        allow_implicit=os.environ.get("SIQQIS_ALLOW_IMPLICIT_RETURN", "").strip() == "1",
    )
    if verdict == "ok":
        return
    if verdict == "implicit_override":
        _ownership_audit({"ts": datetime.now(timezone.utc).isoformat(), "event": "implicit_return_override",
                          "command": command, "session": session_id, "caller_host_sid": caller})
        return
    if verdict == "window_mismatch":
        _ownership_audit({"ts": datetime.now(timezone.utc).isoformat(), "event": "window_mismatch",
                          "command": command, "session": session_id, **detail})
        print(json.dumps({
            "ok": False,
            "error": f"⛔ 归属校验失败：activation({activation_id}) 由窗口 {detail['owner_host_sid'][:8]} 开启，"
                     f"当前窗口 {detail['caller_host_sid'][:8]} 无权 {command}",
            "hint": "只能操作本窗口 route 出来的 activation；用 gate 确认本窗 current_activation_id",
            "rule": "ADR-0399 D2a window_mismatch",
        }, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)
    if verdict == "shared_bucket_implicit_reject":
        _ownership_audit({"ts": datetime.now(timezone.utc).isoformat(), "event": "shared_bucket_implicit_reject",
                          "command": command, "session": session_id})
        print(json.dumps({
            "ok": False,
            "error": f"⛔ 共桶隐性关闭被拒：会话桶 {session_id} 内有多个窗口在跑，本窗未解析出窗口身份，且未指定 --activation-id",
            "hint": "从 gate 输出取 current_activation_id 后重跑：agent_router.py return --activation-id <id>；"
                    "确需无 id 回归时临时设 SIQQIS_ALLOW_IMPLICIT_RETURN=1（会留痕）",
            "rule": "ADR-0399 D2b shared_bucket_implicit_return",
        }, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)


def _bind_commands():
    from scripts.agent import agent_router_commands as commands

    names = [
        "AGENT_REGISTRY",
        "BASE_DIR",
        "MAX_PARALLEL_AGENTS",
        "_build_auto_trace",
        "_build_control_plane_snapshot",
        "_build_long_chain_state",
        "_chain_log_write",
        "_ensure_workspace_guard_with_policy",
        "_extract_cognitive_packet",
        "_find_activation_entry",
        "_find_session_agent",
        "_find_session_agents",
        "_get_active_agents",
        "_get_session_current_entry",
        "_normalize_host_id",
        "_pick_next_action_from_long_chain",
        "_record_host_transition",
        "_remove_active_agent_by_activation",
        "_slim_hook_results",
        "_sync_legacy_focus_fields",
        "_workspace_requirement_for_session",
        "append_log",
        "assess_risk",
        "check_session_memory_lines",
        "generate_governance_hints",
        "get_git_head",
        "get_session_detail_path",
        "get_session_id",
        "get_session_scope",
        "graph_impact_scan",
        "logger",
        "now",
        "read_state",
        "run_return_hooks",
        "scan_changed_files",
        "spawn_deferred_hooks",
        "update_system_state",
        "write_session_memory_from_chain_log",
        "write_state",
    ]
    g = globals()
    for name in names:
        g[name] = getattr(commands, name)
    return commands


def cmd_return(
    status: str = "success",
    source: str = "task",
    trace: dict | None = None,
    return_agent: str | None = None,
    activation_id: str | None = None,
    host_id: str | None = None,
    control_mode: str | None = None,
    transition_reason: str | None = None,
    fallback_level: str = "none",
    verbose: bool = False,
    fast: bool = False,
) -> None:
    _bind_commands()
    """程序化回归。status=success/failed/partial; source=task/governance。
    trace: 可选的执行追踪摘要（files_changed, errors, retries, key_decisions 等）。
    return_agent: 并行模式下指定回归的智能体 ID（可选，默认回归 current_agent）。
    """
    state = read_state()
    env_session = str(os.environ.get("DWS_SESSION") or "").strip()
    if not env_session:
        from scripts.agent.agent_router_state import _resolve_state_session_id

        recovered_session = _resolve_state_session_id(
            state,
            allow_hint=False,
            allow_observed_sessions=True,
            allow_workspace_inference=False,
        )
        if not recovered_session:
            result = {
                "ok": False,
                "error": "⛔ 会话主权缺失：当前终端尚未绑定 DWS_SESSION，禁止 return",
                "hint": "请先执行 gate，并运行 session_init.env_cmd；绑定 session 后再 return",
                "next_action": {
                    "tool": "gate",
                    "command": "python scripts/agent/agent_router.py gate",
                },
            }
            print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            sys.exit(1)
    session_id = get_session_id()
    workspace_required, workspace_reason = _workspace_requirement_for_session(
        state,
        session_id,
        agent_id=state.get("current_agent"),
        task_context=state.get("task_context"),
    )
    session_scope, workspace_guard = _ensure_workspace_guard_with_policy(
        session_id,
        auto_bootstrap=False,
        require_workspace=workspace_required,
        reason=workspace_reason,
    )
    if not workspace_guard["ok"]:
        result = {
            "ok": False,
            "error": "⛔ 工作区门禁：当前窗口未进入本 session 的期望工作区，禁止 return",
            "workspace_guard": workspace_guard,
            "hint": "请先执行 recovery.env_cmd / bootstrap_cmd / workspace_cmd，再重新 return",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)
    enforce_window_ownership(state, session_id=session_id, activation_id=activation_id, command="return")
    resolution = resolve_mutation_target(
        state,
        session_id=session_id,
        command="return",
        activation_id=activation_id,
        agent_id=return_agent,
        no_target_ok=True,
    )
    if not resolution.ok:
        print(json.dumps(resolution.error, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)
    target_entry = resolution.entry
    agent_id = resolution.agent_id

    # 从 active_agents 获取 routed_at（优先 entry 级别）
    routed_at = state.get("routed_at")
    if not target_entry:
        target_entry = None
    if target_entry:
        routed_at = target_entry.get("routed_at", routed_at)

    if not agent_id:
        result = {"ok": True, "action": "return", "message": "当前已在硅炁，无需回归。"}
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return

    # 会话主权校验：不可 return 其他 session 的智能体
    if target_entry and target_entry.get("owner_session") and target_entry["owner_session"] != session_id:
        owner = target_entry["owner_session"]
        result = {
            "ok": False,
            "error": f"⛔ 主权校验失败：{agent_id} 属于 session({owner})，当前 session({session_id}) 无权回归",
            "hint": "只能 return 本窗口路由的智能体",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    # 计算执行时长
    duration = None
    if routed_at:
        try:
            start = datetime.fromisoformat(routed_at.replace("Z", "+00:00"))
            duration = (datetime.now(timezone.utc) - start).total_seconds()
        except Exception:
            pass

    # ── 图记忆增强路由：return 时更新 WorkflowGraph 评分 ──
    try:
        from scripts.agent.workflow_graph import WorkflowGraph

        wg = WorkflowGraph()
        status_score = {"success": 1.0, "partial": 0.5, "failed": 0.0}
        wg_score = status_score.get(status, 0.5)
        if target_entry:
            workflow_graph_node_id = target_entry.get("workflow_graph_node_id") or state.get("workflow_graph_node_id")
        else:
            workflow_graph_node_id = state.get("workflow_graph_node_id")
        if workflow_graph_node_id:
            wg.update_score(workflow_graph_node_id, wg_score)
    except Exception:
        pass

    return _finalize_return_result(
        {
            "status": status,
            "source": source,
            "trace": trace,
            "agent_id": agent_id,
            "state": state,
            "session_id": session_id,
            "session_scope": session_scope,
            "target_entry": target_entry,
            "routed_at": routed_at,
            "duration": duration,
            "host_id": host_id,
            "control_mode": control_mode,
            "transition_reason": transition_reason,
            "fallback_level": fallback_level,
            "verbose": verbose,
            "fast": fast,
        }
    )
