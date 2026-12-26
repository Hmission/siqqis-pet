"""Route output helpers for agent router."""

from __future__ import annotations

import json
from pathlib import Path

_COMPACT_ROUTE_STRIP_KEYS = (
    "long_chain_state",
    "session_views",
    "control_plane",
    "execution_stability_packet",
    "chain_decision",
    "specialist_decision",
    "collaboration_actions",
    "governance_packet",
    "memory_packet",
    "memory_bus",
    "prior_chain_context",
    "governance_6d_context",
    "route_warnings",
    "pitfall_warnings",
    "recon_commands",
    "subconscious_pack",
    "session_context_pack",
)


def _merge_route_detail_file(detail_path: Path, extra: dict) -> None:
    existing: dict = {}
    if detail_path.exists():
        try:
            existing = json.loads(detail_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    bucket = existing.get("route_verbose_only")
    if not isinstance(bucket, dict):
        bucket = {}
    for k, v in extra.items():
        bucket[k] = v
    existing["route_verbose_only"] = bucket
    detail_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")


def _extract_execution_focus(payload: dict | None) -> dict:
    try:
        from scripts.agent.governance_packet import extract_execution_focus

        return extract_execution_focus(payload)
    except Exception:
        return {}


def _apply_compact_route_stdout(
    result: dict,
    *,
    session_id: str,
    trace_id: str | None,
    agent_id: str,
    verbose: bool,
) -> None:
    if verbose:
        return
    _esp = result.get("execution_stability_packet") or {}
    _na = result.get("router_suggestion") or result.get("next_action") or {}
    extra: dict = {}
    for _k in _COMPACT_ROUTE_STRIP_KEYS:
        if _k in result:
            extra[_k] = result.pop(_k)
    for _k in ("node_context",):
        if _k in result:
            extra[_k] = result.pop(_k)
    _tc = result.get("task_context")
    if isinstance(_tc, str) and len(_tc) > 480:
        extra["task_context_full"] = _tc
        result["task_context"] = _tc[:480] + "…"
    _aid = result.get("activation_id")
    if _aid and result.get("current_activation_id") == _aid:
        result.pop("current_activation_id", None)
    if extra:
        _rel = result.get("detail_file")
        _detail_for_merge: Path | None
        if _rel:
            _detail_for_merge = BASE_DIR / _rel
        else:
            _detail_for_merge = get_session_detail_path("route_detail", session_id=session_id, trace_id=trace_id)
            try:
                _detail_for_merge.parent.mkdir(parents=True, exist_ok=True)
                if not _detail_for_merge.exists():
                    _detail_for_merge.write_text("{}", encoding="utf-8")
            except Exception:
                _detail_for_merge = None
        if _detail_for_merge is not None:
            try:
                _merge_route_detail_file(_detail_for_merge, extra)
                result["detail_file"] = str(_detail_for_merge.relative_to(BASE_DIR))
            except Exception:
                pass
    _focus = _extract_execution_focus(_esp)
    if _focus:
        result["execution_focus"] = _focus
    result.setdefault("brief", {})
    if isinstance(result["brief"], dict):
        result["brief"].update(
            {
                "task_shape": result.get("task_shape"),
                "suggested_next_tool": _na.get("tool"),
                "exec_permission": _esp.get("exec_permission"),
                "selected_mirror": _esp.get("selected_mirror"),
            }
        )
        _mainline_packet = result.get("mainline_packet") or {}
        if isinstance(_mainline_packet, dict):
            _mainline_summary = str(_mainline_packet.get("summary", "") or "")
            if _mainline_summary:
                result["brief"]["mainline"] = _mainline_summary[:160]
        _return_closure = result.get("return_closure") or {}
        if isinstance(_return_closure, dict):
            _return_summary = str(_return_closure.get("mainline_summary", "") or "")
            if not _return_summary:
                _return_summary = "改完记得 return 刷新治理投影"
            result["brief"][
                "return_closure"
            ] = f"收尾:{str(_return_closure.get('status', 'pending') or 'pending')} | {_return_summary[:120]}"
    result["detail_entrypoints"] = {
        "verbose_route": f"python scripts/agent/agent_router.py route --agent {agent_id} --verbose",
        "status": "python scripts/agent/agent_router.py status --verbose",
        "agent_list": "python scripts/agent/agent_router.py list",
    }


def _bind_route_result_support():
    from scripts.agent import agent_router_route_result_support as route_result_support

    route_result_support._bind_route_support()
    g = globals()
    for name in dir(route_result_support):
        if name.startswith("__"):
            continue
        g[name] = getattr(route_result_support, name)
    return route_result_support


def emit_route_result(route_ctx: dict) -> None:
    _bind_route_result_support()
    result = route_ctx["result"]
    # ── KG blast_radius 注入（无条件，让 route 输出始终可见） ──
    _kg_blast = route_ctx.get("kg_blast_result")
    if _kg_blast:
        result["kg_blast"] = _kg_blast
    agent = route_ctx["agent"]
    agent_id = route_ctx["agent_id"]
    context = route_ctx["context"]
    state = route_ctx["state"]
    session_id = route_ctx["session_id"]
    session_scope = route_ctx["session_scope"]
    activation_entry = route_ctx["activation_entry"]
    chain_decision = route_ctx["chain_decision"]
    specialist_decision = route_ctx["specialist_decision"]
    confirm_lock = route_ctx["confirm_lock"]
    drift_lock = route_ctx["drift_lock"]
    route_model_gate = route_ctx["route_model_gate"]
    route_selected_mirror = route_ctx["route_selected_mirror"]
    host_transition = route_ctx["host_transition"]
    verbose = bool(route_ctx.get("verbose", False))
    # 9D-DNC: route 写 chain_log 条目（夜间蒸馏聚合数据源）
    _sub_pack_info = result.get("subconscious_pack") or {}
    _chain_log_write(
        trace_id=state["trace_id"],
        agent_id=agent_id,
        agent_name=agent["name"],
        status="routed",
        phase="route",
        session_id=session_id,
        activation_id=activation_entry.get("activation_id"),
        parent_activation_id=activation_entry.get("parent_activation_id"),
        parent_trace_id=activation_entry.get("parent_trace_id"),
        git_branch=session_scope.get("git_branch"),
        git_worktree_root=session_scope.get("git_worktree_root"),
        git_worktree_name=session_scope.get("git_worktree_name"),
        chain_id=(chain_decision or {}).get("recommended_chain"),
        extra={
            "model_gate": _sub_pack_info.get("model_gate") or {},
            "selected_mirror": _sub_pack_info.get("selected_mirror", ""),
            "confirm_lock": dict(state.get("confirm_lock") or {}),
            "drift_lock": dict(state.get("drift_lock") or {}),
            "chain_decision": chain_decision,
            "specialist_decision": specialist_decision,
            "execution_stability_packet": result.get("execution_stability_packet") or {},
        },
    )

    # GOV-DB-4: route 事件写入 PostgreSQL
    try:
        from scripts.database.gov_db_utils import insert_routing_event

        insert_routing_event(
            trace_id=activation_entry.get("trace_id", ""),
            agent_id=agent_id,
            agent_name=agent.get("name"),
            action="route",
            status="success",
        )
    except Exception:
        pass
    # ── COST-OPT: 任务成本分级（DS v4 pro 重校准：T2 默认主力）──
    _task_ctx = (context or "").lower()
    _agent_type = agent.get("type", "")
    if _agent_type in ("governance", "治理") or agent_id in ("gui-zhe", "lao-gui"):
        result["cost_tier"] = "T0"
        result["cost_hint"] = "治理/索引→零LLM脚本+副脑"
    elif any(kw in _task_ctx for kw in ("文档", "测试", "doc", "test", "侦查", "汇总", "摘要")):
        result["cost_tier"] = "T1"
        result["cost_hint"] = "文档/测试/侦查→副脑或Gemini优先"
    else:
        result["cost_tier"] = "T2"
        result["cost_hint"] = "DS v4 pro 默认主力（T3 Opus 仅按需后备）"
    # ── TOKEN-OPT-1: 精简输出，重型字段写文件 ──
    _heavy_keys = (
        "manifest_context",
        "graph_preflight",
        "graph_context",
        "cognitive_context",
        "rag_context",
        "pitfall_hints",
    )
    _detail = {}
    for _k in _heavy_keys:
        if _k in result:
            _detail[_k] = result.pop(_k)
    if _detail:
        _detail_path = get_session_detail_path(
            "route_detail", session_id=session_id, trace_id=activation_entry.get("trace_id")
        )
        try:
            _detail_path.write_text(json.dumps(_detail, ensure_ascii=False, indent=2), encoding="utf-8")
            result["detail_file"] = str(_detail_path.relative_to(BASE_DIR))
        except Exception:
            result.update(_detail)
    try:
        from scripts.agent.agent_router_collab_support import gate_observability_envelope

        _gp = state.get("governance_pending")
        _gov_req = (
            list(_gp.get("required", []))
            if isinstance(_gp, dict) and isinstance(_gp.get("required"), list) and _gp.get("required")
            else None
        )
        if _gov_req:
            result.update(
                gate_observability_envelope(
                    state=state,
                    session_id=session_id,
                    gate_posture="governance_blocked",
                    current_activation_id=activation_entry.get("activation_id"),
                    active_agent_id=agent_id,
                    my_agent=activation_entry,
                    governance_required=_gov_req,
                    exec_packet_summary=result.get("execution_stability_packet"),
                )
            )
        else:
            result.update(
                gate_observability_envelope(
                    state=state,
                    session_id=session_id,
                    gate_posture="agent_active",
                    current_activation_id=activation_entry.get("activation_id"),
                    active_agent_id=agent_id,
                    my_agent=activation_entry,
                    exec_packet_summary=result.get("execution_stability_packet"),
                )
            )
    except Exception:
        pass
    # W2 · BROWSER_MCP_LEASE_SOP §三：route 主成功路径注入浏览器槽位状态
    # · 错误早 return 分支不注入（错误时 lease 状态对决策无意义）
    try:
        from scripts.agent.agent_router_browser_lease import inject_browser_lease as _inject_bl

        _inject_bl(result, owner_session=session_id)
    except Exception:
        pass
    from scripts.agent.agent_router_stdout import compact_router_stdout_enabled, emit_compact_router_stdout

    if compact_router_stdout_enabled(verbose=verbose):
        emit_compact_router_stdout("route", result)
        return
    _apply_compact_route_stdout(
        result,
        session_id=session_id,
        trace_id=activation_entry.get("trace_id"),
        agent_id=agent_id,
        verbose=verbose,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


# ============================================================
# ============================================================
# 回归命令
# ============================================================
