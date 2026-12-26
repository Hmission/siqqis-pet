"""Route command support module extracted from agent_router_commands."""

from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from scripts.agent.agent_router_route_result_support import finalize_route_result as _finalize_route_result
from scripts.agent.agent_router_command_helpers import (
    normalize_handoff_min_pack_bridge_fields,
    normalize_progress_card_bridge_fields,
)

_ROUTE_CONTEXT_POLICY_CACHE = {"mtime": None, "data": None}


def _bind_commands():
    from scripts.agent import agent_router_commands as commands

    names = [
        "AGENT_REGISTRY",
        "BASE_DIR",
        "MAX_PARALLEL_AGENTS",
        "SkillPathInputBad",
        "_add_active_agent",
        "_build_control_plane_snapshot",
        "_build_long_chain_state",
        "_build_node_context",
        "_build_session_observability",
        "_chain_log_write",
        "_collect_perception",
        "_compress_governance_6d",
        "_ensure_workspace_guard_with_policy",
        "_extract_cognitive_packet",
        "_get_active_agents",
        "_get_session_current_entry",
        "_guess_module_from_id",
        "_infer_specialist_decision",
        "_infer_task_shape",
        "_is_analysis_only_intent",
        "_is_confirm_release_intent",
        "_is_write_execution_intent",
        "_normalize_host_id",
        "_packet_allows_route_injection",
        "_pick_next_action_from_collaboration",
        "_pick_next_action_from_long_chain",
        "_record_host_transition",
        "_remove_active_agent_by_activation",
        "_resolve_repo_root",
        "_resolve_skill_file",
        "_scan_manifest_dangers",
        "_select_route_cognitive_packet",
        "_truncate_to_budget",
        "_workspace_requirement_for_session",
        "check_context_health",
        "compress_session_memory",
        "append_log",
        "assess_risk",
        "generate_governance_hints",
        "get_git_head",
        "get_session_detail_path",
        "get_session_id",
        "get_session_scope",
        "graph_impact_scan",
        "graph_preflight",
        "logger",
        "now",
        "read_state",
        "scan_changed_files",
        "write_state",
    ]
    g = globals()
    for name in names:
        g[name] = getattr(commands, name)
    return commands


