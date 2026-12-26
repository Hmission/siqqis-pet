"""Route result assembly helpers for agent router."""

from __future__ import annotations

import json
import os
from datetime import datetime

from scripts.agent.agent_router_route_context_support import enrich_route_result as _enrich_route_result
from scripts.agent.agent_router_route_output_support import emit_route_result as _emit_route_result


def _derive_bridge_specialist_hints(bridge_context: dict, *, current_agent: str | None = None) -> tuple[list[str], str]:
    if not isinstance(bridge_context, dict) or not bridge_context:
        return [], ""

    segments: list[str] = []
    explicit_preferred: list[str] = []
    progress_card = bridge_context.get("progress_card")
    if isinstance(progress_card, dict):
        next_specialist_hint = progress_card.get("next_specialist_hint")
        next_specialist_source = progress_card.get("next_specialist_source")
        trust_progress_hint = (
            isinstance(next_specialist_hint, str)
            and bool(next_specialist_hint)
            and next_specialist_hint != current_agent
            and (
                (
                    isinstance(next_specialist_source, str)
                    and next_specialist_source in {"trace_hint", "trace_next_agent"}
                )
                or not (
                    isinstance(progress_card.get("next_recommendation"), str)
                    and progress_card.get("next_recommendation") == f"route:{next_specialist_hint}"
                )
            )
        )
        if trust_progress_hint:
            explicit_preferred.append(next_specialist_hint)
        for key in ("goal", "next_recommendation"):
            value = progress_card.get(key)
            if isinstance(value, str) and value:
                segments.append(value)
    handoff_min_pack = bridge_context.get("handoff_min_pack")
    if isinstance(handoff_min_pack, dict):
        next_specialist_hint = handoff_min_pack.get("next_specialist_hint")
        if isinstance(next_specialist_hint, str) and next_specialist_hint and next_specialist_hint != current_agent:
            explicit_preferred.append(next_specialist_hint)
        next_hint = handoff_min_pack.get("next_hint")
        if isinstance(next_hint, str) and next_hint:
            segments.append(next_hint)
        handoff_reason = handoff_min_pack.get("handoff_reason")
        if isinstance(handoff_reason, str) and handoff_reason:
            segments.append(handoff_reason)
        open_questions = handoff_min_pack.get("open_questions")
        if isinstance(open_questions, list):
            segments.extend(str(item) for item in open_questions[:2] if isinstance(item, str) and item)

    explicit_preferred = [agent_id for agent_id in dict.fromkeys(explicit_preferred) if agent_id in AGENT_REGISTRY]
    if explicit_preferred:
        bridge_reason = ""
        next_recommendation = progress_card.get("next_recommendation") if isinstance(progress_card, dict) else ""
        if (
            isinstance(next_recommendation, str)
            and next_recommendation
            and not next_recommendation.startswith("route:")
        ):
            bridge_reason = next_recommendation[:120]
        elif segments:
            bridge_reason = segments[0][:120]
        else:
            bridge_reason = f"explicit_next={explicit_preferred[0]}"
        return explicit_preferred, bridge_reason

    text = " ".join(segments).lower().strip()
    if not text:
        return [], ""

    hits: list[tuple[int, str]] = []
    for agent_id, info in AGENT_REGISTRY.items():
        if agent_id == current_agent or agent_id in {"di-ting", "xie-zhi"}:
            continue
        keywords = [str(item).lower() for item in (info.get("keywords") or []) if str(item).strip()]
        score = sum(1 for kw in keywords if kw and kw in text)
        if score > 0:
            hits.append((score, agent_id))
    hits.sort(key=lambda item: (-item[0], item[1]))
    preferred_agents = [agent_id for _, agent_id in hits[:3]]

    bridge_reason = ""
    next_recommendation = progress_card.get("next_recommendation") if isinstance(progress_card, dict) else ""
    if isinstance(next_recommendation, str) and next_recommendation and not next_recommendation.startswith("route:"):
        bridge_reason = next_recommendation[:120]
    elif segments:
        bridge_reason = segments[0][:120]
    return preferred_agents, bridge_reason


def _bind_route_support():
    from scripts.agent import agent_router_route_support as route_support

    route_support._bind_commands()
    g = globals()
    for name in dir(route_support):
        if name.startswith("__"):
            continue
        g[name] = getattr(route_support, name)
    return route_support


