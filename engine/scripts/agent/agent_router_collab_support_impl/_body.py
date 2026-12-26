"""协作/门禁命令 support 模块，承接 agent_router_commands 后半段大体积实现。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from scripts.agent.agent_router_command_helpers import build_high_order_guard
from scripts.agent.agent_router_stdout import emit_router_stdout
from scripts.agent.agent_router_sovereignty import (
    mark_activation_terminal,
    resolve_mutation_target,
)

_SESSION_CORR_REL = Path("data/governance/session_correlation.json")


def _session_corr_path() -> Path:
    """解析 session_correlation.json 的落盘路径（优先 NAS 根）。"""
    try:
        from scripts.agent.agent_router_state import _DATA_ROOT as _DR

        return _DR / "governance" / "session_correlation.json"
    except Exception:
        return _SESSION_CORR_REL


def _apply_evolution_enrichment(finalized: dict) -> dict:
    """附加 pending_proposals（规则 + 谱系 + 自动队列）。"""
    try:
        from scripts.governance.gate_evolution_pack import enrich_gate_evolution_fields

        return enrich_gate_evolution_fields(finalized)
    except Exception:
        return finalized


def _subconscious_gate_patrol() -> None:
    """Gate patrol reaps expired shards without deleting other live sessions."""
    from utils.subconscious_files import cleanup_stale_subconscious_files

    try:
        rules_dir = Path(__file__).resolve().parents[3] / ".cursor" / "rules"
        cleanup_stale_subconscious_files(rules_dir)
    except (OSError, ValueError):
        pass  # Cleanup cannot block gate; unsafe paths are left untouched.


def _persist_session_correlation_snapshot(state: dict, session_id: str, current_activation_id: str | None) -> None:
    """落盘 trace/activation/session，供 model_usage_context 在无 DWS_* 环境变量时回退合并。"""
    try:
        target = _session_corr_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "trace_id": str(state.get("trace_id") or "").strip(),
            "activation_id": str(current_activation_id or "").strip(),
            "dws_session": str(session_id or "").strip(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _build_operational_commitments_summary(session_id: str, agent_id: str | None = None) -> dict:
    """Read-only scoped commitments summary for gate/status surfaces."""
    try:
        from scripts.agent.operational_commitments import summarize_commitments

        return summarize_commitments(
            session_key=str(session_id or ""),
            agent_id=str(agent_id or ""),
        )
    except Exception as exc:
        return {
            "_type": "operational_commitments_summary",
            "session_key": str(session_id or ""),
            "agent_id": str(agent_id or ""),
            "pending_count": 0,
            "due_count": 0,
            "next_due_at": "",
            "source": "data/sharingan/commitments/commitments.jsonl",
            "boundary": "read_only_not_awakeable",
            "error": f"{type(exc).__name__}: {exc}",
        }


def _bind_commands():
    from scripts.agent import agent_router_commands as commands

    names = [
        "AGENT_REGISTRY",
        "BASE_DIR",
        "GATE_HEARTBEAT_TIMEOUT",
        "MAX_PARALLEL_AGENTS",
        "SESSION_ENV_VAR",
        "_add_active_agent",
        "_append_gate_audit",
        "_build_control_plane_snapshot",
        "_build_handoff_carry_context",
        "_build_long_chain_state",
        "_build_session_observability",
        "_chain_log_write",
        "_check_model_connectivity",
        "_collect_gate_perception_fast",
        "_collect_perception",
        "_detect_drift_lock",
        "_ensure_workspace_guard_with_policy",
        "_find_activation_entry",
        "_find_session_agent",
        "_find_session_agents",
        "_get_active_agents",
        "_get_other_sessions",
        "_get_session_current_entry",
        "_infer_specialist_decision",
        "_infer_task_shape",
        "_pick_next_action_from_collaboration",
        "_pick_next_action_from_long_chain",
        "_remove_active_agent_by_activation",
        "_runtime_gate",
        "_sync_legacy_focus_fields",
        "_truncate_to_budget",
        "_workspace_requirement_for_session",
        "append_log",
        "cleanup_stale_sessions",
        "get_session_id",
        "get_session_scope",
        "logger",
        "now",
        "read_deferred_results",
        "read_state",
        "write_state",
    ]
    g = globals()
    for name in names:
        g[name] = getattr(commands, name)
    return commands


# ── stale 阈值 ──────────────────────────────────
STALE_THRESHOLD = 50  # 门禁回收stale专工数超阈值→强制提示session_closure


def cmd_handoff(to_agent: str, reason: str = "", from_activation_id: str | None = None) -> None:
    _bind_commands()
    state = read_state()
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
            "error": "⛔ 工作区门禁：当前窗口未进入本 session 的期望工作区，禁止 handoff",
            "workspace_guard": workspace_guard,
            "hint": "请先执行 recovery.env_cmd / bootstrap_cmd / workspace_cmd，再重新 handoff",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)
    resolution = resolve_mutation_target(
        state,
        session_id=session_id,
        command="handoff",
        activation_id=from_activation_id,
    )
    if not resolution.ok:
        result = dict(resolution.error or {})
        if result.get("code") == "activation_ambiguous":
            result["hint"] = "请使用 --from-activation 指定要移交的实例"
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    source_entry = resolution.entry
    from_agent = resolution.agent_id

    if not from_agent:
        result = {"ok": False, "error": "当前无活跃智能体，无法移交"}
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    if source_entry and source_entry.get("owner_session") and source_entry["owner_session"] != session_id:
        result = {"ok": False, "error": f"⛔ 主权校验失败：{from_agent} 不属于当前 session"}
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    if to_agent not in AGENT_REGISTRY:
        result = {"ok": False, "error": f"未知智能体: {to_agent}", "valid_agents": ", ".join(AGENT_REGISTRY.keys())}
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    from_info = AGENT_REGISTRY.get(from_agent, {})
    to_info = AGENT_REGISTRY[to_agent]

    import logging as _hlog_mod

    _hlog_mod.getLogger("governance.handoff").warning(
        "[GOV-HANDOFF] %s→%s: handoff 绕过硅炁决策。" "推荐路径: return --status partial。原因: %s",
        from_agent,
        to_agent,
        reason,
    )

    append_log(
        {
            "event": "handoff",
            "from_agent": from_agent,
            "from_activation_id": source_entry.get("activation_id") if source_entry else None,
            "to_agent": to_agent,
            "trace_id": source_entry.get("trace_id") if source_entry else state.get("trace_id"),
            "reason": reason,
            "session_id": session_id,
            "timestamp": now(),
            "advisory_only": True,
        }
    )

    source_packet = (
        (state.get("activation_packets") or {}).get(source_entry.get("activation_id")) if source_entry else None
    )

    result = {
        "ok": True,
        "action": "handoff",
        "trace_id": source_entry.get("trace_id") if source_entry else state.get("trace_id", "unknown"),
        "from_agent": from_agent,
        "from_activation_id": source_entry.get("activation_id") if source_entry else None,
        "from_name": from_info.get("name", from_agent),
        "to_agent": to_agent,
        "to_name": to_info["name"],
        "to_self": to_info["self"],
        "skill_path": to_info["skill_path"],
        "reason": reason,
        "advisory_only": True,
        "handoff_status": "suggestion_only",
        "routing_authority": {
            "owner": "siqqis",
            "specialist_may_only_suggest": True,
            "activation_changes_require_route": True,
        },
        "router_suggestion": {
            "tool": "router_route_suggestion",
            "args": {"agent_id": to_agent},
            "hint": f"建议由硅炁 route 到 {to_info['name']}（{to_agent}）",
            "advisory_only": True,
            "requires_explicit_route": True,
        },
    }
    try:
        from scripts.agent.memory_bus import assemble_memory_package

        _handoff_mem_pkg = assemble_memory_package(
            agent_id=to_agent,
            trace_id=source_entry.get("trace_id") if source_entry else state.get("trace_id", ""),
            env="cursor",
            task_hint=reason or "",
            prior_trace_id=source_entry.get("trace_id") if source_entry else None,
            stats_only=True,
            sync_to_qoder=True,
        )
        _handoff_mem_stats = _handoff_mem_pkg.pop("_stats", {})
        if _handoff_mem_stats:
            result["memory_bus"] = {
                "total_tokens": _handoff_mem_stats.get("total_tokens", 0),
                "storage_only_tokens": _handoff_mem_stats.get("storage_only_tokens", 0),
                "utilization": _handoff_mem_stats.get("utilization", 0),
                "empty_dimensions": _handoff_mem_stats.get("empty_dimensions", 0),
                "latency_ms": _handoff_mem_stats.get("latency_ms", 0),
            }
    except Exception as _handoff_mem_err:
        logger.debug("handoff memory_bus 装填失败: %s", _handoff_mem_err)
    try:
        from scripts.agent.governance_packet import build_governance_packet_from_perception

        _handoff_perception = state.get("perception") or {}
        _handoff_trace_id = source_entry.get("trace_id") if source_entry else state.get("trace_id", "")
        _handoff_packet = build_governance_packet_from_perception(_handoff_perception, _handoff_trace_id)
        if not _handoff_packet.is_empty():
            result["governance_packet"] = _handoff_packet.to_summary_dict()
    except Exception as _handoff_gp_err:
        logger.debug("handoff governance_packet 构建失败: %s", _handoff_gp_err)
    if source_packet:
        _handoff_packet_for_carry = {
            **source_packet,
            "parent_activation_id": source_entry.get("activation_id") if source_entry else None,
            "trace_id": source_entry.get("trace_id") if source_entry else source_packet.get("trace_id"),
            "handoff_reason": reason,
            "specialist_decision": dict(
                source_packet.get("specialist_decision")
                or source_entry.get("specialist_decision")
                or state.get("last_specialist_decision")
                or {}
            ),
        }
        if source_packet.get("mainline_packet") and not result.get("mainline_packet"):
            result["mainline_packet"] = dict(source_packet.get("mainline_packet") or {})
        if source_packet.get("return_closure") and not result.get("return_closure"):
            result["return_closure"] = dict(source_packet.get("return_closure") or {})
        if result.get("governance_packet") and not _handoff_packet_for_carry.get("governance_packet"):
            _handoff_packet_for_carry["governance_packet"] = result.get("governance_packet")
        carry_context = _build_handoff_carry_context(_handoff_packet_for_carry)
        if carry_context:
            result["carry_context"] = carry_context
            return_signal_summary = carry_context.get("return_signal_summary")
            if isinstance(return_signal_summary, str) and return_signal_summary:
                result["return_signal"] = return_signal_summary[:120]
            context_guidance = []
            if isinstance(return_signal_summary, str) and return_signal_summary:
                context_guidance.append(f"↩ 上轮收尾: {return_signal_summary[:120]}")
            handoff_min_pack = carry_context.get("handoff_min_pack")
            if isinstance(handoff_min_pack, dict):
                handoff_reason = handoff_min_pack.get("handoff_reason")
                if isinstance(handoff_reason, str) and handoff_reason:
                    context_guidance.append(f"🤝 本次交接: {handoff_reason[:120]}")
                open_questions = handoff_min_pack.get("open_questions")
                if isinstance(open_questions, list) and open_questions:
                    context_guidance.append(f"❓ 待解问题: {'; '.join(str(item) for item in open_questions[:2])[:120]}")
            if context_guidance:
                result["context_guidance"] = context_guidance[:4]
    ctx = state.get("task_context")
    if ctx:
        result["task_context"] = ctx
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


def cmd_cancel(activation_id: str | None = None) -> None:
    _bind_commands()
    state = read_state()
    session_id = get_session_id()
    session_scope = get_session_scope(session_id)
    from scripts.agent.agent_router_return_support import enforce_window_ownership

    enforce_window_ownership(state, session_id=session_id, activation_id=activation_id, command="cancel")
    resolution = resolve_mutation_target(
        state,
        session_id=session_id,
        command="cancel",
        activation_id=activation_id,
        no_target_ok=True,
    )
    if not resolution.ok:
        result = dict(resolution.error or {})
        if result.get("code") == "activation_ambiguous":
            result["hint"] = "请使用 --activation-id 指定要取消的实例"
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    source_entry = resolution.entry
    agent_id = resolution.agent_id
    activation_id = source_entry.get("activation_id") if source_entry else None

    if not agent_id:
        result = {"ok": True, "action": "cancel", "message": "当前已在硅炁，无需取消。"}
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return

    target_entry = source_entry

    agent_name = AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id)
    append_log(
        {
            "event": "cancel",
            "agent": agent_id,
            "activation_id": activation_id,
            "timestamp": now(),
        }
    )

    _trace_id = target_entry.get("trace_id") if target_entry else state.get("trace_id", "unknown")
    _routed_at = target_entry.get("routed_at") if target_entry else state.get("routed_at")
    _duration = None
    if _routed_at:
        try:
            start = datetime.fromisoformat(_routed_at.replace("Z", "+00:00"))
            _duration = (datetime.now(timezone.utc) - start).total_seconds()
        except Exception:
            pass
    mark_activation_terminal(
        state,
        entry=target_entry,
        session_id=session_id,
        status="cancelled",
        command="cancel",
        timestamp=now(),
    )
    _chain_log_write(
        trace_id=_trace_id,
        agent_id=agent_id,
        agent_name=agent_name,
        status="cancelled",
        duration_seconds=_duration,
        phase="interrupted",
        session_id=session_id,
        activation_id=activation_id,
        parent_activation_id=target_entry.get("parent_activation_id") if target_entry else None,
        parent_trace_id=target_entry.get("parent_trace_id") if target_entry else None,
        git_branch=session_scope.get("git_branch"),
        git_worktree_root=session_scope.get("git_worktree_root"),
        git_worktree_name=session_scope.get("git_worktree_name"),
    )

    pending = state.get("governance_pending")
    _remove_active_agent_by_activation(state, activation_id)
    remaining = _get_active_agents(state)
    if remaining:
        _sync_legacy_focus_fields(state, session_id)
    else:
        _sync_legacy_focus_fields(state, session_id)
    governance_cleared = False
    governance_remaining = None
    if pending and isinstance(pending.get("required"), list):
        required = list(pending["required"])
        if agent_id in required:
            required = [req for req in required if req != agent_id]
            governance_cleared = True
        if required:
            pending["required"] = required
            state["governance_pending"] = pending
            governance_remaining = required
        else:
            state.pop("governance_pending", None)
            governance_remaining = []
    write_state(state)

    result = {"ok": True, "action": "cancel", "cancelled_agent": agent_id, "cancelled_name": agent_name}
    if governance_cleared:
        result["governance_cleared"] = True
        result["governance_remaining"] = governance_remaining
    elif pending:
        result["governance_preserved"] = True
        result["governance_remaining"] = pending.get("required", [])
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


def _compact_gate_perception(perception: dict | None, exec_packet_summary: dict | None = None) -> dict:
    perception = dict(perception or {})
    exec_packet_summary = dict(exec_packet_summary or {})
    execution_stability = dict(perception.get("execution_stability") or {})
    compact = {
        "governance_score": perception.get("governance_score"),
        "auto_brief": perception.get("auto_brief", ""),
        "inbox_pending": perception.get("inbox_pending"),
        # 大王收件箱与专工信箱是两个面，不得共用一个「收件箱」名字报数（ADR-0379）
        "king_inbox_unread": perception.get("king_inbox_unread"),
        "cursor_model_identity": perception.get("cursor_model_identity", ""),
        "execution_stability_status": (
            perception.get("execution_stability_status")
            or execution_stability.get("status")
            or exec_packet_summary.get("validation_status", "")
        ),
    }
    _emb = dict(exec_packet_summary.get("embodied_posture") or {})
    _pp = _emb.get("proprioceptive_pulse") if isinstance(_emb, dict) else None
    if isinstance(_pp, dict) and _pp.get("v") is not None:
        compact["body_feeling"] = str(_pp.get("body_feeling", "") or "").strip()
        compact["pulse"] = {k: _pp[k] for k in ("v", "p", "l", "c", "t", "g") if k in _pp}
    _ilc = perception.get("individual_layer_compressed")
    if isinstance(_ilc, dict) and _ilc:
        compact["individual_layer_compressed"] = _ilc
    # ── L0: KG骨架注入（gate context 常驻）──
    _ks = perception.get("kg_skeleton")
    if isinstance(_ks, dict) and _ks:
        compact["kg_skeleton"] = _ks
    # ── L0: kg_skeleton_loaded 显式标记 (§3 P0) ──
    if perception.get("kg_skeleton_loaded"):
        compact["kg_skeleton_loaded"] = True
    # ── L5: KG 查询提示（预计算）──
    _kqh = perception.get("kg_query_hints")
    if isinstance(_kqh, dict) and _kqh:
        compact["kg_query_hints"] = _kqh
    return {key: value for key, value in compact.items() if value not in (None, "", [], {})}


def _build_gate_long_chain_one_liner(long_chain_state: dict | None) -> str | None:
    """精简 gate 用：一行波次+闸门+判型+续行决策（默认 stdout 不贴整包 long_chain_state）。"""
    lcs = dict(long_chain_state or {})
    if not lcs:
        return None
    cw = dict(lcs.get("current_wave") or {})
    tg = dict(lcs.get("transition_gate") or {})
    wave_id = str(cw.get("wave_id") or "").strip() or "-"
    tg_status = str(tg.get("status") or "").strip() or "holding"
    shape = str(lcs.get("task_shape") or cw.get("task_shape") or "").strip()
    cont = str(lcs.get("continuation_decision") or "").strip()
    parts = [wave_id, tg_status]
    if shape:
        parts.append(shape[:12])
    if cont:
        if cont == "continue_current_wave":
            parts.append("continue")
        else:
            parts.append(cont[:18])
    line = "|".join(parts)
    return line[:80] if line else None


def _build_gate_mainline_packet(
    *,
    state: dict | None,
    current_activation_id: str | None,
    my_agent: dict | None,
    long_chain_state: dict | None,
) -> dict | None:
    state = dict(state or {})
    activation_id = str(current_activation_id or (my_agent or {}).get("activation_id") or "")
    activation_packet = {}
    packets = state.get("activation_packets")
    if isinstance(packets, dict) and activation_id:
        activation_packet = dict(packets.get(activation_id) or {})
    cached = activation_packet.get("mainline_packet") or (my_agent or {}).get("mainline_packet")
    if isinstance(cached, dict) and cached:
        return dict(cached)
    try:
        from scripts.agent.continuity_contract import build_task_context_contract
        from scripts.agent.governance_packet import build_mainline_packet

        return (
            build_mainline_packet(
                trace_id=str(state.get("trace_id", "") or ""),
                task_contract=build_task_context_contract(state.get("task_context")),
                long_chain_state=long_chain_state,
                governance_6d=activation_packet.get("cognitive_activation_packet") or {},
                chain_decision=dict((my_agent or {}).get("chain_decision") or state.get("last_chain_decision") or {}),
                specialist_decision=dict(
                    (my_agent or {}).get("specialist_decision") or state.get("last_specialist_decision") or {}
                ),
            )
            or None
        )
    except Exception:
        return None


def _build_gate_return_closure(
    *,
    state: dict | None,
    current_activation_id: str | None,
    my_agent: dict | None,
) -> dict | None:
    """gate 收尾读数单点出口：先取原始包，再用**真实终态**纠正过期投影。

    病灶（2026-11-23 实测）：原实现三个分支（agent 缓存 / 已存 activation 包 / 兜底重建）
    都可能带着 route 时刻的 `status="pending"`，兜底更是硬编码 pending；
    即使该 activation 已 `returned:success`、长链收口契约已 closed，gate 仍恒报「收尾:pending」。
    这是黑名单 #1「过期投影比缺失更危险」——不是没记，是记了却拿旧快照冒充现状。
    """
    state = dict(state or {})
    history = list(state.get("history") or [])
    recent = next((h for h in reversed(history) if (h or {}).get("activation_id")), None)
    recent_id = str((recent or {}).get("activation_id") or "")
    packet = _build_gate_return_closure_raw(
        state=state, current_activation_id=current_activation_id, my_agent=my_agent
    )
    # raw 的兜底扫描会挑「最后一个带 stored closure 的包」——fast return 不写该字段，
    # 于是它可能挑到几天前那一波（实测挑中 11-17 的旧 activation，gate 念了六天前的 pending）。
    # 以 history 最近一波为准：它才是本窗刚发生的事。
    if recent_id and recent_id != str((packet or {}).get("activation_id") or ""):
        try:
            from scripts.agent.agent_router_command_helpers import build_return_closure_packet

            _p = (state.get("activation_packets") or {}).get(recent_id) or {}
            packet = build_return_closure_packet(
                agent_id=str((recent or {}).get("agent") or ""),
                activation_id=recent_id,
                trace_id=str(_p.get("trace_id") or state.get("trace_id") or ""),
                routed_at=str((recent or {}).get("routed_at") or ""),
                task_context=state.get("task_context"),
                mainline_packet=_p.get("mainline_packet") if isinstance(_p.get("mainline_packet"), dict) else {},
                status="pending",
            ) or packet
        except Exception:
            pass
    if not isinstance(packet, dict) or not packet:
        return packet
    activation_id = str(packet.get("activation_id") or current_activation_id
                        or (my_agent or {}).get("activation_id") or "")
    terminal = (state.get("terminal_activations") or {}).get(activation_id) or {}
    term_status = str(terminal.get("status") or "")
    # 会话态可能不带 terminal_activations（实测为 0 条），此时 history.returned_at 是等价终态证据
    returned_at = str((recent or {}).get("returned_at") or "") if recent_id == activation_id else ""
    contract = ((state.get("long_chain_state") or {}).get("closure_contract") or {})
    if term_status.startswith("returned:"):
        resolved = "closed" if contract.get("done") else term_status.split(":", 1)[1]
    elif returned_at:
        resolved = "closed" if contract.get("done") else str(contract.get("return_status") or "returned")
    else:
        return packet  # 尚未回归，pending 是真实态，不动
    out = dict(packet)
    out["status"] = resolved
    if contract.get("validation_status"):
        out["validation_status"] = str(contract["validation_status"])
    if contract.get("status"):
        out["closure_status"] = str(contract["status"])
    try:
        from scripts.agent.agent_router_command_helpers import summarize_return_signal

        out["signal_summary"] = summarize_return_signal(out)
    except Exception:
        out.pop("signal_summary", None)
    return out


def _build_gate_return_closure_raw(
    *,
    state: dict | None,
    current_activation_id: str | None,
    my_agent: dict | None,
) -> dict | None:
    state = dict(state or {})
    activation_id = str(current_activation_id or (my_agent or {}).get("activation_id") or "")
    packets = state.get("activation_packets")
    cached_from_agent = (my_agent or {}).get("return_closure")
    if isinstance(cached_from_agent, dict) and cached_from_agent:
        return dict(cached_from_agent)
    if not isinstance(packets, dict):
        return None
    if not activation_id:
        session_id = get_session_id()
        history = list(state.get("history") or [])
        for entry in reversed(history):
            candidate_id = str((entry or {}).get("activation_id") or "")
            if not candidate_id:
                continue
            candidate_packet = packets.get(candidate_id)
            if not isinstance(candidate_packet, dict):
                continue
            if str(candidate_packet.get("session_id") or "") != session_id:
                continue
            closure = candidate_packet.get("return_closure")
            if isinstance(closure, dict) and closure:
                return dict(closure)
        for candidate_id, candidate_packet in reversed(list(packets.items())):
            if not isinstance(candidate_packet, dict):
                continue
            if str(candidate_packet.get("session_id") or "") != session_id:
                continue
            closure = candidate_packet.get("return_closure")
            if isinstance(closure, dict) and closure:
                return dict(closure)
        return None
    packet = packets.get(activation_id)
    if isinstance(packet, dict):
        closure = packet.get("return_closure")
        if isinstance(closure, dict) and closure:
            return dict(closure)
        try:
            from scripts.agent.agent_router_command_helpers import build_return_closure_packet

            return (
                build_return_closure_packet(
                    agent_id=str((my_agent or {}).get("id") or (packet or {}).get("agent_id") or ""),
                    activation_id=activation_id,
                    trace_id=str((packet or {}).get("trace_id") or state.get("trace_id") or ""),
                    routed_at=str((my_agent or {}).get("routed_at") or (packet or {}).get("routed_at") or ""),
                    task_context=state.get("task_context"),
                    mainline_packet=(
                        packet.get("mainline_packet") if isinstance(packet.get("mainline_packet"), dict) else {}
                    ),
                    status="pending",
                )
                or None
            )
        except Exception:
            return None
    return None


def _build_gate_brief(
    perception: dict | None,
    exec_packet_summary: dict | None = None,
    *,
    other_sessions_count: int = 0,
    long_chain_state: dict | None = None,
    mainline_packet: dict | None = None,
    return_closure: dict | None = None,
) -> dict:
    perception = dict(perception or {})
    exec_packet_summary = dict(exec_packet_summary or {})
    brief = {
        "auto_brief": perception.get("auto_brief", ""),
        "governance_score": perception.get("governance_score"),
        "inbox_pending": perception.get("inbox_pending"),
        "king_inbox_unread": perception.get("king_inbox_unread"),
        "exec_permission": exec_packet_summary.get("exec_permission", ""),
        "selected_mirror": exec_packet_summary.get("selected_mirror", ""),
        "human_brief": exec_packet_summary.get("human_brief", ""),
        "other_sessions": other_sessions_count if other_sessions_count else None,
    }
    _lc1 = _build_gate_long_chain_one_liner(long_chain_state)
    if _lc1:
        brief["long_chain"] = _lc1
    _mainline = dict(mainline_packet or {})
    _mainline_summary = str(_mainline.get("summary", "") or "")
    if _mainline_summary:
        brief["mainline"] = _mainline_summary[:160]
    _return_closure = dict(return_closure or {})
    if _return_closure:
        _status = str(_return_closure.get("status", "") or "pending")
        _signal = str(_return_closure.get("signal_summary", "") or "").strip()
        _summary = str(
            _return_closure.get("mainline_summary")
            or _return_closure.get("mainline_goal")
            or "改完记得return刷新治理投影"
        )
        if _signal:
            brief["return_signal"] = _signal[:120]
            brief["return_closure"] = f"收尾:{_status} | {_signal[:48]} | {_summary[:84]}"
        else:
            brief["return_closure"] = f"收尾:{_status} | {_summary[:120]}"
    _ilc = (perception or {}).get("individual_layer_compressed") or {}
    if isinstance(_ilc, dict):
        _emo = _ilc.get("emotion_posture") or {}
        if isinstance(_emo, dict) and _emo.get("label"):
            brief["individual_emotion"] = str(_emo.get("label"))
        _mir = _ilc.get("self_mirror") or {}
        if isinstance(_mir, dict) and _mir.get("selected_mirror"):
            brief["individual_mirror"] = str(_mir.get("selected_mirror"))[:48]
    return {key: value for key, value in brief.items() if value not in (None, "", [], {})}


def _extract_execution_focus(payload: dict | None) -> dict:
    try:
        from scripts.agent.governance_packet import extract_execution_focus

        return extract_execution_focus(payload)
    except Exception:
        return {}


def _resolve_status_execution_focus(
    *,
    state: dict | None,
    session_id: str,
    current_activation_id: str | None,
    my_agent: dict | None = None,
    exec_packet_summary: dict | None = None,
) -> dict:
    focus = _extract_execution_focus(exec_packet_summary)
    if focus:
        return focus
    agent_entry = dict(my_agent or {})
    focus = _extract_execution_focus(agent_entry.get("model_gate"))
    if focus:
        return focus
    packets = dict((state or {}).get("activation_packets") or {})
    if current_activation_id:
        packet = dict(packets.get(current_activation_id) or {})
        focus = _extract_execution_focus(packet.get("execution_stability_packet")) or _extract_execution_focus(
            packet.get("model_gate")
        )
        if focus:
            return focus
    for history_entry in reversed(list((state or {}).get("history") or [])):
        activation_id = str((history_entry or {}).get("activation_id") or "")
        if not activation_id:
            continue
        packet = dict(packets.get(activation_id) or {})
        if str(packet.get("session_id") or "") not in ("", session_id):
            continue
        focus = _extract_execution_focus(packet.get("execution_stability_packet")) or _extract_execution_focus(
            packet.get("model_gate")
        )
        if focus:
            return focus
    for activation_id, packet_obj in reversed(list(packets.items())):
        packet = dict(packet_obj or {})
        if str(packet.get("session_id") or "") not in ("", session_id):
            continue
        focus = _extract_execution_focus(packet.get("execution_stability_packet")) or _extract_execution_focus(
            packet.get("model_gate")
        )
        if focus:
            return focus
    return {}


_GATE_TASK_DIGEST_MAX = 600
_GATE_ANNOUNCEMENT_MAX = 520


def _enforce_exec_permission_for_gate(summary: dict | None, posture: str) -> dict:
    """在 gate 非执行态下强制收紧 exec_permission，避免 idle/阻塞态误报 allow。"""
    merged = dict(summary or {})
    denied_postures = {"idle", "governance_blocked", "workspace_blocked", "lock_blocked"}
    if posture in denied_postures:
        merged["exec_permission"] = "deny"
        if posture == "idle":
            merged["human_brief"] = "当前无专工在岗，必须先 route 成功并进入 agent_active 后才能执行开发。"
        elif posture == "governance_blocked":
            merged["human_brief"] = "治理门禁未放行，仅允许先路由到必选治理专工。"
        elif posture == "workspace_blocked":
            merged["human_brief"] = "工作区门禁未放行，需先完成 env/workspace 自愈后再执行。"
        else:
            merged["human_brief"] = "执行硬锁生效，当前仅允许侦查/分析，不允许副作用执行。"
    elif posture == "agent_active":
        merged["exec_permission"] = "allow"
    return merged


def _task_context_fingerprint(text: str | None) -> str:
    raw = (text or "").strip()
    if not raw:
        return "0"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _squash_task_context_for_digest(raw: str) -> str:
    t = (raw or "").strip()
    if not t:
        return ""
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    joined = " | ".join(lines[:24]) if lines else t
    return " ".join(joined.split())


def _build_gate_task_digest(state: dict) -> dict:
    raw = str(state.get("task_context") or "").strip()
    if not raw:
        return {
            "source": "empty",
            "text": "未登记任务摘要；请先绑定当前 session 的任务，再 route",
            "truncated": False,
        }
    from scripts.agent.agent_router_command_helpers import compact_task_summary_text

    squashed = _squash_task_context_for_digest(raw)
    text = compact_task_summary_text(squashed, max_len=220)
    if not text:
        text = squashed[:_GATE_TASK_DIGEST_MAX]
    truncated = text != squashed or len(squashed) > _GATE_TASK_DIGEST_MAX
    if len(text) > _GATE_TASK_DIGEST_MAX:
        text = text[:_GATE_TASK_DIGEST_MAX] + "…"
    return {"source": "task_context", "text": text, "truncated": truncated}


def _last_route_meta(state: dict) -> dict | None:
    hist = state.get("history") or []
    if not hist:
        return None
    last = hist[-1]
    if not isinstance(last, dict):
        return None
    aid = last.get("agent") or last.get("agent_id")
    if not aid:
        return None
    reg = AGENT_REGISTRY.get(aid, {})
    return {
        "last_route_agent": aid,
        "last_route_agent_name": reg.get("name", aid),
        "last_route_agent_self": (reg.get("self") or "").strip(),
        "last_route_at": last.get("timestamp") or last.get("routed_at") or "",
    }


def _build_gate_specialist_record(agent_id: str, my_agent: dict | None) -> dict:
    agent = AGENT_REGISTRY.get(agent_id, {})
    return {
        "agent_id": agent_id,
        "name": agent.get("name", agent_id),
        "self": (agent.get("self") or "").strip(),
        "emoji": agent.get("emoji") or "🎭",
        "activation_id": (my_agent or {}).get("activation_id"),
        "phase": (my_agent or {}).get("phase", "executing"),
    }


def _build_actor_identity(
    *,
    posture: str,
    agent_id: str | None = None,
    activation_id: str | None = None,
    source: str = "router_state",
    fallback_projection: dict | None = None,
) -> dict:
    reg = AGENT_REGISTRY.get(str(agent_id or ""), {})
    fallback_projection = dict(fallback_projection or {})
    fallback_active = str(fallback_projection.get("active") or fallback_projection.get("specialist_id") or "").strip()
    fallback_used = not agent_id and bool(fallback_active)
    return {
        "posture": posture,
        "agent_id": agent_id or None,
        "agent_name": reg.get("name", agent_id) if agent_id else None,
        "agent_self": (reg.get("self") or "").strip() if agent_id else None,
        "activation_id": activation_id or None,
        "source": ("fallback_projection" if fallback_used else source),
        "is_fallback_projection": fallback_used,
        "fallback_agent_id": fallback_active or None,
    }


def _derive_governance_stage(governance_required: list[str] | None, active_agent_id: str | None) -> str:
    required = [str(item).strip() for item in list(governance_required or []) if str(item).strip()]
    if not required:
        return "clear"
    if active_agent_id and active_agent_id in required:
        return "governance_in_progress"
    return "governance_pending"


def _build_execution_guard(posture: str, governance_stage: str) -> dict:
    allow_execute = posture == "agent_active"
    reason_map = {
        "session_unbound": "session_unbound",
        "idle": "route_required",
        "governance_blocked": "governance_route_required",
        "workspace_blocked": "workspace_recovery_required",
        "lock_blocked": "analysis_only_lock",
        "agent_active": "specialist_active",
    }
    return {
        "allow_execute": allow_execute,
        "allow_route": posture
        in {"idle", "governance_blocked", "workspace_blocked", "lock_blocked", "session_unbound"},
        "required_posture": "agent_active",
        "reason": reason_map.get(posture, posture or "unknown"),
        "governance_stage": governance_stage,
    }


def _gate_posture_from_value(gate_val: str) -> str:
    v = (gate_val or "idle").strip()
    if v in ("session_unbound", "governance_blocked", "workspace_blocked", "lock_blocked", "agent_active", "idle"):
        return v
    return v or "idle"


def _build_gate_announcement(
    *,
    posture: str,
    task_text: str,
    specialist: dict | None,
    governance_names: str,
    stale_recovered: bool,
    stale_preview: list[str],
    last_route: dict | None,
) -> str:
    task_short = (task_text or "").strip()
    if len(task_short) > 120:
        task_short = task_short[:117] + "…"

    spec_line = "当前无专工在岗"
    if specialist:
        nm = specialist.get("name") or specialist.get("agent_id") or ""
        slf = (specialist.get("self") or "").strip()
        spec_line = f"{nm}" + (f"（{slf}）" if slf else "") + " 在岗"

    if posture == "session_unbound":
        core = "🧭 硅炁待命 | 专工：当前无专工在岗 | 任务：当前窗口尚未绑定会话；请先执行 session_init.env_cmd"
    elif posture == "governance_blocked":
        core = f"⛔ 硅炁治理门禁 | 必须先路由：{governance_names or '治理专工'} | 专工：待治理路径放行 | 任务：{task_short}"
    elif posture == "workspace_blocked":
        core = f"🧱 硅炁工作区阻塞 | 专工：{spec_line} | 需先完成工作区自愈 | 任务：{task_short}"
    elif posture == "lock_blocked":
        core = f"🔒 硅炁执行硬锁 | 专工：{spec_line} | 仅允许侦查/分析 | 任务：{task_short}"
    elif posture == "agent_active":
        core = f"🏔 硅炁在岗 | 专工：{spec_line} | 任务：{task_short}"
    else:
        extra = ""
        if stale_recovered and stale_preview:
            extra = f" | 已回收专工示例：{', '.join(stale_preview)}"
        elif stale_recovered:
            extra = " | 会话专工已因心跳回收"
        lr = ""
        if last_route and last_route.get("last_route_agent_name"):
            lr = f" | 上次路由：{last_route['last_route_agent_name']}"
            if last_route.get("last_route_at"):
                lr += f" @ {last_route['last_route_at']}"
        core = f"🏔 硅炁待命 | 专工：{spec_line} | 任务：{task_short}{extra}{lr}"

    if len(core) > _GATE_ANNOUNCEMENT_MAX:
        return core[: _GATE_ANNOUNCEMENT_MAX - 1] + "…"
    return core


def _session_contract_for_gate(session_id: str) -> dict:
    """多窗会话契约：与 governance_policy 对齐，明确无 worktree 时主权靠 DWS_SESSION。"""
    from scripts.agent.agent_router_state import BASE_DIR, SESSION_ENV_VAR

    policy_path = BASE_DIR / "config" / "governance_policy.json"
    ars: dict = {}
    try:
        if policy_path.exists():
            p = json.loads(policy_path.read_text(encoding="utf-8"))
            ars = dict(p.get("agent_router_session") or (p.get("rules") or {}).get("agent_router_session") or {})
    except Exception:
        pass
    env_ok = bool(os.environ.get(SESSION_ENV_VAR))
    block = {
        "multi_window_independent": ars.get("multi_window_independent", True),
        "require_git_worktree": ars.get("require_git_worktree", False),
        "primary_anchor_env": str(ars.get("primary_anchor_env") or "DWS_SESSION"),
        "resolved_session_id": session_id,
        "dws_session_env_set": env_ok,
        "mandatory_next_if_env_missing": str(
            ars.get("mandatory_next_if_env_missing")
            or "执行 gate 返回的 session_init.env_cmd，再在本窗内 route；多窗每窗 env 值必须不同。"
        ),
    }
    if not env_ok:
        block["risk_note"] = (
            "未检测到 DWS_SESSION：本进程可能每次生成随机 session_id，门禁/路由与各窗状态易错位；"
            "多窗口并行时请务必每窗固定独立 DWS_SESSION。"
        )
    block["identity_injection"] = {
        "env": "SIQQIS_HOST_SESSION",
        "required_for_governance": True,
        "source": "hook 首轮提示 / host_session_ledger",
        "fallback": "未注入→legacy bucket + D2b 归属硬校验",
    }
    return block


def _build_session_init_block(
    session_id: str,
    *,
    workspace_bootstrap: dict | None = None,
    workspace_cmd: str | None = None,
) -> dict:
    from scripts.agent.agent_router_state import HOST as _HOST

    # Qoder 使用 bash；Cursor / DSH 使用 PowerShell
    if _HOST == "qoder":
        env_cmd = f'export {SESSION_ENV_VAR}="{session_id}"'
    else:
        env_cmd = f'$env:{SESSION_ENV_VAR} = "{session_id}"'

    block = {
        "required": True,
        "exec_first": True,
        "blocking": True,
        "shell_scope": "current_terminal",
        "env_cmd": env_cmd,
    }
    _wid = os.environ.get("SIQQIS_HOST_SESSION", "").strip()
    if _wid:
        block["identity_env_cmd"] = f"SIQQIS_HOST_SESSION={_wid}"
    if workspace_bootstrap:
        block["workspace_bootstrap"] = workspace_bootstrap
        if workspace_bootstrap.get("worktree_exists"):
            block["workspace_cmd"] = f'Set-Location "{workspace_bootstrap.get("worktree")}"'
    if workspace_cmd:
        block["workspace_cmd"] = workspace_cmd
    return block


def _merge_gate_observability(
    finalized: dict,
    *,
    state: dict,
    session_id: str,
    current_activation_id: str | None,
    my_agent: dict | None,
    active_agent_id: str | None,
    stale_recovered: bool,
    stale_name_preview: list[str] | None,
    governance_required: list[str] | None,
) -> None:
    gate_val = str(finalized.get("gate") or "idle")
    posture = _gate_posture_from_value(gate_val)
    task_digest = _build_gate_task_digest(state)
    task_text = str(task_digest.get("text") or "")
    last_route = _last_route_meta(state)
    preview = list(stale_name_preview or [])[:3]

    specialist = None
    if posture == "agent_active":
        aid = finalized.get("agent") or active_agent_id
        if aid:
            specialist = _build_gate_specialist_record(str(aid), my_agent)
    elif posture in ("workspace_blocked", "lock_blocked") and active_agent_id:
        specialist = _build_gate_specialist_record(active_agent_id, my_agent)

    gov_names = ""
    if governance_required:
        names = [AGENT_REGISTRY.get(a, {}).get("name", a) for a in governance_required]
        gov_names = "、".join(names)

    obs = {
        "control_plane": "siqqis",
        "gate_posture": posture,
        "session_id": session_id,
        "resolved_session_id": session_id,
        "specialist": specialist,
        "task_digest": task_digest,
        "stale_recovered": bool(stale_recovered),
    }
    if preview:
        obs["stale_recovery_preview"] = preview
    if last_route:
        obs["last_route"] = last_route
    finalized["observability_identity"] = obs
    fallback_projection = {}
    try:
        fallback_projection = dict(
            (((state or {}).get("perception") or {}).get("individual_layer_compressed") or {}).get(
                "specialist_projection"
            )
            or {}
        )
    except Exception:
        fallback_projection = {}
    governance_stage = _derive_governance_stage(governance_required, active_agent_id if specialist else None)
    finalized["actor_identity"] = _build_actor_identity(
        posture=posture,
        agent_id=(active_agent_id if specialist else None),
        activation_id=current_activation_id if specialist else None,
        source="router_state",
        fallback_projection=fallback_projection,
    )
    finalized["governance_stage"] = governance_stage
    finalized["execution_guard"] = _build_execution_guard(posture, governance_stage)

    finalized["announcement"] = _build_gate_announcement(
        posture=posture,
        task_text=task_text,
        specialist=specialist,
        governance_names=gov_names,
        stale_recovered=bool(stale_recovered),
        stale_preview=preview,
        last_route=last_route,
    )

    ca = active_agent_id if specialist else None
    finalized["current_agent"] = ca
    if ca:
        reg = AGENT_REGISTRY.get(ca, {})
        finalized["current_agent_name"] = reg.get("name", ca)
        finalized["current_agent_self"] = (reg.get("self") or "").strip()
    else:
        finalized["current_agent_name"] = None
        finalized["current_agent_self"] = None
    if current_activation_id is not None:
        finalized["current_activation_id"] = current_activation_id

    finalized["session_contract"] = _session_contract_for_gate(session_id)


def gate_observability_envelope(
    *,
    state: dict,
    session_id: str,
    gate_posture: str,
    current_activation_id: str | None,
    active_agent_id: str | None,
    my_agent: dict | None = None,
    stale_recovered: bool = False,
    stale_name_preview: list[str] | None = None,
    governance_required: list[str] | None = None,
    exec_packet_summary: dict | None = None,
) -> dict:
    """与默认 gate 同构的可观测字段，供 route/return 等事件注入 stdout JSON。"""
    _bind_commands()
    shell: dict = {"gate": gate_posture}
    if gate_posture == "agent_active" and active_agent_id:
        shell["agent"] = active_agent_id
    _merge_gate_observability(
        shell,
        state=state,
        session_id=session_id,
        current_activation_id=current_activation_id,
        my_agent=my_agent,
        active_agent_id=active_agent_id,
        stale_recovered=stale_recovered,
        stale_name_preview=stale_name_preview,
        governance_required=governance_required,
    )
    out: dict = {}
    for k in (
        "observability_identity",
        "actor_identity",
        "governance_stage",
        "execution_guard",
        "announcement",
        "current_agent",
        "current_agent_name",
        "current_agent_self",
    ):
        if k in shell:
            out[k] = shell[k]
    if "current_activation_id" in shell:
        out["current_activation_id"] = shell["current_activation_id"]
    focus = _resolve_status_execution_focus(
        state=state,
        session_id=session_id,
        current_activation_id=current_activation_id,
        my_agent=my_agent,
        exec_packet_summary=exec_packet_summary,
    )
    if focus:
        out["execution_focus"] = focus
    return out


def _finalize_gate_output(
    output: dict,
    *,
    state: dict,
    session_id: str,
    current_activation_id: str | None,
    other_sessions: list[dict],
    perception: dict | None,
    exec_packet_summary: dict | None,
    verbose: bool,
    my_agent: dict | None = None,
    active_agent_id: str | None = None,
    stale_recovered: bool = False,
    stale_name_preview: list[str] | None = None,
    governance_required: list[str] | None = None,
) -> dict:
    finalized = dict(output)
    try:
        from scripts.agent.agent_router_chain_decisions import match_intent_reflex

        _ir = match_intent_reflex(state.get("task_context"))
        if _ir:
            finalized["intent_reflex"] = _ir
    except Exception:
        pass
    next_action = finalized.get("next_action")
    if isinstance(next_action, dict):
        finalized["routing_authority"] = {
            "owner": "siqqis",
            "specialist_may_only_suggest": True,
            "activation_changes_require_route": True,
        }
        tool = str(next_action.get("tool", "") or "")
        args = dict(next_action.get("args") or {})
        suggested_agent = str(args.get("agent_id", "") or "")
        if tool == "router_route_suggestion":
            finalized["router_suggestion"] = dict(next_action)
            if suggested_agent:
                finalized["suggested_next_agent"] = suggested_agent
                finalized["next_in_chain"] = suggested_agent
                finalized["next_in_chain_advisory_only"] = True
                finalized["chain_info"] = f"门禁建议：请由硅炁 route 到 {suggested_agent}"
    _gate_mainline_packet = _build_gate_mainline_packet(
        state=state,
        current_activation_id=current_activation_id,
        my_agent=my_agent,
        long_chain_state=(
            finalized.get("long_chain_state") if isinstance(finalized.get("long_chain_state"), dict) else None
        ),
    )
    if _gate_mainline_packet:
        finalized["mainline_packet"] = _gate_mainline_packet
    _gate_return_closure = _build_gate_return_closure(
        state=state,
        current_activation_id=current_activation_id,
        my_agent=my_agent,
    )
    if _gate_return_closure:
        finalized["return_closure"] = _gate_return_closure
    finalized["operational_commitments"] = _build_operational_commitments_summary(
        session_id=session_id,
        agent_id=active_agent_id,
    )
    # ── ADR-0232 Wave A2: 漏斗层级自动判定 ──
    try:
        from scripts.agent.agent_router_state import compute_funnel_level
        tc = state.get("task_context") or ""
        if isinstance(tc, dict):
            tc = tc.get("text") or tc.get("summary") or ""
        fl, fr = compute_funnel_level(str(tc), active_agent_id or "")
        finalized["context_funnel"] = {
            "level": fl,
            "level_name": {1: "A全量", 2: "B中等", 3: "C精简"}.get(fl, "未知"),
            "reason": fr,
            "guidance": {
                1: "加载全部 rules + skills",
                2: "加载 alwaysApply + 匹配当前任务的 1 个 skill",
                3: "仅加载 alwaysApply 规则",
            }.get(fl, ""),
        }
        # ── Wave D: 写入 funnel_level.json 供 funnel-enforce-guard.py hook 消费 ──
        try:
            import time as _t
            fl_path = Path("data/session_runtime") / session_id / "funnel_level.json"
            fl_path.parent.mkdir(parents=True, exist_ok=True)
            fl_path.write_text(json.dumps({
                "level": fl,
                "level_name": {1: "A全量", 2: "B中等", 3: "C精简"}.get(fl, "未知"),
                "reason": fr,
                "updated_at": _t.time(),
            }, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    except Exception:
        pass
    high_order_guard = state.get("last_high_order_guard")
    if isinstance(high_order_guard, dict) and high_order_guard:
        finalized["high_order_guard"] = dict(high_order_guard)
    execution_focus = _resolve_status_execution_focus(
        state=state,
        session_id=session_id,
        current_activation_id=current_activation_id,
        my_agent=my_agent,
        exec_packet_summary=exec_packet_summary,
    )
    if execution_focus:
        finalized["execution_focus"] = execution_focus
    if verbose:
        finalized.update(_build_session_observability(state, session_id, current_activation_id=current_activation_id))
        finalized.update(_build_control_plane_snapshot(state, session_id))
        if exec_packet_summary:
            finalized["execution_stability_packet"] = exec_packet_summary
        if other_sessions:
            finalized["other_sessions"] = [
                {
                    "session": a["owner_session"],
                    "agent": a["id"],
                    "activation_id": a.get("activation_id"),
                    "name": AGENT_REGISTRY.get(a["id"], {}).get("name", a["id"]),
                }
                for a in other_sessions
            ]
        if perception:
            finalized["perception"] = perception
        _lc_full = finalized.get("long_chain_state")
        _brief_v = _build_gate_brief(
            perception,
            exec_packet_summary,
            other_sessions_count=len(other_sessions),
            long_chain_state=_lc_full if isinstance(_lc_full, dict) else None,
            mainline_packet=_gate_mainline_packet,
            return_closure=_gate_return_closure,
        )
        if _brief_v:
            finalized["brief"] = _brief_v
        _merge_gate_observability(
            finalized,
            state=state,
            session_id=session_id,
            current_activation_id=current_activation_id,
            my_agent=my_agent,
            active_agent_id=active_agent_id,
            stale_recovered=stale_recovered,
            stale_name_preview=stale_name_preview,
            governance_required=governance_required,
        )
        _persist_session_correlation_snapshot(state, session_id, current_activation_id)
        return _apply_evolution_enrichment(finalized)

    _lcs_for_brief = finalized.get("long_chain_state")
    if not isinstance(_lcs_for_brief, dict):
        _lcs_for_brief = None

    for noisy_key in (
        "long_chain_state",
        "session_views",
        "control_plane",
        "execution_stability_packet",
        "other_sessions",
        "model_health",
        "session_bootstrap",
        "_cache_hint",
        # DS v4 pro 重校准：以下字段为弱模型设计的自然语言引导，推理可覆盖
        "hint",
        "chain_info",
        "context_guidance",
        "recon_evidence",
        "recon_gate",
        "token_guard",
        "cost_hint",
        "workspace_policy",
        "browser_lease",
        "detail_entrypoints",
        "_display",
    ): 
        finalized.pop(noisy_key, None)
    compact_perception = _compact_gate_perception(perception, exec_packet_summary)
    if compact_perception:
        finalized["perception"] = compact_perception
    else:
        finalized.pop("perception", None)
    finalized["brief"] = _build_gate_brief(
        perception,
        exec_packet_summary,
        other_sessions_count=len(other_sessions),
        long_chain_state=_lcs_for_brief,
        mainline_packet=_gate_mainline_packet,
        return_closure=_gate_return_closure,
    )
    _merge_gate_observability(
        finalized,
        state=state,
        session_id=session_id,
        current_activation_id=current_activation_id,
        my_agent=my_agent,
        active_agent_id=active_agent_id,
        stale_recovered=stale_recovered,
        stale_name_preview=stale_name_preview,
        governance_required=governance_required,
    )
    _persist_session_correlation_snapshot(state, session_id, current_activation_id)
    return _apply_evolution_enrichment(finalized)


def cmd_gate(verbose: bool = False, rich_context: bool = True) -> None:
    commands = _bind_commands()
    import time as _gate_time

    # ── 纵深防御：gate 入口清理僵尸 session 潜意识文件 ──
    _subconscious_gate_patrol()

    _env_had_session = bool(os.environ.get(SESSION_ENV_VAR))
    session_id = get_session_id()
    workspace_bootstrap = None
    if not _env_had_session:
        output = {
            "gate": "session_unbound",
            "session_id": session_id,
            "current_activation_id": None,
            "hint": "当前窗口尚未绑定 DWS_SESSION；请先执行 session_init.env_cmd，再登记任务与 route",
            "_display": "🧭 会话未绑定 | 当前窗口必须先绑定 session，再登记任务与 route",
            "task_shape": "",
            "chain_decision": {},
            "specialist_decision": {
                "owner": "",
                "collaborators": [],
                "audit_only": [],
                "recommended_next": "",
                "next_specialist_candidates": [],
                "recommended_chain": "",
                "chain_execution_mode": "",
                "collaboration_actions": [],
                "mode": "await_bind",
                "reason": "session_unbound",
            },
            "collaboration_actions": [],
            "next_action": {
                "tool": "session_init",
                "hint": "先执行 session_init.env_cmd 固定当前窗口会话",
            },
            "gate_context_mode": "rich" if rich_context else "fast",
            "session_init": _build_session_init_block(session_id, workspace_bootstrap=workspace_bootstrap),
            "observability_identity": {
                "control_plane": "siqqis",
                "gate_posture": "session_unbound",
                "session_id": session_id,
                "resolved_session_id": session_id,
                "specialist": None,
                "task_digest": {
                    "source": "empty",
                    "text": "未绑定当前窗口会话；请先执行 session_init.env_cmd，再登记任务摘要",
                    "truncated": False,
                },
                "stale_recovered": False,
            },
            "announcement": "🧭 硅炁待命 | 专工：当前无专工在岗 | 任务：当前窗口尚未绑定会话；请先执行 session_init.env_cmd",
            "current_agent": None,
            "current_agent_name": None,
            "current_agent_self": None,
            "actor_identity": _build_actor_identity(
                posture="session_unbound",
                agent_id=None,
                activation_id=None,
                source="router_state",
            ),
            "governance_stage": "clear",
            "execution_guard": _build_execution_guard("session_unbound", "clear"),
            "session_contract": _session_contract_for_gate(session_id),
        }
        # session_unbound：禁止 read_state()（主权契约）；intent_reflex 需 task_context，绑定后再由后续 gate 路径注入
        output = _apply_evolution_enrichment(output)
        emit_router_stdout("gate", output, verbose=verbose)
        return

    state = read_state()
    pending = state.get("governance_pending")
    pre_my_agent = _get_session_current_entry(state, session_id)
    pre_agent_id = pre_my_agent.get("id") if pre_my_agent else state.get("current_agent")
    workspace_required, workspace_reason = _workspace_requirement_for_session(
        state,
        session_id,
        agent_id=pre_agent_id,
        task_context=state.get("task_context"),
    )
    session_scope, workspace_guard = _ensure_workspace_guard_with_policy(
        session_id,
        auto_bootstrap=_env_had_session,
        require_workspace=workspace_required,
        reason=workspace_reason,
    )
    state["last_gate_session_hint"] = {
        "session_id": session_id,
        "recorded_at": now(),
        "env_missing_at_gate": False,
    }

    stale_recovered = False
    stale_names = []
    surviving_agents = []
    for entry in list(state.get("active_agents", [])):
        hb = entry.get("last_heartbeat") or entry.get("routed_at")
        if not hb:
            surviving_agents.append(entry)
            continue
        try:
            last_dt = datetime.fromisoformat(hb.replace("Z", "+00:00"))
            gap_s = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if gap_s > GATE_HEARTBEAT_TIMEOUT:
                eid = entry["id"]
                stale_names.append(AGENT_REGISTRY.get(eid, {}).get("name", eid))
                append_log(
                    {
                        "event": "force_return",
                        "agent": eid,
                        "activation_id": entry.get("activation_id"),
                        "reason": f"gate心跳超时({int(gap_s)}s, session={entry.get('owner_session','?')})，链路自动回收",
                        "timestamp": now(),
                    }
                )
                if os.environ.get("SIQQIS_GATE_WRITE_STALE_CHAIN_LOG") == "1":
                    _trace_id = entry.get("trace_id") or state.get("trace_id", "unknown")
                    _chain_log_write(
                        trace_id=_trace_id,
                        agent_id=eid,
                        agent_name=AGENT_REGISTRY.get(eid, {}).get("name", eid),
                        status="force_returned",
                        duration_seconds=gap_s,
                        phase="interrupted",
                        session_id=entry.get("owner_session"),
                        activation_id=entry.get("activation_id"),
                        parent_activation_id=entry.get("parent_activation_id"),
                        parent_trace_id=entry.get("parent_trace_id"),
                        git_branch=entry.get("git_branch"),
                        git_worktree_root=entry.get("git_worktree_root"),
                        git_worktree_name=entry.get("git_worktree_name"),
                        extra={"source": "gate_stale_recovery", "cip_lock_policy": "fail_fast"},
                        cip_timeout_s=0.1,
                        cip_retries=1,
                    )
                stale_recovered = True
                continue
        except Exception:
            pass
        surviving_agents.append(entry)
    state["active_agents"] = surviving_agents

    if stale_recovered:
        write_state(state)

    my_agent = _get_session_current_entry(state, session_id)
    if my_agent:
        my_agent["last_heartbeat"] = now()
    state["last_gate_at"] = now()

    cleanup_stale_sessions(force=False)

    agent_id = my_agent["id"] if my_agent else None
    current_activation_id = my_agent.get("activation_id") if my_agent else None
    other_sessions = _get_other_sessions(state, session_id)

    _tc_fp = _task_context_fingerprint(state.get("task_context"))
    cache_key = f"{agent_id}|{current_activation_id}|{bool(pending)}|{session_id}|verbose={int(verbose)}|tc={_tc_fp}"
    if (
        not stale_recovered
        and commands._GATE_DECISION_CACHE
        and commands._GATE_DECISION_CACHE.get("_cache_key") == cache_key
        and _gate_time.time() - commands._GATE_CACHE_TS < commands._GATE_CACHE_TTL
    ):
        commands._GATE_DECISION_CACHE["_cache_hit"] = True
        emit_router_stdout("gate", commands._GATE_DECISION_CACHE, verbose=verbose)
        return

    heavy_gate_context_enabled = rich_context and os.environ.get("SIQQIS_GATE_ENABLE_HEAVY_CONTEXT") == "1"
    perception = _collect_perception() if heavy_gate_context_enabled else _collect_gate_perception_fast()
    if rich_context and not heavy_gate_context_enabled:
        perception["heavy_context_skipped"] = {
            "reason": "rich_context_requires_SIQQIS_GATE_ENABLE_HEAVY_CONTEXT",
            "detail": "Fast gate remains bounded; enable heavy context explicitly for diagnostics.",
        }
    try:
        from scripts.agent.agent_router_perception import build_auto_brief

        perception["auto_brief"] = build_auto_brief(perception)
    except Exception:
        perception["auto_brief"] = ""
    _deferred = read_deferred_results(session_id)
    if _deferred:
        perception["deferred_hooks"] = _deferred
        _gov_res = (_deferred.get("results") or {}).get("governance") or {}
        _gov_required = _gov_res.get("governance_required") or []
        if _gov_required:
            _fresh = read_state()
            _fresh["governance_pending"] = {"required": list(dict.fromkeys(_gov_required))}
            write_state(_fresh)
            pending = _fresh.get("governance_pending")

    confirm_lock = dict(state.get("confirm_lock") or {})
    drift_lock = dict(state.get("drift_lock") or {})
    drift_active, drift_reason = _detect_drift_lock(perception)
    if drift_active:
        drift_lock = {
            "active": True,
            "reason": drift_reason,
            "set_at": now(),
            "source": "gate_perception",
        }
    elif drift_lock.get("active"):
        drift_lock = {
            "active": False,
            "reason": "drift_recovered",
            "set_at": now(),
            "source": "gate_perception",
        }

    state["drift_lock"] = drift_lock
    state["confirm_lock"] = confirm_lock
    write_state(state)

    _gate_exec_packet_summary = {}
    _gate_chain_decision = dict((my_agent or {}).get("chain_decision") or {})
    if heavy_gate_context_enabled:
        if not _gate_chain_decision and (
            agent_id or bool(confirm_lock.get("active")) or bool(drift_lock.get("active"))
        ):
            _gate_chain_decision = dict(state.get("last_chain_decision") or {})
        if not _gate_chain_decision and (
            agent_id or bool(confirm_lock.get("active")) or bool(drift_lock.get("active"))
        ):
            _gate_chain_decision = _infer_task_shape(
                state.get("task_context"),
                agent_id=agent_id,
                confirm_lock=confirm_lock,
                drift_lock=drift_lock,
            )
    _gate_specialist_decision = dict((my_agent or {}).get("specialist_decision") or {})
    if heavy_gate_context_enabled and not _gate_specialist_decision and (agent_id or _gate_chain_decision):
        _gate_specialist_decision = dict(state.get("last_specialist_decision") or {})
    if not _gate_specialist_decision:
        _gate_specialist_decision = _infer_specialist_decision(agent_id, _gate_chain_decision)
    _gate_collab_next_action = _pick_next_action_from_collaboration(
        _gate_specialist_decision.get("collaboration_actions", []),
        fallback=(
            {"tool": "continue_or_return", "agent_id": agent_id} if agent_id else {"tool": "router_route_suggestion"}
        ),
    )
    _gate_long_chain_state = {}
    _gate_next_action = _gate_collab_next_action
    if heavy_gate_context_enabled:
        _gate_long_chain_state = _build_long_chain_state(
            state=state,
            session_id=session_id,
            phase="gate",
            trace_id=str(state.get("trace_id", "") or ""),
            activation_id=current_activation_id or "",
            task_context=state.get("task_context"),
            chain_decision=_gate_chain_decision,
            specialist_decision=_gate_specialist_decision,
            next_action=_gate_collab_next_action,
        )
        _gate_next_action = _pick_next_action_from_long_chain(
            _gate_long_chain_state,
            fallback=_gate_collab_next_action,
        )
        state["long_chain_state"] = dict(_gate_long_chain_state)
        write_state(state)
    try:
        from scripts.agent.governance_packet import build_execution_stability_packet

        _gate_exec_packet = build_execution_stability_packet(
            trace_id=str(state.get("trace_id", "") or ""),
            session_id=session_id,
            activation_id=current_activation_id or "",
            phase="gate",
            state_snapshot=state,
            perception=perception,
            model_gate=dict((my_agent or {}).get("model_gate") or {}),
            selected_mirror=str((my_agent or {}).get("selected_mirror", "") or ""),
            selected_mirror_source=str((my_agent or {}).get("selected_mirror_source", "gate") or "gate"),
            fallback_reason=str((my_agent or {}).get("stability_fallback_reason", "") or ""),
            has_return_hooks=False,
            chain_decision=_gate_chain_decision,
            specialist_decision=_gate_specialist_decision,
        )
        _gate_exec_packet_summary = _gate_exec_packet.to_summary_dict()
        perception.setdefault("execution_stability", {})["latest"] = dict(_gate_exec_packet_summary)
        try:
            from scripts.agent.agent_router_perception import build_auto_brief

            perception["auto_brief"] = build_auto_brief(perception)
        except Exception:
            pass
    except Exception as _gate_exec_err:
        logger.debug("execution_stability_packet(gate) 构建失败: %s", _gate_exec_err)
    _gate_high_order_guard = build_high_order_guard(
        state.get("task_context"),
        history=state.get("history"),
        perception=perception,
        long_chain_state=_gate_long_chain_state if isinstance(_gate_long_chain_state, dict) else None,
    )
    state["last_high_order_guard"] = dict(_gate_high_order_guard)
    state["last_high_order_guard_at"] = now()
    if my_agent:
        my_agent["high_order_guard"] = dict(_gate_high_order_guard)
    if current_activation_id:
        packets = state.setdefault("activation_packets", {})
        gate_packet = dict(packets.get(current_activation_id) or {})
        gate_packet["high_order_guard"] = dict(_gate_high_order_guard)
        packets[current_activation_id] = {key: value for key, value in gate_packet.items() if value not in ("", [], {})}
    write_state(state)

    if pending and pending.get("required"):
        _gate_exec_packet_summary = _enforce_exec_permission_for_gate(
            _gate_exec_packet_summary,
            "governance_blocked",
        )
        result = "governance_blocked"
        required = pending["required"]
        _req_names = [AGENT_REGISTRY.get(a, {}).get("name", a) for a in required]
        output = {
            "gate": result,
            "must_route_to": required,
            "session_id": session_id,
            "hint": f"治理未完成，只能路由到: {','.join(required)}",
            "_display": f"⛔ 治理门禁 | 必须先完成治理 → {', '.join(_req_names)}",
            "next_action": {
                "tool": "router_route_suggestion",
                "args": {"agent_id": required[0]},
                "hint": f"治理未完成，建议由硅炁 route 到 {_req_names[0]}",
                "advisory_only": True,
                "requires_explicit_route": True,
            },
            "task_shape": _gate_chain_decision.get("task_shape", ""),
            "chain_decision": _gate_chain_decision,
            "specialist_decision": _gate_specialist_decision,
            "collaboration_actions": _gate_specialist_decision.get("collaboration_actions", []),
            "long_chain_state": _gate_long_chain_state,
            "gate_context_mode": "rich" if rich_context else "fast",
        }
        if not _env_had_session:
            output["session_init"] = _build_session_init_block(
                session_id,
                workspace_bootstrap=workspace_bootstrap,
            )
        output = _finalize_gate_output(
            output,
            state=state,
            session_id=session_id,
            current_activation_id=current_activation_id,
            other_sessions=other_sessions,
            perception=perception,
            exec_packet_summary=_gate_exec_packet_summary,
            verbose=verbose,
            my_agent=my_agent,
            active_agent_id=agent_id,
            stale_recovered=False,
            stale_name_preview=None,
            governance_required=list(required),
        )
        output["_cache_key"] = cache_key
        commands._GATE_DECISION_CACHE = output
        commands._GATE_CACHE_TS = _gate_time.time()
        emit_router_stdout("gate", output, verbose=verbose)
        _append_gate_audit(result, agent_id, pending, state)
        sys.exit(1)
    elif not workspace_guard["ok"]:
        _gate_exec_packet_summary = _enforce_exec_permission_for_gate(
            _gate_exec_packet_summary,
            "workspace_blocked",
        )
        output = {
            "gate": "workspace_blocked",
            "session_id": session_id,
            "current_activation_id": current_activation_id,
            "hint": "当前窗口未进入独立 worktree，必须先完成工作区自愈",
            "_display": "🧱 工作区门禁 | 当前窗口仍在共享主仓，禁止继续执行",
            "next_action": {"tool": "workspace_recover", "args": workspace_guard.get("recovery", {})},
            "workspace_guard": workspace_guard,
            "task_shape": _gate_chain_decision.get("task_shape", ""),
            "chain_decision": _gate_chain_decision,
            "specialist_decision": _gate_specialist_decision,
            "collaboration_actions": _gate_specialist_decision.get("collaboration_actions", []),
            "long_chain_state": _gate_long_chain_state,
            "gate_context_mode": "rich" if rich_context else "fast",
        }
        output["session_init"] = _build_session_init_block(
            session_id,
            workspace_bootstrap=workspace_bootstrap,
            workspace_cmd=workspace_guard.get("recovery", {}).get("workspace_cmd"),
        )
        output = _finalize_gate_output(
            output,
            state=state,
            session_id=session_id,
            current_activation_id=current_activation_id,
            other_sessions=other_sessions,
            perception=perception,
            exec_packet_summary=_gate_exec_packet_summary,
            verbose=verbose,
            my_agent=my_agent,
            active_agent_id=agent_id,
            stale_recovered=False,
            stale_name_preview=None,
            governance_required=None,
        )
        output["_cache_key"] = cache_key
        commands._GATE_DECISION_CACHE = output
        commands._GATE_CACHE_TS = _gate_time.time()
        emit_router_stdout("gate", output, verbose=verbose)
        _append_gate_audit("workspace_blocked", agent_id, pending, state)
        sys.exit(1)
    elif bool(confirm_lock.get("active")) or bool(drift_lock.get("active")):
        _gate_exec_packet_summary = _enforce_exec_permission_for_gate(
            _gate_exec_packet_summary,
            "lock_blocked",
        )
        lock_reasons = []
        if confirm_lock.get("active"):
            lock_reasons.append(f"confirm:{confirm_lock.get('reason', 'analysis_only')}")
        if drift_lock.get("active"):
            lock_reasons.append(f"drift:{drift_lock.get('reason', 'risk_detected')}")
        output = {
            "gate": "lock_blocked",
            "session_id": session_id,
            "current_activation_id": current_activation_id,
            "hint": "硬锁生效：当前仅允许侦查/分析，不允许副作用执行",
            "_display": f"🔒 执行硬锁 | {'; '.join(lock_reasons)} | 如需执行请显式确认并先解除风险",
            "next_action": {
                "tool": "router_route_suggestion",
                "args": {"agent_id": "gui-zhe"},
                "hint": "先做侦查/治理再执行，建议由硅炁 route 到 gui-zhe",
                "advisory_only": True,
                "requires_explicit_route": True,
            },
            "confirm_lock": confirm_lock,
            "drift_lock": drift_lock,
            "task_shape": _gate_chain_decision.get("task_shape", ""),
            "chain_decision": _gate_chain_decision,
            "specialist_decision": _gate_specialist_decision,
            "collaboration_actions": _gate_specialist_decision.get("collaboration_actions", []),
            "long_chain_state": _gate_long_chain_state,
            "gate_context_mode": "rich" if rich_context else "fast",
        }
        if not _env_had_session:
            output["session_init"] = _build_session_init_block(
                session_id,
                workspace_bootstrap=workspace_bootstrap,
            )
        output = _finalize_gate_output(
            output,
            state=state,
            session_id=session_id,
            current_activation_id=current_activation_id,
            other_sessions=other_sessions,
            perception=perception,
            exec_packet_summary=_gate_exec_packet_summary,
            verbose=verbose,
            my_agent=my_agent,
            active_agent_id=agent_id,
            stale_recovered=False,
            stale_name_preview=None,
            governance_required=None,
        )
        output["_cache_key"] = cache_key
        commands._GATE_DECISION_CACHE = output
        commands._GATE_CACHE_TS = _gate_time.time()
        emit_router_stdout("gate", output, verbose=verbose)
        _append_gate_audit("lock_blocked", agent_id, pending, state)
        sys.exit(1)
    elif agent_id:
        _gate_exec_packet_summary = _enforce_exec_permission_for_gate(
            _gate_exec_packet_summary,
            "agent_active",
        )
        result = "agent_active"
        agent = AGENT_REGISTRY.get(agent_id, {})
        from scripts.agent.agent_router_state import _DATA_ROOT as _DR

        checkpoint_file = _DR / "checkpoints" / f"{state.get('trace_id', '')}.diff"
        gate_output = {
            "gate": result,
            "agent": agent_id,
            "name": agent.get("name", agent_id),
            "agent_self": agent.get("self", ""),
            "session_id": session_id,
            "current_activation_id": current_activation_id,
            "current_phase": my_agent.get("phase", "executing") if my_agent else "executing",
            "hint": "已有专工在岗，继续执行或先return",
            "_display": (
                f"{agent.get('emoji', '🎭')} {agent.get('name', agent_id)}（{agent.get('self', '')}）在岗 | 继续执行或先return"
                if agent.get("self")
                else f"{agent.get('emoji', '🎭')} {agent.get('name', agent_id)}在岗 | 继续执行或先return"
            ),
            "task_shape": _gate_chain_decision.get("task_shape", ""),
            "chain_decision": _gate_chain_decision,
            "specialist_decision": _gate_specialist_decision,
            "collaboration_actions": _gate_specialist_decision.get("collaboration_actions", []),
            "long_chain_state": _gate_long_chain_state,
            "next_action": _gate_next_action,
            "gate_context_mode": "rich" if rich_context else "fast",
        }
        my_agents = [a for a in _get_active_agents(state) if a.get("owner_session") == session_id]
        if len(my_agents) > 1:
            gate_output["parallel_active"] = [a["id"] for a in my_agents]
            gate_output["parallel_slots"] = f"{len(my_agents)}/{MAX_PARALLEL_AGENTS}"
            gate_output["hint"] = f"并行模式：{len(my_agents)}个专工在岗"
        try:
            _cp_exists = checkpoint_file.exists()
        except OSError:
            _cp_exists = False
        if _cp_exists:
            gate_output["resume_hint"] = {
                "has_checkpoint": True,
                "trace_id": state.get("trace_id", ""),
                "command": f"python scripts/agent/agent_router.py rollback --trace {state.get('trace_id', '')}",
            }
        if not _env_had_session:
            gate_output["session_init"] = _build_session_init_block(
                session_id,
                workspace_bootstrap=workspace_bootstrap,
            )
        gate_output = _finalize_gate_output(
            gate_output,
            state=state,
            session_id=session_id,
            current_activation_id=current_activation_id,
            other_sessions=other_sessions,
            perception=perception,
            exec_packet_summary=_gate_exec_packet_summary,
            verbose=verbose,
            my_agent=my_agent,
            active_agent_id=agent_id,
            stale_recovered=False,
            stale_name_preview=None,
            governance_required=None,
        )
        gate_output["_cache_key"] = cache_key
        commands._GATE_DECISION_CACHE = gate_output
        commands._GATE_CACHE_TS = _gate_time.time()
        emit_router_stdout("gate", gate_output, verbose=verbose)
        _append_gate_audit(result, agent_id, pending, state)
    else:
        _gate_exec_packet_summary = _enforce_exec_permission_for_gate(
            _gate_exec_packet_summary,
            "idle",
        )
        result = "idle"
        output = {
            "gate": result,
            "session_id": session_id,
            "current_activation_id": None,
            "hint": "无专工在岗→必须先route再工作",
            "_display": "🏔 硅炁待命 | 当前无专工在岗 | 请 route 指定任务",
            "task_shape": _gate_chain_decision.get("task_shape", ""),
            "chain_decision": _gate_chain_decision,
            "specialist_decision": _gate_specialist_decision,
            "collaboration_actions": _gate_specialist_decision.get("collaboration_actions", []),
            "long_chain_state": _gate_long_chain_state,
            "next_action": _pick_next_action_from_long_chain(
                _gate_long_chain_state,
                fallback=_gate_collab_next_action
                or {
                    "tool": "router_route_suggestion",
                    "hint": "根据大王指令选择最佳专工",
                    "advisory_only": True,
                    "requires_explicit_route": True,
                },
            ),
            "gate_context_mode": "rich" if rich_context else "fast",
        }
        if stale_recovered:
            stale_count = len(stale_names)
            output["stale_recovered"] = True
            output["stale_recovery_preview"] = stale_names[:3]
            if stale_count > STALE_THRESHOLD:
                output["hint"] = (
                    f"回收了{stale_count}个stale专工(超阈值{STALE_THRESHOLD})→请先执行 session_closure，再 route"
                )
            else:
                output["hint"] = f"旧会话断裂，已回收 {stale_count} 个专工实例→现在 idle，请 route 新专工"
        gov_score = perception.get("governance_score")
        if gov_score is not None and gov_score < 60:
            output["risk_alert"] = f"⛔ 治理分数极低({gov_score}/100)，建议先路由治理智能体修复"
        try:
            from scripts.session.session_manager import SessionManager

            sm = SessionManager()
            bootstrap = sm.bootstrap()
            if bootstrap.get("ok"):
                output["session_bootstrap"] = _truncate_to_budget(
                    {
                        "last_handoff": bootstrap.get("last_handoff_summary"),
                        "pending_count": len(bootstrap.get("pending_tasks", [])),
                        "budget": bootstrap.get("budget_estimate", {}),
                    },
                    80,
                )
        except Exception:
            pass
        if heavy_gate_context_enabled:
            output["model_health"] = _check_model_connectivity(timeout=3)
        else:
            output["model_health"] = {
                "skipped": True,
                "reason": "fast_gate_skips_model_connectivity",
                "detail": "Use gate --rich-context or dedicated diagnostics for provider health.",
            }
        if not _env_had_session:
            output["session_init"] = _build_session_init_block(
                session_id,
                workspace_bootstrap=workspace_bootstrap,
            )
        output = _finalize_gate_output(
            output,
            state=state,
            session_id=session_id,
            current_activation_id=None,
            other_sessions=other_sessions,
            perception=perception,
            exec_packet_summary=_gate_exec_packet_summary,
            verbose=verbose,
            my_agent=None,
            active_agent_id=None,
            stale_recovered=stale_recovered,
            stale_name_preview=(stale_names[:3] if stale_recovered else None),
            governance_required=None,
        )
        output["_cache_key"] = cache_key
        stale_count = len(stale_names)
        if stale_count > STALE_THRESHOLD:
            output["execution_guard"] = {
                "allow_execute": False,
                "allow_route": True,
                "required_posture": "agent_active",
                "reason": f"stale_threshold_exceeded: {stale_count} agents recovered",
                "governance_stage": "clear",
                "recommended_action": "session_closure",
            }
            output["session_closure_required"] = True
        commands._GATE_DECISION_CACHE = output
        commands._GATE_CACHE_TS = _gate_time.time()
        emit_router_stdout("gate", output, verbose=verbose)
        _append_gate_audit(result, agent_id, pending, state)


def _apply_compact_status_stdout(result: dict, *, verbose: bool) -> None:
    if verbose:
        return
    result.pop("available_agents", None)
    result["agent_catalog_count"] = len(AGENT_REGISTRY)
    result["agent_list_hint"] = "python scripts/agent/agent_router.py list"
    hist = result.pop("recent_history", None) or []
    result["recent_history_count"] = len(hist)
    if hist:
        last = hist[-1]
        if isinstance(last, dict):
            result["last_route_agent"] = last.get("agent") or last.get("agent_id")
            result["last_route_at"] = last.get("timestamp") or last.get("routed_at")
    sv = result.get("session_views")
    if isinstance(sv, dict):
        others = sv.get("other_sessions")
        if isinstance(others, list) and others:
            result["other_sessions_count"] = len(others)
        cur = sv.get("current_session")
        if cur is not None:
            result["session_views"] = {"current_session": cur}
    cp = result.get("control_plane")
    if isinstance(cp, dict) and "recent_transitions" in cp:
        rt = cp.get("recent_transitions") or []
        if len(rt) > 1:
            cp2 = dict(cp)
            cp2["recent_transitions"] = rt[-1:]
            cp2["recent_transitions_note"] = "默认仅保留末条；完整请用 status --verbose"
            result["control_plane"] = cp2
    result["detail_entrypoints"] = {
        "verbose_status": "python scripts/agent/agent_router.py status --verbose",
        "agent_list": "python scripts/agent/agent_router.py list",
    }


def cmd_status(verbose: bool = False) -> None:
    _bind_commands()
    state = read_state()
    session_id = get_session_id()
    session_view = (state.get("session_views") or {}).get(session_id, {})
    current_activation_id = session_view.get("current_activation_id")
    active_session_entries = session_view.get("active_agents", [])
    current_entry = _get_session_current_entry(state, session_id)
    agent_id = current_entry.get("id") if current_entry else state.get("current_agent")
    active = _get_active_agents(state)
    history = state.get("history", [])

    if len(active_session_entries) > 1:
        names = [
            f"{AGENT_REGISTRY.get(a['agent_id'], {}).get('name', a['agent_id'])}({a['activation_id']})"
            for a in active_session_entries
        ]
        status_str = f"并行模式：{', '.join(names)}"
    elif agent_id:
        agent = AGENT_REGISTRY.get(agent_id, {})
        status_str = f"当前在 {agent.get('name', agent_id)}（{agent_id}）执行中"
    else:
        status_str = "硅炁（空闲，等待路由）"

    from scripts.agent.agent_router_state import _DATA_ROOT as _DR

    checkpoint_file = _DR / "checkpoints" / f"{state.get('trace_id', '')}.diff"
    result = {
        "ok": True,
        "status": status_str,
        "session_id": session_id,
        "current_agent": agent_id,
        "current_agent_name": AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id) if agent_id else None,
        "current_agent_self": AGENT_REGISTRY.get(agent_id, {}).get("self", "") if agent_id else None,
        "current_activation_id": current_activation_id,
        "current_phase": current_entry.get("phase", "executing") if current_entry else None,
        "routed_at": current_entry.get("routed_at") if current_entry else state.get("routed_at"),
        "active_agents": [a["id"] for a in active],
        "active_activation_ids": [a.get("activation_id") for a in active],
        "parallel_slots": f"{len(active_session_entries)}/{MAX_PARALLEL_AGENTS}",
        "session_parallel_slots": f"{len(active_session_entries)}/{MAX_PARALLEL_AGENTS}",
        "recent_history": history[-5:] if history else [],
        "total_routes": len(history),
        "available_agents": {
            k: {"name": v["name"], "description": v["description"]} for k, v in AGENT_REGISTRY.items()
        },
    }
    result.update(_build_control_plane_snapshot(state, session_id))
    try:
        _cp_exists = checkpoint_file.exists()
    except OSError:
        _cp_exists = False
    if _cp_exists:
        result["resume_hint"] = {
            "has_checkpoint": True,
            "trace_id": state.get("trace_id", ""),
            "command": f"python scripts/agent/agent_router.py rollback --trace {state.get('trace_id', '')}",
        }
    result.update(_build_session_observability(state, session_id, current_activation_id=current_activation_id))
    result["operational_commitments"] = _build_operational_commitments_summary(
        session_id=session_id,
        agent_id=agent_id,
    )
    pending = state.get("governance_pending")
    if pending:
        result["governance_pending"] = pending
        result["governance_gate"] = f"⛔ 治理门禁激活：需先路由 {', '.join(pending.get('required', []))}"
    gate_posture = (
        "governance_blocked" if pending and pending.get("required") else ("agent_active" if agent_id else "idle")
    )
    result["gate"] = gate_posture
    result.update(
        gate_observability_envelope(
            state=state,
            session_id=session_id,
            gate_posture=gate_posture,
            current_activation_id=current_activation_id,
            active_agent_id=agent_id,
            my_agent=current_entry,
            governance_required=(list(pending.get("required", [])) if pending and pending.get("required") else None),
        )
    )
    current_name = str(result.get("current_agent_name") or "").strip()
    current_self = str(result.get("current_agent_self") or "").strip()
    if current_name:
        result["_display"] = (
            f"📍 当前状态 | 专工: {current_name}（{current_self}）"
            if current_self
            else f"📍 当前状态 | 专工: {current_name}"
        )
    else:
        result["_display"] = "📍 当前状态 | 硅炁待命"
    _apply_compact_status_stdout(result, verbose=verbose)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