def _load_route_context_policy() -> dict:
    try:
        policy_path = BASE_DIR / "config" / "governance_policy.json"
        mtime = policy_path.stat().st_mtime
    except OSError:
        return {}
    if _ROUTE_CONTEXT_POLICY_CACHE["mtime"] == mtime and isinstance(_ROUTE_CONTEXT_POLICY_CACHE["data"], dict):
        return dict(_ROUTE_CONTEXT_POLICY_CACHE["data"])
    try:
        payload = json.loads(policy_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    section = payload.get("route_context_enforcement") or {}
    section = dict(section) if isinstance(section, dict) else {}
    _ROUTE_CONTEXT_POLICY_CACHE["mtime"] = mtime
    _ROUTE_CONTEXT_POLICY_CACHE["data"] = dict(section)
    return section


def _resolve_governance_pending(state: dict, session_id: str | None = None) -> dict | None:
    pending = state.get("governance_pending")
    if pending and isinstance(pending.get("required"), list) and pending["required"]:
        return pending
    try:
        from scripts.agent.agent_router_hooks import read_deferred_results

        deferred = read_deferred_results(session_id)
        governance = ((deferred or {}).get("results") or {}).get("governance") or {}
        required = governance.get("governance_required") or []
        if required:
            pending = {"required": list(dict.fromkeys(required))}
            state["governance_pending"] = pending
            return pending
    except Exception:
        pass
    return pending


def _validate_route_context(
    *,
    supplied_context: str | None,
    inherited_context: str | None,
    agent_id: str,
    source: str,
) -> dict:
    from scripts.agent.continuity_contract import build_task_context_contract

    supplied = str(supplied_context or "").strip()
    inherited = str(inherited_context or "").strip()
    effective = supplied or inherited
    policy = _load_route_context_policy()
    context_required = bool(policy.get("require_context_for_execution_route", True))
    enforcement_mode = str(policy.get("mode") or "warn").strip().lower()
    allow_inherited = bool(policy.get("allow_inherited_task_context", True))
    analysis_exempt = bool(policy.get("analysis_only_exempt", True))
    analysis_only = _is_analysis_only_intent(effective)
    write_intent = _is_write_execution_intent(effective, agent_id)
    inherited_ok = bool(inherited) and allow_inherited
    missing_required = (
        context_required
        and source != "governance"
        and write_intent
        and not supplied
        and not inherited_ok
        and not (analysis_exempt and analysis_only)
    )
    task_contract = build_task_context_contract(effective)
    return {
        "supplied": supplied,
        "inherited": inherited,
        "effective": effective,
        "analysis_only": analysis_only,
        "write_intent": write_intent,
        "missing_required": missing_required,
        "task_contract": task_contract,
        "mode": enforcement_mode,
    }


def _read_progress_card(progress_pointer: str) -> dict:
    pointer = str(progress_pointer or "").strip()
    if not pointer:
        return {}
    try:
        path = (BASE_DIR / pointer.replace("\\", "/")).resolve()
        if not path.exists():
            return {}
        if BASE_DIR.resolve() not in path.parents and path != BASE_DIR.resolve():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    raw_payload = payload if isinstance(payload, dict) else {}
    normalized = normalize_progress_card_bridge_fields(raw_payload)
    if normalized != raw_payload:
        try:
            path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return normalized


def _select_recent_bridge_context(state: dict, session_id: str) -> dict:
    packets = state.get("activation_packets") or {}
    if not isinstance(packets, dict):
        return {}
    candidates = []
    for packet in packets.values():
        if not isinstance(packet, dict):
            continue
        if str(packet.get("session_id") or "") != session_id:
            continue
        handoff_min_pack = packet.get("handoff_min_pack")
        progress_pointer = packet.get("progress_pointer")
        if not isinstance(handoff_min_pack, dict) and not isinstance(progress_pointer, str):
            continue
        candidates.append(packet)
    if not candidates:
        return {}

    def _sort_key(packet: dict) -> tuple[str, str]:
        return (
            str(packet.get("returned_at") or packet.get("routed_at") or ""),
            str(packet.get("trace_id") or ""),
        )

    rich_candidates = [
        packet
        for packet in candidates
        if isinstance(packet.get("progress_pointer"), str) and str(packet.get("progress_pointer") or "").strip()
    ]
    latest = sorted(rich_candidates or candidates, key=_sort_key)[-1]
    handoff_min_pack = latest.get("handoff_min_pack")
    raw_handoff_min_pack = handoff_min_pack if isinstance(handoff_min_pack, dict) else {}
    handoff_min_pack = normalize_handoff_min_pack_bridge_fields(raw_handoff_min_pack)
    if handoff_min_pack != raw_handoff_min_pack:
        if handoff_min_pack:
            latest["handoff_min_pack"] = handoff_min_pack
        else:
            latest.pop("handoff_min_pack", None)
        try:
            write_state(state)
        except Exception:
            pass
    progress_pointer = str(handoff_min_pack.get("progress_pointer") or latest.get("progress_pointer") or "").strip()
    progress_card = _read_progress_card(progress_pointer) if progress_pointer else {}
    bridge_context = {}
    if handoff_min_pack:
        bridge_context["handoff_min_pack"] = handoff_min_pack
    if progress_pointer:
        bridge_context["progress_pointer"] = progress_pointer
    if progress_card:
        bridge_context["progress_card"] = {
            key: progress_card.get(key)
            for key in (
                "_type",
                "goal",
                "done",
                "risks",
                "next_recommendation",
                "next_specialist_hint",
                "next_specialist_source",
                "verify_targets",
                "phase",
                "trace_id",
                "updated_at",
                "source_ref",
            )
            if progress_card.get(key) not in ("", [], {}, None)
        }
    return bridge_context


def _build_bridge_task_hint(bridge_context: dict) -> str:
    if not isinstance(bridge_context, dict) or not bridge_context:
        return ""
    lines: list[str] = []
    progress_card = bridge_context.get("progress_card")
    if isinstance(progress_card, dict):
        goal = progress_card.get("goal")
        if isinstance(goal, str) and goal:
            lines.append(f"goal={goal}")
        next_recommendation = progress_card.get("next_recommendation")
        if isinstance(next_recommendation, str) and next_recommendation:
            lines.append(f"next={next_recommendation}")
        next_specialist_hint = progress_card.get("next_specialist_hint")
        if isinstance(next_specialist_hint, str) and next_specialist_hint:
            lines.append(f"next_specialist={next_specialist_hint}")
        risks = progress_card.get("risks")
        if isinstance(risks, list) and risks:
            lines.append(f"risks={'; '.join(str(item) for item in risks[:2])}")
        verify_targets = progress_card.get("verify_targets")
        if isinstance(verify_targets, list) and verify_targets:
            lines.append(f"verify={'; '.join(str(item) for item in verify_targets[:2])}")
    handoff_min_pack = bridge_context.get("handoff_min_pack")
    if isinstance(handoff_min_pack, dict):
        next_hint = handoff_min_pack.get("next_hint")
        if isinstance(next_hint, str) and next_hint:
            lines.append(f"handoff_next={next_hint}")
        return_signal_summary = handoff_min_pack.get("return_signal_summary")
        if isinstance(return_signal_summary, str) and return_signal_summary:
            lines.append(f"handoff_signal={return_signal_summary}")
        handoff_reason = handoff_min_pack.get("handoff_reason")
        if isinstance(handoff_reason, str) and handoff_reason:
            lines.append(f"handoff_reason={handoff_reason}")
        next_specialist_hint = handoff_min_pack.get("next_specialist_hint")
        if isinstance(next_specialist_hint, str) and next_specialist_hint:
            lines.append(f"handoff_to={next_specialist_hint}")
        open_questions = handoff_min_pack.get("open_questions")
        if isinstance(open_questions, list) and open_questions:
            lines.append(f"open={'; '.join(str(item) for item in open_questions[:2])}")
    return " | ".join(lines[:4])


_EPEV_ROUTE_CONTEXT_HINT = "docs/platform/SIQQIS_TASK_ENTRY_EPEV_AND_SUCCESS_CRITERIA.md §二"


def _route_context_missing_success_criteria(
    effective: str,
    *,
    write_intent: bool,
    analysis_only: bool,
) -> bool:
    """CCA-3 加深：有任务上下文但缺少可验收语义时仅 warn，不阻断。"""
    if not write_intent or analysis_only:
        return False
    raw = (effective or "").strip()
    if not raw:
        return False
    lower = raw.lower()
    if "success_criteria" in lower or "success criteria" in lower:
        return False
    if "怎样算成功" in raw:
        return False
    return True


def _maybe_warn_missing_success_criteria(
    effective: str,
    *,
    write_intent: bool,
    analysis_only: bool,
) -> None:
    if not sys.stderr.isatty():
        return
    if not _route_context_missing_success_criteria(effective, write_intent=write_intent, analysis_only=analysis_only):
        return
    print(
        "[agent_router] route 提示: 已提供上下文，但未检测到 success_criteria / 怎样算成功；"
        f"建议补可量化验收（{_EPEV_ROUTE_CONTEXT_HINT}）",
        file=sys.stderr,
    )


def _maybe_warn_weak_route_context(context: str | None, state: dict) -> None:
    """CCA-3：未带验收语义时 stderr 软提示，不阻断 route（TTY 下避免污染管道）。"""
    if not sys.stderr.isatty():
        return
    supplied = (context if context is not None else "").strip()
    inherited = (state.get("task_context") or "").strip()
    if supplied or inherited:
        return
    print(
        "[agent_router] route 提示: 未提供 --context 且无已继承 task_context；"
        "建议补 goal / success_criteria / evidence / non_goals / risk（"
        f"{_EPEV_ROUTE_CONTEXT_HINT}）",
        file=sys.stderr,
    )


def _resolve_session_for_route(state: dict) -> tuple[str, dict]:
    """Route 只认当前终端显式绑定的 DWS_SESSION。"""
    env_session = str(os.environ.get("DWS_SESSION") or "").strip()
    if env_session:
        return env_session, {"source": "env", "corrected": False}
    result = {
        "ok": False,
        "error": "⛔ 会话主权缺失：未检测到 DWS_SESSION，禁止 route",
        "hint": "请先执行 gate，并运行 session_init.env_cmd 后再 route",
        "next_action": {
            "tool": "gate",
            "command": "python scripts/agent/agent_router.py gate",
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    sys.exit(1)


def _reset_session_task_runtime(state: dict, session_id: str) -> None:
    """Task switch 时清理当前 session 的旧任务运行态，避免 gate 继续播报旧长链。"""
    for key in (
        "long_chain_state",
        "last_chain_decision",
        "last_specialist_decision",
        "chain_remaining",
        "prior_trace_id",
        "last_high_order_guard",
        "last_high_order_guard_at",
    ):
        state.pop(key, None)
    packets = state.get("activation_packets")
    if isinstance(packets, dict):
        active_session_activation_ids = {
            str(entry.get("activation_id") or "").strip()
            for entry in (state.get("active_agents") or [])
            if str(entry.get("owner_session") or "").strip() == session_id
            and str(entry.get("activation_id") or "").strip()
        }
        state["activation_packets"] = {
            activation_id: packet
            for activation_id, packet in packets.items()
            if activation_id in active_session_activation_ids
            or str((packet or {}).get("session_id") or "").strip() != session_id
        }


def _auto_claim_paths_for_route(
    agent_id: str,
    session_id: str,
    activation_id: str | None,
    explicit_paths: list[str] | None,
    task_label: str,
    ttl_seconds: int = 7200,
) -> dict:
    """v0.9.1 · SOP SYSTEM_SELF_HEAL §K.8 补救:

    route 成功后自动往 agent_owner_registry claim 路径 · 让 §K git commit mutex
    生效 · 防 worker 抢占。

    paths 选择顺序:
      1. explicit_paths (agent 显式 --claim-paths 传入)
      2. AGENT_REGISTRY[agent_id]["default_claim_prefixes"] (agent 职能预设)
      3. 都无 → 返回 {"claimed": False} · 打 warning 让 agent 知道不受保护

    agent_id 用 session_id (= DWS_SESSION) 作为 registry 的 owner · 与
    pre_commit_check 的 self_agent_id 语义对齐 · 同 session 多 activation 共用
    同一 marker (merge)。
    """
    paths: list[str] = []
    source = "none"
    if explicit_paths:
        paths = [p for p in explicit_paths if p and p.strip()]
        if paths:
            source = "explicit"
    if not paths:
        # 走 default_prefixes 兜底 · 函数内 import 穿透 monkeypatch / 重加载
        try:
            from scripts.agent.agent_router_registry import AGENT_REGISTRY as _AR
        except Exception:
            _AR = {}
        agent_cfg = _AR.get(agent_id, {}) if isinstance(_AR, dict) else {}
        defaults = agent_cfg.get("default_claim_prefixes") or []
        if defaults:
            paths = list(defaults)
            source = "default_prefixes"

    if not paths or not session_id:
        return {
            "claimed": False,
            "reason": "no paths to claim (no --claim-paths and agent has no default_claim_prefixes)",
            "warning": "§K git commit mutex 不会保护本次 route · worker 可能抢占 staged 文件",
        }

    try:
        from scripts.governance.agent_owner_registry import claim_paths as _claim
    except Exception as exc:
        return {"claimed": False, "reason": f"import agent_owner_registry failed: {exc}"}

    try:
        r = _claim(
            agent_id=session_id,
            paths=paths,
            ttl_seconds=ttl_seconds,
            task_label=f"[{agent_id}] {task_label[:120]}" if task_label else f"[{agent_id}] route auto-claim",
            merge=True,
        )
    except Exception as exc:
        return {"claimed": False, "reason": f"claim_paths raised: {exc}"}

    if not r.get("ok"):
        return {"claimed": False, "reason": r.get("error", "unknown"), "registry_return": r}

    return {
        "claimed": True,
        "source": source,
        "owner_agent_id": session_id,
        "paths": r.get("paths", paths),
        "expires_at": r.get("expires_at"),
        "activation_id": activation_id,
        "ttl_seconds": ttl_seconds,
    }


def _resolve_agent_alias(raw_id: str) -> str | None:
    """2026-09-12 灵芝·自愈医师：为 route 提供 name/self/拼音别名反查。

    历史痛点：list-agents 展示中文名（“灵芝·自愈医师”）但 AGENT_REGISTRY key
    为英文拼音 `self-heal-medic`，代理按直觉传 `ling-zhi` 会判 unknown。
    优先顺序：直接命中 id > name 全名 > name 前缀 > self > id 拼音前缀。
    任何反查失败 → 返回 None，由调用方处理为 unknown 报错。
    """
    if not raw_id:
        return None
    try:
        from scripts.agent.agent_router_commands import AGENT_REGISTRY  # type: ignore
    except Exception:
        try:
            from scripts.agent.agent_router_registry import AGENT_REGISTRY  # type: ignore
        except Exception:
            return None
    raw = str(raw_id).strip()
    if raw in AGENT_REGISTRY:
        return raw
    low = raw.lower()
    # 1) name 全匹配
    for aid, meta in AGENT_REGISTRY.items():
        if str(meta.get("name", "")).strip() == raw:
            return aid
    # 2) name 前缀 (“·”前部分，如 “灵芝” from “灵芝·自愈医师”)
    for aid, meta in AGENT_REGISTRY.items():
        nm = str(meta.get("name", "")).split("·")[0].strip()
        if nm and nm == raw:
            return aid
    # 3) self 匹配
    for aid, meta in AGENT_REGISTRY.items():
        if str(meta.get("self", "")).strip() == raw:
            return aid
    # 4) id 拼音前缀反查（例：ling-zhi 不能直接命中，但“灵芝”在拼音前缀中
    #    无对应，本层仅处理“开头命中同一 id 前缀唯一”癕3）
    prefix_hits = [aid for aid in AGENT_REGISTRY if aid.lower().startswith(low) or low.startswith(aid.lower())]
    if len(prefix_hits) == 1:
        return prefix_hits[0]
    return None


def cmd_route(
    agent_id: str,
    context: str | None = None,
    chain: list[str] | None = None,
    parallel: bool = False,
    source: str = "task",
    host_id: str | None = None,
    control_mode: str | None = None,
    transition_reason: str | None = None,
    fallback_level: str = "none",
    verbose: bool = False,
    rich_context: bool = True,
    claim_paths: list[str] | None = None,
    claim_ttl_seconds: int = 7200,
) -> None:
    _bind_commands()
    """程序化路由：切换到目标智能体。支持上下文传递和多智能体编排。"""
    env_session = str(os.environ.get("DWS_SESSION") or "").strip()
    if not env_session:
        result = {
            "ok": False,
            "error": "⛔ 会话主权缺失：当前终端尚未绑定 DWS_SESSION，禁止 route",
            "hint": "请先执行 gate，并运行 session_init.env_cmd；绑定 session 与任务后再 route",
            "next_action": {
                "tool": "gate",
                "command": "python scripts/agent/agent_router.py gate",
            },
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    # 验证智能体存在
    # 2026-09-12 灵芝·自愈医师：支持 name/self/拼音别名反查。
    # 历史痛：list-agents 展示中文名（灵芝·自愈医师）但 AGENT_REGISTRY key 为英文拼音
    # (self-heal-medic)，代理按直觉传 ling-zhi 会被判 unknown，产生“推荐指引与真身接口
    # 不匹配”癕2。现在先试直接命中，不中则按 name/self/去后缀拼音反查。
    _alias_note = None
    if agent_id not in AGENT_REGISTRY:
        _resolved = _resolve_agent_alias(agent_id)
        if _resolved:
            _alias_note = {"from": agent_id, "to": _resolved}
            agent_id = _resolved
    if agent_id not in AGENT_REGISTRY:
        valid = ", ".join(AGENT_REGISTRY.keys())
        names = ", ".join(f"{a}({AGENT_REGISTRY[a].get('name','')})" for a in AGENT_REGISTRY)
        result = {
            "ok": False,
            "error": f"未知智能体: {agent_id}",
            "valid_agents": valid,
            "hint": "可传 agent_id、中文名 name 或 self（如“灵芝”会反查到 self-heal-medic）",
            "valid_with_names": names,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    # 54.7: chain_remaining 联动 — 未传 chain 时自动从 DAG planner 读取建议
    if not chain:
        try:
            from scripts.agent.task_planner import _find_latest_graph, _get_next_tasks

            graph = _find_latest_graph()
            if graph:
                tasks = graph.get("tasks", [])
                next_tasks = _get_next_tasks(tasks)
                _auto_chain = []
                for _task in next_tasks[1:4]:
                    _agent = _task.get("agent")
                    if _agent and _agent in AGENT_REGISTRY and _agent != agent_id:
                        _auto_chain.append(_agent)
                if _auto_chain:
                    chain = _auto_chain
        except Exception:
            pass

    # 验证 chain 中所有智能体都存在
    if chain:
        invalid = [a for a in chain if a not in AGENT_REGISTRY]
        if invalid:
            result = {"ok": False, "error": f"chain 中有未知智能体: {invalid}"}
            print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            sys.exit(1)

    agent = AGENT_REGISTRY[agent_id]
    try:
        skill_full, skill_source = _resolve_skill_file(agent["skill_path"])
    except SkillPathInputBad as exc:
        result = {"ok": False, "error": f"INPUT_BAD: {exc}", "skill_path": agent["skill_path"]}
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(2)

    # 验证 SKILL 文件存在
    if not skill_full.exists():
        limb_resolved = str(skill_source).startswith("limb")
        result = {
            "ok": False,
            "error": f"SKILL 文件不存在: {agent['skill_path']}",
            "checked_paths": [str(skill_full)] if limb_resolved else [
                str(BASE_DIR / agent["skill_path"]),
                str(_resolve_repo_root() / agent["skill_path"]),
            ],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    # ── 治理门禁：上轮治理未完成时，只允许路由到治理智能体 ──
    state = read_state()
    pending = _resolve_governance_pending(state, get_session_id())
    if pending and isinstance(pending.get("required"), list) and pending["required"]:
        if agent_id not in pending["required"]:
            required_names = [AGENT_REGISTRY.get(a, {}).get("name", a) for a in pending["required"]]
            result = {
                "ok": False,
                "error": "⛔ 治理门禁：上轮治理未完成，禁止路由到非治理智能体",
                "governance_pending": pending,
                "required_agents": pending["required"],
                "required_names": required_names,
                "hint": f"请先路由到: {', '.join(f'{n}({a})' for a, n in zip(pending['required'], required_names))}",
            }
            print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            sys.exit(1)

    _maybe_warn_weak_route_context(context, state)

    # ── 图记忆路由建议（advisory，不阻断路由） ──
    try:
        from scripts.agent.agent_router_command_helpers import suggest_route_from_graph_memory

        # 只在非并行 mode 时输出建议
        if not parallel:
            wg_suggestion = suggest_route_from_graph_memory(
                str(state.get("task_context") or context or agent_id)
            )
            if wg_suggestion:
                _chain_log_item = {
                    "event": "workflow_graph_hint",
                    "suggestion": wg_suggestion,
                    "target_agent": agent_id,
                    "mismatch": wg_suggestion.get("suggested_agent") != agent_id,
                }
                print(json.dumps({
                    "workflow_graph_memory": wg_suggestion,
                    "hint": "图记忆路由建议（advisory，不影响当前路由决策）"
                    if wg_suggestion.get("suggested_agent") == agent_id
                    else f"图记忆推荐: {wg_suggestion.get('suggested_agent')} (均分 {wg_suggestion.get('avg_score', 0):.2f}), 当前路由: {agent_id}。可考虑 --agent 切换。",
                }, ensure_ascii=False, indent=2), flush=True)
    except Exception:
        pass

    # ── 硬锁A/B：confirm_lock（待确认） + drift_lock（漂移降级） ──
    inherited_task_context = state.get("task_context")
    route_context = _validate_route_context(
        supplied_context=context,
        inherited_context=inherited_task_context,
        agent_id=agent_id,
        source=source,
    )
    route_warnings: list[str] = []
    if route_context["missing_required"] and route_context["mode"] == "block":
        result = {
            "ok": False,
            "error": "⛔ route_context 缺失：执行型 route 必须显式提供任务上下文，或继承已有 task_context",
            "route_context_required": True,
            "hint": "请补 `--context`，至少说明 goal / success_criteria / evidence / non_goals / risk",
            "task_context_present": False,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)
    if route_context["missing_required"]:
        route_warnings.append(
            "⚠ route_context 缺失：本次执行型 route 未提供显式上下文，已按策略放行；"
            "建议补 `--context` 或先登记 task_context"
        )
    _maybe_warn_missing_success_criteria(
        route_context["effective"],
        write_intent=route_context["write_intent"],
        analysis_only=route_context["analysis_only"],
    )
    if _route_context_missing_success_criteria(
        route_context["effective"],
        write_intent=route_context["write_intent"],
        analysis_only=route_context["analysis_only"],
    ):
        route_warnings.append(
            "⚠ route_context 缺少 success_criteria：建议补可量化验收（" f"{_EPEV_ROUTE_CONTEXT_HINT}）"
        )
    task_contract = dict(route_context.get("task_contract") or {})
    if route_context["write_intent"] and not route_context["analysis_only"] and task_contract:
        required_missing = [
            key
            for key in ("goal", "success_criteria", "evidence")
            if not bool((task_contract.get("present") or {}).get(key))
        ]
        if required_missing:
            route_warnings.append(
                "⚠ task_acceptance_contract 不完整：缺少 "
                + ", ".join(required_missing)
                + "；建议补足 goal / success_criteria / evidence"
            )
    ctx_text = route_context["effective"]
    confirm_lock = dict(state.get("confirm_lock") or {})
    drift_lock = dict(state.get("drift_lock") or {})

    # 上锁：明确“只分析/不要执行”
    if context and _is_analysis_only_intent(context):
        confirm_lock = {
            "active": True,
            "reason": "analysis_only_without_explicit_execute",
            "set_at": now(),
            "source": "route_context",
            "note": "仅允许侦查/分析，禁止进入副作用执行",
        }
    # 解锁：明确“执行/确认执行”
    elif context and _is_confirm_release_intent(context):
        confirm_lock = {
            "active": False,
            "reason": "explicit_execute_confirmed",
            "set_at": now(),
            "source": "route_context",
        }

    state["confirm_lock"] = confirm_lock

    # 漂移锁由 gate 感知层维护；route 仅执法
    drift_active = bool(drift_lock.get("active"))
    confirm_active = bool(confirm_lock.get("active"))
    write_intent = _is_write_execution_intent(ctx_text, agent_id)
    release_intent = _is_confirm_release_intent(ctx_text)

    if confirm_active and write_intent and not release_intent:
        result = {
            "ok": False,
            "error": "⛔ confirm_lock：当前处于“只分析待确认”模式，禁止执行型路由",
            "confirm_lock": confirm_lock,
            "hint": "如需放行，请在指令中明确写“执行/确认执行”",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    if drift_active and write_intent and source != "governance":
        result = {
            "ok": False,
            "error": "⛔ drift_lock：检测到风险漂移，当前只允许侦查/治理路由",
            "drift_lock": drift_lock,
            "hint": "先完成治理修复，或由治理路径显式放行",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)

    # ── 会话主权 + 并行模式检查 ──
    session_id, session_recovery = _resolve_session_for_route(state)
    supplied_context = str(context).strip() if context is not None else None
    inherited_task_context_text = str(inherited_task_context or "").strip()
    task_context_switched = bool(not parallel and supplied_context and supplied_context != inherited_task_context_text)
    bridge_context = _select_recent_bridge_context(state, session_id)
    bridge_task_hint = _build_bridge_task_hint(bridge_context)
    effective_task_context = ctx_text
    if bridge_task_hint:
        effective_task_context = (
            f"{effective_task_context}\n[bridge] {bridge_task_hint}".strip()
            if effective_task_context
            else f"[bridge] {bridge_task_hint}"
        )
    workspace_required, workspace_reason = _workspace_requirement_for_session(
        state,
        session_id,
        agent_id=agent_id,
        task_context=effective_task_context,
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
            "error": "⛔ 工作区门禁：当前窗口未进入本 session 的期望工作区，禁止 route",
            "workspace_guard": workspace_guard,
            "hint": "请先执行 recovery.env_cmd / bootstrap_cmd / workspace_cmd，再重新 gate/route",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        sys.exit(1)
    active = _get_active_agents(state)
    my_prev = _get_session_current_entry(state, session_id)
    force_returned = None

    if parallel:
        my_agents = [a for a in active if a.get("owner_session") == session_id]
        if len(my_agents) >= MAX_PARALLEL_AGENTS:
            result = {
                "ok": False,
                "error": f"⛔ 本session并行槽位已满（{len(my_agents)}/{MAX_PARALLEL_AGENTS}）",
                "active_agents": [a["id"] for a in my_agents],
                "hint": "请先 return 一个智能体再添加新的并行任务",
            }
            print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            sys.exit(1)
        if any(a["id"] == agent_id and a.get("owner_session") == session_id for a in active):
            result = {"ok": False, "error": f"智能体 {agent_id} 已在本session并行执行中，不可重复路由"}
            print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            sys.exit(1)
    else:
        # 默认单体模式：仅回归本 session 的已有智能体（不影响其他窗口）
        if my_prev:
            force_returned = my_prev["id"]
            _remove_active_agent_by_activation(state, my_prev.get("activation_id"))
            append_log(
                {
                    "event": "force_return",
                    "agent": my_prev["id"],
                    "activation_id": my_prev.get("activation_id"),
                    "reason": f"session({session_id})新路由到 {agent_id} 时回归",
                    "timestamp": now(),
                }
            )
            # P2: route 时 force_return 补写 chain_log 条目
            _trace_id = my_prev.get("trace_id") or state.get("trace_id", "unknown")
            _routed_at = my_prev.get("routed_at") or state.get("routed_at")
            _dur = None
            if _routed_at:
                try:
                    start = datetime.fromisoformat(_routed_at.replace("Z", "+00:00"))
                    _dur = (datetime.now(timezone.utc) - start).total_seconds()
                except Exception:
                    pass
            _chain_log_write(
                trace_id=_trace_id,
                agent_id=my_prev["id"],
                agent_name=AGENT_REGISTRY.get(my_prev["id"], {}).get("name", my_prev["id"]),
                status="force_returned",
                duration_seconds=_dur,
                phase="interrupted",
                session_id=session_id,
                activation_id=my_prev.get("activation_id"),
                parent_activation_id=my_prev.get("parent_activation_id"),
                parent_trace_id=my_prev.get("parent_trace_id"),
                git_branch=session_scope.get("git_branch"),
                git_worktree_root=session_scope.get("git_worktree_root"),
                git_worktree_name=session_scope.get("git_worktree_name"),
            )
        if task_context_switched:
            _reset_session_task_runtime(state, session_id)

    # 更新状态（global fields kept for backward compat）
    parent_trace_id = state.get("prior_trace_id")
    activation_entry = _add_active_agent(
        state,
        agent_id,
        parallel=parallel,
        owner_session=session_id,
        trace_id=str(uuid.uuid4())[:8],
        parent_trace_id=parent_trace_id,
    )
    # ADR-0399 闸二前置：把"哪个窗口开的"写进激活账本（best-effort，解析不出则留空=兼容旧行为）
    try:
        from scripts.agent.host_window import current_window_sid

        _win = current_window_sid()
        if _win:
            activation_entry["owner_host_sid"] = _win
    except Exception:
        pass
    if pending and isinstance(pending.get("required"), list) and agent_id in pending["required"]:
        activation_entry["governance_claimed"] = True
        activation_entry["governance_required_snapshot"] = list(dict.fromkeys(pending["required"]))
        packets = state.setdefault("activation_packets", {})
        activation_packet = dict(packets.get(activation_entry.get("activation_id")) or {})
        activation_packet.update(
            {
                "agent_id": agent_id,
                "session_id": session_id,
                "trace_id": activation_entry.get("trace_id") or state.get("trace_id", ""),
                "activation_id": activation_entry.get("activation_id"),
                "governance_claimed": True,
                "governance_required_snapshot": list(dict.fromkeys(pending["required"])),
            }
        )
        packets[activation_entry["activation_id"]] = activation_packet
    state["current_agent"] = agent_id
    state["routed_at"] = activation_entry.get("routed_at")
    state["git_head_at_route"] = get_git_head()
    state["trace_id"] = activation_entry.get("trace_id")
    if context is not None:
        if supplied_context:
            state["task_context"] = supplied_context
        else:
            state.pop("task_context", None)
    elif inherited_task_context:
        state["task_context"] = inherited_task_context
    state["session_scope"] = session_scope
    # v0.9.1 · SOP §K.8 补救: 把 auto-claim 结果挂 activation_entry · 供 return 用
    _auto_claim_result = _auto_claim_paths_for_route(
        agent_id=agent_id,
        session_id=env_session,
        activation_id=activation_entry.get("activation_id"),
        explicit_paths=claim_paths,
        task_label=str(context or "")[:200],
        ttl_seconds=claim_ttl_seconds,
    )
    activation_entry["auto_claim"] = _auto_claim_result
    route_host = _normalize_host_id(host_id, source=source)
    host_transition = _record_host_transition(
        state,
        to_host=route_host,
        session_id=session_id,
        source=source,
        reason=transition_reason or ("parallel_route" if parallel else "route"),
        control_mode=control_mode or ("parallel" if parallel else "exclusive"),
        fallback_level=fallback_level,
        fallback_pending=False,
    )
    if chain:
        state["chain_remaining"] = chain
    write_state(state)
    # ── 图记忆增强路由：写入 WorkflowGraph（rich_context 时才执行）──
    if rich_context:
        try:
            from scripts.agent.workflow_graph import WorkflowGraph

            wg = WorkflowGraph()
            wg_query = str(state.get("task_context") or context or agent_id)
            wg_node_id = wg.add_route(
                query=wg_query,
                specialist=agent_id,
                confidence=0.8,
                activation_id=activation_entry.get("activation_id"),
                context={
                    "source": source,
                    "parallel": parallel,
                    "agent_name": agent.get("name", agent_id),
                },
            )
            if wg_node_id:
                activation_entry["workflow_graph_node_id"] = wg_node_id
                state["workflow_graph_node_id"] = wg_node_id
                write_state(state)
        except Exception:
            pass
    if rich_context:
        try:
            from scripts.agent.session_mind_snapshot import write_snapshot

            write_snapshot(refresh_bridge=False)
        except Exception:
            pass

    # 记录日志
    append_log(
        {
            "event": "route",
            "display_contract_version": 2,
            "agent": agent_id,
            "agent_name": agent["name"],
            "agent_self": agent.get("self", ""),
            "display": (
                f"{agent.get('emoji', '🎭')} {agent['name']}（{agent.get('self', '')}）在岗！"
                if agent.get("self")
                else f"{agent.get('emoji', '🎭')} {agent['name']}在岗！"
            ),
            "trace_id": activation_entry.get("trace_id"),
            "activation_id": activation_entry.get("activation_id"),
            "has_context": bool(state.get("task_context")),
            "chain_remaining": state.get("chain_remaining"),
            "timestamp": now(),
        }
    )

    return _finalize_route_result(
        {
            "agent_id": agent_id,
            "agent": agent,
            "chain": chain,
            "context": context,
            "effective_task_context": effective_task_context,
            "bridge_context": bridge_context,
            "parallel": parallel,
            "skill_source": skill_source,
            "state": state,
            "session_id": session_id,
            "activation_entry": activation_entry,
            "host_transition": host_transition,
            "confirm_lock": confirm_lock,
            "drift_lock": drift_lock,
            "session_scope": session_scope,
            "workspace_guard": workspace_guard,
            "force_returned": force_returned,
            "my_prev": my_prev,
            "session_recovery": session_recovery,
            "verbose": verbose,
            "rich_context": rich_context,
            "route_warnings": route_warnings,
        }
    )