def finalize_route_result(route_ctx: dict) -> None:
    _bind_route_support()
    agent_id = route_ctx["agent_id"]
    agent = route_ctx["agent"]
    chain = route_ctx["chain"]
    context = route_ctx["context"]
    effective_task_context = route_ctx.get("effective_task_context") or context
    bridge_context = route_ctx.get("bridge_context") or {}
    parallel = route_ctx["parallel"]
    skill_source = route_ctx["skill_source"]
    state = route_ctx["state"]
    session_id = route_ctx["session_id"]
    activation_entry = route_ctx["activation_entry"]
    host_transition = route_ctx["host_transition"]
    confirm_lock = route_ctx["confirm_lock"]
    drift_lock = route_ctx["drift_lock"]
    session_scope = route_ctx["session_scope"]
    workspace_guard = route_ctx["workspace_guard"]
    force_returned = route_ctx["force_returned"]
    my_prev = route_ctx["my_prev"]
    session_recovery = dict(route_ctx.get("session_recovery") or {})
    verbose = bool(route_ctx.get("verbose", False))
    rich_context = bool(route_ctx.get("rich_context", True))
    # ── 断链#1连通：感知数据→路由决策（风险感知注入）──
    perception = _collect_perception() if rich_context else {}
    route_warnings = list(route_ctx.get("route_warnings") or [])
    if perception.get("governance_score") and perception["governance_score"] < 70:
        route_warnings.append(f"⚠ 治理分数低({perception['governance_score']}/100)，执行时注意质量")
    if perception.get("high_severity_pitfalls"):
        route_warnings.append(f"⚠ 已知高危陷阱: {', '.join(perception['high_severity_pitfalls'])}")
    if perception.get("warnings"):
        for w in perception["warnings"][:2]:
            if (
                "oversized" in w
                or "log_stale" in w
                or w.startswith("branch_mismatch:")
                or w.startswith("execution_stability:")
            ):
                route_warnings.append(f"⚠ {w}")
    _stab = perception.get("execution_stability") or {}
    _stab_latest = _stab.get("latest") or {}
    if _stab.get("status") in ("warn", "fail"):
        _lock_names = [
            name for name in ("confirm", "drift", "sovereignty") if (_stab_latest.get("locks") or {}).get(name)
        ]
        _lock_text = ",".join(_lock_names) if _lock_names else "none"
        route_warnings.append(
            "⚠ 执行稳定性"
            f"({_stab.get('status')}): permission={_stab_latest.get('exec_permission', 'unknown')}, "
            f"locks={_lock_text}, mirror={_stab_latest.get('selected_mirror', 'unknown')}"
        )
    if skill_source == "repo_root_fallback":
        route_warnings.append(f"⚠ SKILL 回退加载：{agent['skill_path']} 来自主仓根目录")

    # feedback risk warning
    fb_risk = perception.get("feedback_risk", {})
    if fb_risk.get("high_priority_count", 0) > 0:
        _fb_issues = fb_risk.get("top_issues", [])
        _fb_summary = "; ".join((i.get("summary") or i.get("file_path") or "?")[:50] for i in _fb_issues[:2])
        route_warnings.append(f"⚠ 近期高危反馈({fb_risk['high_priority_count']}件): {_fb_summary}")

    # ── 断链#3连通：异常模式→路由预警 ──
    exception_patterns_path = BASE_DIR / "config" / "exception_patterns.json"
    agent_pitfall_hints = []
    try:
        if exception_patterns_path.exists():
            from scripts.agent.exception_handler import match_error

            ep_data = json.loads(exception_patterns_path.read_text(encoding="utf-8"))
            patterns = ep_data.get("patterns", [])
            agent_cats = {
                "shell": ["hei-xiong-jing", "ye-xiao"],
                "git": ["ye-xiao"],
                "editor": ["hei-xiong-jing", "hu-mei-ren"],
            }
            for p in patterns:
                cat = p.get("category", "")
                if agent_id in agent_cats.get(cat, []):
                    agent_pitfall_hints.append(f"⚡ {p['id']}: {p.get('auto_action', '')[:40]}")
    except (ImportError, OSError, json.JSONDecodeError):
        pass

    # ── EFF-07: 疤痕记忆——模块级 pitfall 注入路由前置 ──
    pitfall_warnings = []
    try:
        from scripts.agent.agent_router_governance import AGENT_MODULE_MAP as _AMM

        _agent_mods = _AMM.get(agent_id, [])
        for _mod in _agent_mods:
            _manifest_path = BASE_DIR / _mod / "manifest.py"
            if _manifest_path.exists():
                _manifest_text = _manifest_path.read_text(encoding="utf-8", errors="replace")
                if "known_pitfalls" in _manifest_text:
                    import ast

                    for _node in ast.walk(ast.parse(_manifest_text)):
                        if isinstance(_node, ast.Assign):
                            for _t in _node.targets:
                                if isinstance(_t, ast.Name) and _t.id == "known_pitfalls":
                                    try:
                                        _val = ast.literal_eval(_node.value)
                                        if isinstance(_val, list):
                                            for _pit in _val[:3]:
                                                if isinstance(_pit, dict):
                                                    pitfall_warnings.append(
                                                        f"⚡ {_pit.get('id','?')}: {_pit.get('description','')[:50]}"
                                                    )
                                                elif isinstance(_pit, str):
                                                    pitfall_warnings.append(f"⚡ {_pit[:60]}")
                                    except (ValueError, SyntaxError):
                                        pass
    except Exception:
        pass

    from scripts.agent.agent_router_governance import AGENT_MODULE_MAP

    agent_modules = AGENT_MODULE_MAP.get(agent_id, [])
    preflight_results = []
    graph_context = []
    manifest_ctx = None
    prior_context = []

    # ── KG blast_radius 自然语言→影响文件清单注入（rich_context 时才执行）──
    kg_blast_result = None
    if rich_context:
        try:
            from scripts.search.kg_route import kg_route_blast

            _task_text = effective_task_context or context or state.get("task_context", "")
            if _task_text:
                _kg_blast = kg_route_blast(_task_text, direction="downstream", depth=2)
                if _kg_blast and _kg_blast.get("root"):
                    kg_blast_result = {
                        "source": "kg_route_blast",
                        "root": _kg_blast["root"],
                        "root_path": _kg_blast.get("root_path", ""),
                        "total_affected": _kg_blast["total_affected"],
                        "by_depth": [
                            {"depth": bd["depth"], "count": bd["count"]} for bd in _kg_blast.get("by_depth", [])
                        ],
                        "hint": "KG blast_radius: 自然语言任务→知识图谱爆炸半径影响文件清单",
                    }
                    # ── 日志追踪：每次成功 KG blast 落盘 JSONL ──
                    try:
                        _log_path = BASE_DIR / "data" / "metrics" / "kg_blast_trace.jsonl"
                        _log_path.parent.mkdir(parents=True, exist_ok=True)
                        _ts = datetime.now().isoformat()
                        _log_entry = json.dumps(
                            {
                                "ts": _ts,
                                "task_text": _task_text[:200],
                                "root": _kg_blast["root"],
                                "root_path": _kg_blast.get("root_path", ""),
                                "total_affected": _kg_blast["total_affected"],
                                "depth": 2,
                                "direction": "downstream",
                                "session_id": route_ctx.get("session_id", ""),
                                "agent_id": route_ctx.get("agent_id", ""),
                            },
                            ensure_ascii=False,
                        )
                        with open(_log_path, "a", encoding="utf-8") as _f:
                            _f.write(_log_entry + "\n")
                    except Exception:
                        pass
        except Exception:
            pass
    route_ctx["kg_blast_result"] = kg_blast_result

    if rich_context:
        # ── 图谱预飞检查（保底机制：让智能体开工前知道领域全貌）──
        for mod in agent_modules:
            import io as _io
            import contextlib as _contextlib

            with _contextlib.redirect_stdout(_io.StringIO()):
                pf = graph_preflight(mod)
            if pf:
                preflight_results.append(pf)

        # ── 坑#25修复：manifest dangerZones 前置注入 ──
        danger_zones = _scan_manifest_dangers(agent_modules)
        for dz in danger_zones[:5]:
            route_warnings.append(f"⚠ manifest_danger: {dz}")

        # ── 断链#2连通：图谱→路由决策 ──
        try:
            from scripts.search.knowledge_graph_query import GraphEngine, load_graph
            import io as _io
            import contextlib as _contextlib

            with _contextlib.redirect_stdout(_io.StringIO()):
                data = load_graph()
            if data:
                ge = GraphEngine(data)
                for mod in agent_modules:
                    try:
                        result_mod = ge.impact_analysis(mod)
                        if result_mod and "error" not in result_mod:
                            related = result_mod.get("direct_impact", [])[:3]
                            compact = [
                                {"path": r.get("path", ""), "module": r.get("module", "")}
                                for r in related
                                if r.get("path")
                            ]
                            mod_ctx = {"module": mod, "related": compact} if compact else {"module": mod}
                            try:
                                _hs = ge.hotspots()
                                _top_nodes = _hs.get("top_nodes", [])
                                _mod_hotspots = [
                                    h for h in _top_nodes[:10] if _guess_module_from_id(h.get("id", "")) == mod
                                ][:3]
                                if _mod_hotspots:
                                    mod_ctx["hotspots"] = [
                                        {"id": h["id"], "degree": h.get("degree", 0)} for h in _mod_hotspots
                                    ]
                            except Exception:
                                pass
                            try:
                                _cp = ge.cross_module_coupling()
                                mod_coupling = 0
                                for pair_info in _cp.get("coupling_pairs", []):
                                    pair = pair_info.get("pair", "")
                                    parts = pair.split(" <-> ")
                                    if mod in parts:
                                        mod_coupling += pair_info.get("edge_count", 0)
                                mod_ctx["coupling"] = round(mod_coupling, 2)
                            except Exception:
                                mod_ctx["coupling"] = 0
                            graph_context.append(mod_ctx)
                    except Exception:
                        pass
        except Exception:
            pass

        # ── manifest_context 注入：若注册表配置了 manifest_context_path，加载模块索引摘要 ──
        mcp = agent.get("manifest_context_path")
        if mcp:
            mcp_full = BASE_DIR / mcp
            if mcp_full.exists():
                try:
                    import json as _json

                    _raw = _json.loads(mcp_full.read_text(encoding="utf-8"))
                    _modules = _raw.get("modules", [])
                    manifest_ctx = {
                        "module_count": len(_modules),
                        "modules_summary": [
                            {"id": m.get("id"), "layer": m.get("layer"), "file": m.get("_file")} for m in _modules
                        ],
                        "source": str(mcp),
                        "hint": "改画布模块前先读目标模块的 manifest（在文件末尾）了解职责/依赖/红线。新文件必带 manifest+test。",
                    }
                except Exception:
                    pass

        # ── 链路日志：读取前序上下文（L1感知核心）──
        from scripts.agent.chain_logger import read_trace as _chain_log_read, read_recent as _chain_log_recent

        _prior_trace_for_context = activation_entry.get("parent_trace_id") or state["trace_id"]
        prior_context = _chain_log_read(_prior_trace_for_context, last_n=1)
        if not prior_context:
            prior_context = _chain_log_recent(last_n=1)
    chain_decision = _infer_task_shape(
        effective_task_context or state.get("task_context"),
        agent_id=agent_id,
        chain=chain,
        confirm_lock=confirm_lock,
        drift_lock=drift_lock,
    )
    bridge_preferred_agents, bridge_reason = _derive_bridge_specialist_hints(
        bridge_context,
        current_agent=agent_id,
    )
    if bridge_preferred_agents:
        chain_decision["bridge_preferred_agents"] = bridge_preferred_agents
    if bridge_reason:
        chain_decision["bridge_reason"] = bridge_reason
    specialist_decision = _infer_specialist_decision(agent_id, chain_decision)

    _route_collab_next_action = _pick_next_action_from_collaboration(
        specialist_decision.get("collaboration_actions", []),
        fallback={"tool": "continue_or_return", "agent_id": agent_id},
    )
    _route_long_chain_suggestion = _route_collab_next_action
    result = {
        "ok": True,
        "action": "route",
        "trace_id": state["trace_id"],
        "session_id": session_id,
        "activation_id": activation_entry.get("activation_id"),
        "parent_trace_id": activation_entry.get("parent_trace_id"),
        "agent_id": agent_id,
        "agent_name": agent["name"],
        "agent_self": agent["self"],
        "skill_path": agent["skill_path"],
        "skill_source": skill_source,
        "summary": agent.get("summary", ""),
        "_display": (
            f"{agent.get('emoji', '🎭')} {agent['name']}（{agent.get('self', '')}）在岗！"
            if agent.get("self")
            else f"{agent.get('emoji', '🎭')} {agent['name']}在岗！"
        ),
        "task_shape": chain_decision.get("task_shape", ""),
        "chain_decision": chain_decision,
        "specialist_decision": specialist_decision,
        "collaboration_actions": specialist_decision.get("collaboration_actions", []),
        "route_chain": {
            "owner": specialist_decision.get("owner") or agent_id,
            "collaborators": list(specialist_decision.get("collaborators") or []),
            "audit_only": list(specialist_decision.get("audit_only") or []),
            "mode": specialist_decision.get("mode") or "",
        },
        "next_action": _route_collab_next_action,
        "router_suggestion": dict(_route_collab_next_action),
        "routing_authority": {
            "owner": "siqqis",
            "specialist_may_only_suggest": True,
            "activation_changes_require_route": True,
        },
        "route_context_mode": "rich" if rich_context else "fast",
    }
    if not rich_context:
        result["route_context_hint"] = "当前使用轻量程序化路由；使用 --rich-context 或移除 --fast 以启用图谱/RAG/记忆包"
    if session_recovery.get("corrected"):
        result["session_recovery"] = session_recovery
    long_chain_state = _build_long_chain_state(
        state=state,
        session_id=session_id,
        phase="route",
        trace_id=state.get("trace_id", ""),
        activation_id=activation_entry.get("activation_id", "") or "",
        task_context=effective_task_context or state.get("task_context"),
        chain_decision=chain_decision,
        specialist_decision=specialist_decision,
        next_action=_route_collab_next_action,
    )
    result["long_chain_state"] = long_chain_state
    _route_long_chain_suggestion = _pick_next_action_from_long_chain(
        long_chain_state,
        fallback=_route_collab_next_action,
    )
    result["next_action"] = _route_long_chain_suggestion
    result["router_suggestion"] = dict(_route_long_chain_suggestion)
    result.update(
        _build_session_observability(
            state,
            session_id,
            current_activation_id=activation_entry.get("activation_id"),
        )
    )
    result.update(_build_control_plane_snapshot(state, session_id))
    result["host_transition"] = host_transition
    if agent.get("needs_recon_6d"):
        result["recon_capabilities"] = {
            "governance_6d_lite": True,
            "mode": "protocol-layer",
            "rule": "侦查先判 surface/anchor/state，再决定 strategy",
        }
    result["recon_evidence"] = {
        "required": bool(agent.get("needs_recon_6d") or agent.get("recon_commands")),
        "status": "pending",
        "commands_hint": list(agent.get("recon_commands") or [])[:2],
    }
    # v0.9.1 · SOP §K.8 补救: 把 auto_claim 状态暴露给调用方
    _auto_claim_payload = activation_entry.get("auto_claim") if isinstance(activation_entry, dict) else None
    if _auto_claim_payload:
        result["auto_claim"] = _auto_claim_payload
    _enrich_data = _enrich_route_result(
        {
            "result": result,
            "agent": agent,
            "agent_id": agent_id,
            "context": context,
            "perception": perception,
            "state": state,
            "session_id": session_id,
            "activation_entry": activation_entry,
            "chain_decision": chain_decision,
            "specialist_decision": specialist_decision,
            "long_chain_state": long_chain_state,
            "prior_context": prior_context,
            "preflight_results": preflight_results,
            "graph_context": graph_context,
            "manifest_ctx": manifest_ctx,
            "bridge_context": bridge_context,
            "effective_task_context": effective_task_context,
            "route_warnings": route_warnings,
            "agent_pitfall_hints": agent_pitfall_hints,
            "pitfall_warnings": pitfall_warnings,
            "workspace_guard": workspace_guard,
            "force_returned": force_returned,
            "my_prev": my_prev,
            "parallel": parallel,
            "rich_context": rich_context,
        }
    )
    result = _enrich_data["result"]
    state = _enrich_data["state"]
    activation_entry = _enrich_data["activation_entry"]
    return _emit_route_result(
        {
            "result": result,
            "agent": agent,
            "agent_id": agent_id,
            "context": context,
            "state": state,
            "session_id": session_id,
            "session_scope": session_scope,
            "activation_entry": activation_entry,
            "chain_decision": chain_decision,
            "specialist_decision": specialist_decision,
            "confirm_lock": confirm_lock,
            "drift_lock": drift_lock,
            "route_model_gate": _enrich_data["route_model_gate"],
            "route_selected_mirror": _enrich_data["route_selected_mirror"],
            "host_transition": host_transition,
            "verbose": verbose,
            "kg_blast_result": route_ctx.get("kg_blast_result"),
        }
    )
