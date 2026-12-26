"""Route context enrichment helpers for agent router."""

from __future__ import annotations

import json
import os

from scripts.agent.agent_router_command_helpers import (
    compress_high_order_context,
    select_high_order_guard,
    build_return_closure_packet,
    summarize_return_closure,
)


def _bind_route_result_support():
    from scripts.agent import agent_router_route_result_support as route_result_support

    route_result_support._bind_route_support()
    g = globals()
    for name in dir(route_result_support):
        if name.startswith("__"):
            continue
        g[name] = getattr(route_result_support, name)
    return route_result_support


def _format_guidance_list(prefix: str, values: object, *, max_items: int = 2, max_len: int = 120) -> str:
    if not isinstance(values, list):
        return ""
    items = [str(item).strip() for item in values if str(item).strip()]
    if not items:
        return ""
    max_items = max(1, int(max_items))
    max_len = max(8, int(max_len))
    selected: list[str] = []
    for item in items[:max_items]:
        if selected and selected[-1].endswith("…"):
            break
        candidate = "; ".join(selected + [item])
        if len(candidate) <= max_len:
            selected.append(item)
            continue
        break
    if not selected:
        first = items[0]
        selected = [first[: max_len - 1] + "…" if len(first) > max_len else first]
    body = "; ".join(selected)
    truncated = len(selected) < min(len(items), max_items)
    if truncated and not body.endswith("…"):
        body = (body[: max_len - 1] if len(body) >= max_len else body) + "…"
    return f"{prefix}{body}"


def enrich_route_result(route_ctx: dict) -> dict:
    _bind_route_result_support()
    result = route_ctx["result"]
    agent = route_ctx["agent"]
    agent_id = route_ctx["agent_id"]
    context = route_ctx["context"]
    perception = route_ctx["perception"]
    state = route_ctx["state"]
    session_id = route_ctx["session_id"]
    activation_entry = route_ctx["activation_entry"]
    chain_decision = route_ctx["chain_decision"]
    specialist_decision = route_ctx["specialist_decision"]
    long_chain_state = route_ctx["long_chain_state"]
    prior_context = route_ctx["prior_context"]
    preflight_results = route_ctx["preflight_results"]
    graph_context = route_ctx["graph_context"]
    manifest_ctx = route_ctx["manifest_ctx"]
    bridge_context = route_ctx.get("bridge_context") or {}
    effective_task_context = route_ctx.get("effective_task_context") or context
    route_warnings = route_ctx["route_warnings"]
    agent_pitfall_hints = route_ctx["agent_pitfall_hints"]
    pitfall_warnings = route_ctx["pitfall_warnings"]
    workspace_guard = route_ctx["workspace_guard"]
    force_returned = route_ctx["force_returned"]
    my_prev = route_ctx["my_prev"]
    parallel = route_ctx["parallel"]
    rich_context = bool(route_ctx.get("rich_context", True))
    bridge_handoff_min_pack = (
        bridge_context.get("handoff_min_pack") if isinstance(bridge_context.get("handoff_min_pack"), dict) else {}
    )
    bridge_progress_pointer = bridge_context.get("progress_pointer")
    # ── 9D Memory Bus：装填记忆包（Wave 48: 含 prior_trace_id 时 D5 加载上一 agent 摘要）──
    if rich_context:
        try:
            from scripts.agent.memory_bus import assemble_memory_package

            _prior_trace = activation_entry.get("parent_trace_id") or state.get("prior_trace_id")
            _mem_pkg = assemble_memory_package(
                agent_id=agent_id,
                trace_id=state["trace_id"],
                env="cursor",
                task_hint=context or "",
                prior_trace_id=_prior_trace,
                stats_only=True,
                sync_to_qoder=True,
            )
            _mem_stats = _mem_pkg.pop("_stats", {})
            if _mem_stats:
                result["memory_bus"] = {
                    "total_tokens": _mem_stats.get("total_tokens", 0),
                    "storage_only_tokens": _mem_stats.get("storage_only_tokens", 0),
                    "utilization": _mem_stats.get("utilization", 0),
                    "empty_dimensions": _mem_stats.get("empty_dimensions", 0),
                    "latency_ms": _mem_stats.get("latency_ms", 0),
                }
                result["memory_packet"] = {
                    "packet_type": "memory",
                    "trace_id": state["trace_id"],
                    "agent_id": agent_id,
                    "summary": result["memory_bus"],
                }
        except Exception as _mem_err:
            logger.debug("memory_bus 装填失败: %s", _mem_err)
    _route_model_gate = {}
    _route_selected_mirror = "mirror_plain_cn"
    _route_selected_mirror_source = "gate"
    _route_fallback_reason = ""
    # ── Wave 66-3: GovernancePacket 注入 route 返回体 ──
    if rich_context:
        try:
            from scripts.agent.governance_packet import build_governance_packet_from_perception

            _perception_data = result.get("perception") or perception or {}
            _gov_pkt = build_governance_packet_from_perception(_perception_data, state.get("trace_id", ""))
            if not _gov_pkt.is_empty():
                result["governance_packet"] = _gov_pkt.to_summary_dict()
        except Exception as _gp_err:
            logger.debug("governance_packet 构建失败: %s", _gp_err)
    # ── 潜意识装填：32B 副脑提取背景信号注入 Cursor rules ──
    _skip_heavy_route_injection = (
        (not rich_context)
        or bool(os.environ.get("PYTEST_CURRENT_TEST"))
        or os.environ.get("SIQQIS_SKIP_HEAVY_ROUTE_INJECTION") == "1"
    )
    if not _skip_heavy_route_injection:
        try:
            from scripts.agent.subconscious_loader import build_subconscious_pack, inject_to_cursor_rules

            _sub_pack = build_subconscious_pack(
                agent_id=agent_id,
                session_id=session_id,
                task_hint=context or "",
                max_tokens=400,
                use_32b=True,
                perception=perception,
            )
            _route_model_gate = _sub_pack.get("model_gate") or {}
            _route_selected_mirror = _sub_pack.get("selected_mirror", "mirror_plain_cn")
            _route_selected_mirror_source = _sub_pack.get("selected_mirror_source", "gate")
            _route_fallback_reason = _sub_pack.get("fallback_reason", "")
            if _sub_pack.get("ok") and _sub_pack.get("compressed"):
                # Wave D v1.2: 确保 DWS_SESSION 在 os.environ 中，
                # 否则 _write_subconscious_mdc 会退化为直接写 subconscious.mdc（无分片+无重定向）
                if session_id and not os.environ.get("DWS_SESSION"):
                    os.environ["DWS_SESSION"] = session_id
                _sub_pack["injected_to"] = inject_to_cursor_rules(
                    _sub_pack["compressed"],
                    cache_hit=bool(_sub_pack.get("cache_hit")),
                    model_gate=_route_model_gate,
                    mirrors=_sub_pack.get("mirrors") or {},
                    selected_mirror=_route_selected_mirror,
                    selected_mirror_source=_route_selected_mirror_source,
                    guardrail_capsule=_sub_pack.get("guardrail_capsule", ""),
                    fallback_to_plain=bool(_sub_pack.get("fallback_to_plain")),
                    fallback_reason=_route_fallback_reason,
                    perception=perception,
                    love_core_min=_sub_pack.get("love_core_min"),
                    subconscious_embodied_pack=_sub_pack.get("subconscious_embodied_pack"),
                    self_mirror_brief=_sub_pack.get("self_mirror_brief"),
                    dopamine_capsule=_sub_pack.get("dopamine_capsule"),
                    specialist_projection_brief=_sub_pack.get("specialist_projection_brief"),
                )
            result["subconscious_pack"] = {
                "signals": _sub_pack.get("signals_count", 0),
                "tokens": _sub_pack.get("tokens_est", 0),
                "injected": _sub_pack.get("injected_to", ""),
                "model_gate": _route_model_gate,
                "selected_mirror": _route_selected_mirror,
            }
        except Exception as _sub_err:
            logger.debug("subconscious_loader 装填失败: %s", _sub_err)
    # ── 跨会话上下文装填：32B 压缩 session-context.mdc 注入 Cursor rules ──
    if not _skip_heavy_route_injection:
        try:
            from scripts.agent.session_context_generator import (
                build_session_context,
                inject_to_cursor_rules as inject_session_context_rules,
            )

            _sess_ctx = build_session_context(max_tokens=800, use_32b=True)
            if _sess_ctx.get("ok") and _sess_ctx.get("compressed"):
                _sess_ctx["injected_to"] = inject_session_context_rules(_sess_ctx["compressed"])
                result["session_context_pack"] = {
                    "chunks": _sess_ctx.get("chunks_count", 0),
                    "tokens": _sess_ctx.get("tokens_est", 0),
                    "injected": _sess_ctx.get("injected_to", ""),
                    "used_32b": bool(_sess_ctx.get("used_32b")),
                }
        except Exception as _sess_err:
            logger.debug("session_context_generator 装填失败: %s", _sess_err)
    activation_entry["model_gate"] = dict(_route_model_gate or {})
    activation_entry["selected_mirror"] = _route_selected_mirror
    activation_entry["selected_mirror_source"] = _route_selected_mirror_source
    activation_entry["stability_fallback_reason"] = _route_fallback_reason
    activation_entry["task_shape"] = chain_decision.get("task_shape", "")
    activation_entry["chain_decision"] = dict(chain_decision)
    activation_entry["specialist_decision"] = dict(specialist_decision)
    activation_entry["long_chain_state"] = dict(long_chain_state)
    state["long_chain_state"] = dict(long_chain_state)
    state["last_chain_decision"] = dict(chain_decision)
    state["last_specialist_decision"] = dict(specialist_decision)
    write_state(state)
    ctx_health = {"needs_compress": False, "usage_pct": 0}
    _ctx_usage_pct = 0.0
    _tight_token_budget = False
    _ultra_tight_token_budget = False
    _high_order_guard = select_high_order_guard(state, effective_task_context)
    _should_apply_high_order = bool(isinstance(_high_order_guard, dict) and _high_order_guard.get("should_escalate"))
    _route_cognitive_packet = {}
    if rich_context:
        ctx_health = check_context_health()
        _ctx_usage_pct = float(ctx_health.get("usage_pct", 0) or 0)
        _tight_token_budget = bool(ctx_health.get("needs_compress")) or _ctx_usage_pct >= 60
        _ultra_tight_token_budget = _ctx_usage_pct >= 85
        if _tight_token_budget:
            result["token_pressure"] = {
                "usage_pct": _ctx_usage_pct,
                "mode": "ultra_tight" if _ultra_tight_token_budget else "tight",
                "actions": [
                    "prior_chain_context 限流",
                    "cognitive_context 降预算",
                    "关闭 rag_context 注入",
                ],
            }
    if rich_context and prior_context:

        def _compress_chain_entry(entry: dict) -> dict:
            """Compress prior chain entry: truncate findings/errors/next_suggestion to save tokens."""
            compressed = {
                k: v
                for k, v in entry.items()
                if k
                in ("agent_id", "agent_name", "status", "phase", "findings", "confidence", "errors", "next_suggestion")
            }
            if "findings" in compressed and isinstance(compressed["findings"], list):
                _findings_cap = 1 if _tight_token_budget else 3
                _findings_len = 40 if _tight_token_budget else 60
                compressed["findings"] = [str(f)[:_findings_len] for f in compressed["findings"][:_findings_cap]]
            if "errors" in compressed and isinstance(compressed["errors"], list):
                _errors_cap = 1 if _tight_token_budget else 2
                _errors_len = 60 if _tight_token_budget else 80
                compressed["errors"] = [str(e)[:_errors_len] for e in compressed["errors"][:_errors_cap]]
            if "next_suggestion" in compressed and isinstance(compressed["next_suggestion"], str):
                compressed["next_suggestion"] = compressed["next_suggestion"][: 40 if _tight_token_budget else 80]
            return compressed

        _prior_cap = 1 if _ultra_tight_token_budget else (2 if _tight_token_budget else len(prior_context))
        result["prior_chain_context"] = [_compress_chain_entry(e) for e in prior_context[:_prior_cap]]
        # ── 断链#6连通：前序上下文→执行指导 ──
        guidance = []
        _guidance_cap = 1 if _tight_token_budget else 3
        for entry in prior_context[:_guidance_cap]:
            if entry.get("status") == "failed":
                guidance.append(f"⚠ {entry.get('agent_name','?')}上轮失败，注意规避相同问题")
            if entry.get("errors"):
                err_raw = entry["errors"]
                _err_limit = 60 if _tight_token_budget else 100
                err_str = (
                    "; ".join(str(e) for e in err_raw)[:_err_limit]
                    if isinstance(err_raw, list)
                    else str(err_raw)[:_err_limit]
                )
                guidance.append(f"⚡ 上轮错误: {err_str}")
            if entry.get("next_suggestion"):
                guidance.append(f"📋 建议: {entry['next_suggestion']}")
        if guidance:
            result["context_guidance"] = guidance[:_guidance_cap]
    _route_mainline_packet = {}
    _route_return_closure = {}
    try:
        from scripts.agent.continuity_contract import build_task_context_contract
        from scripts.agent.governance_packet import build_mainline_packet

        _task_contract = build_task_context_contract(effective_task_context or state.get("task_context"))
        _route_mainline_packet = build_mainline_packet(
            trace_id=state.get("trace_id", ""),
            task_contract=_task_contract,
            long_chain_state=long_chain_state,
            governance_6d=result.get("governance_6d_context") or {},
            chain_decision=chain_decision,
            specialist_decision=specialist_decision,
        )
        if _route_mainline_packet:
            result["mainline_packet"] = _route_mainline_packet
            _ml_summary = str(_route_mainline_packet.get("summary", "") or "")
            if _ml_summary:
                result.setdefault("context_guidance", []).insert(0, f"🎯 {_ml_summary}")
        _route_return_closure = (
            build_return_closure_packet(
                agent_id=agent_id,
                activation_id=activation_entry.get("activation_id"),
                trace_id=state.get("trace_id", ""),
                routed_at=activation_entry.get("routed_at"),
                task_context=effective_task_context or state.get("task_context"),
                mainline_packet=_route_mainline_packet,
                status="pending",
            )
            or {}
        )
        if _route_return_closure:
            result["return_closure"] = _route_return_closure
            _closure_summary = summarize_return_closure(_route_return_closure)
            if _closure_summary:
                result.setdefault("context_guidance", []).append(f"↩ {_closure_summary}")
    except Exception as _mainline_err:
        logger.debug("mainline_packet(route) 构建失败: %s", _mainline_err)
    if activation_entry.get("activation_id") and (_route_mainline_packet or _route_return_closure):
        packets = state.setdefault("activation_packets", {})
        activation_packet = dict(packets.get(activation_entry.get("activation_id")) or {})
        activation_packet.update(
            {
                "agent_id": agent_id,
                "session_id": session_id,
                "trace_id": activation_entry.get("trace_id") or state.get("trace_id", ""),
                "activation_id": activation_entry.get("activation_id"),
            }
        )
        if activation_entry.get("governance_claimed"):
            activation_packet["governance_claimed"] = True
        if isinstance(activation_entry.get("governance_required_snapshot"), list) and activation_entry.get(
            "governance_required_snapshot"
        ):
            activation_packet["governance_required_snapshot"] = list(
                activation_entry.get("governance_required_snapshot")
            )
        if _route_mainline_packet:
            activation_entry["mainline_packet"] = dict(_route_mainline_packet)
            activation_packet["mainline_packet"] = dict(_route_mainline_packet)
        if _route_return_closure:
            activation_entry["return_closure"] = dict(_route_return_closure)
            activation_packet["return_closure"] = dict(_route_return_closure)
        if bridge_handoff_min_pack:
            activation_packet["handoff_min_pack"] = dict(bridge_handoff_min_pack)
        if isinstance(bridge_progress_pointer, str) and bridge_progress_pointer:
            activation_packet["progress_pointer"] = bridge_progress_pointer[:240]
        packets[activation_entry["activation_id"]] = {
            key: value for key, value in activation_packet.items() if value not in ("", [], {})
        }
        write_state(state)
    if isinstance(_high_order_guard, dict) and _high_order_guard:
        result["high_order_guard"] = dict(_high_order_guard)
    if agent.get("needs_recon_6d"):
        _route_cognitive_packet = _select_route_cognitive_packet(state, activation_entry)
        if not _packet_allows_route_injection(_route_cognitive_packet):
            _route_cognitive_packet = {}
        _legacy_injection = bool(_route_cognitive_packet) and not _should_apply_high_order and not _high_order_guard
        if _should_apply_high_order or _legacy_injection:
            governance_6d = _compress_governance_6d(_route_cognitive_packet.get("cognitive_activation_packet"))
            if _tight_token_budget and governance_6d:
                governance_6d = {
                    key: value for key, value in governance_6d.items() if key in {"surface", "anchor", "strategy"}
                }
            if governance_6d:
                result["governance_6d_context"] = governance_6d
                result.setdefault("context_guidance", []).append(
                    "🧭 6D治理: 先按 surface 锁范围，再抓 anchor，最后按 strategy 执行"
                )
            if _should_apply_high_order:
                _high_order_context = compress_high_order_context(
                    _route_cognitive_packet,
                    minimal=_tight_token_budget,
                )
                if _high_order_context:
                    result["high_order_context"] = _high_order_context
                    result.setdefault("context_guidance", []).append("🧠 高维触发: 先机制重判，再决定是否继续局部修补")
    # ── 侦察门禁：输出 recon_commands，专工必须先执行再动手 ──
    recon = agent.get("recon_commands")
    if recon:
        result["recon_commands"] = recon
        result["recon_gate"] = "⛔ 侦察门禁：先执行 recon_commands 再 Read/Grep 代码文件。跳过=违规。"
        result["token_guard"] = {
            "T1": ">200行文件禁止直接Read→用context_preprocessor.py --summarize或Read(offset,limit≤50)",
            "T2": "recon_commands≥3条→用Task(subagent_type=explore,model=fast)并行执行，Opus只读结论",
            "T3": "需读>3文件→Task(fast)批量预读+摘要",
        }
    if rich_context and manifest_ctx:
        result["manifest_context"] = manifest_ctx
    if rich_context and preflight_results:
        _pf_with_warnings = [p for p in preflight_results if p.get("warning")]
        if _pf_with_warnings:
            result["graph_preflight"] = sorted(
                _pf_with_warnings, key=lambda x: x.get("cross_module_imports", 0), reverse=True
            )[:3]
    if rich_context and graph_context:
        # graph_context 可能是 list（旧格式）或 dict（v2 洋葱图谱格式）
        if isinstance(graph_context, dict):
            result["graph_context"] = graph_context
            # ── 断点5: 辛势引擎 tension 注入 context_guidance ──
            tension_alerts = graph_context.get("tension_alerts") or []
            if tension_alerts:
                top_tension = tension_alerts[0]
                _t_label = top_tension.get("label", "")[:40]
                _t_val = top_tension.get("tension", 0)
                result.setdefault("context_guidance", []).append(
                    f"⚡ 辛势预警: [{_t_label}] tension={_t_val:.1f} — 该区域冲突度高，先评估影响面再修改"
                )
            onion_nodes = graph_context.get("onion_nodes") or []
            if onion_nodes:
                _on_summary = "; ".join(
                    f"{n.get('label', '')[:30]}" for n in onion_nodes[:3]
                )
                result.setdefault("context_guidance", []).append(
                    f"🕸 洋葱图谱命中 {len(onion_nodes)} 节点: {_on_summary}"
                )
        else:
            result["graph_context"] = graph_context[:3]
    if route_warnings:
        result["route_warnings"] = route_warnings
    if bridge_context:
        result["bridge_context"] = bridge_context
        progress_card = (
            bridge_context.get("progress_card") if isinstance(bridge_context.get("progress_card"), dict) else {}
        )
        handoff_min_pack = (
            bridge_context.get("handoff_min_pack") if isinstance(bridge_context.get("handoff_min_pack"), dict) else {}
        )
        bridge_guidance = []
        if progress_card.get("goal"):
            bridge_guidance.append(f"🧩 续接目标: {str(progress_card['goal'])[:120]}")
        done = progress_card.get("done")
        if isinstance(done, list) and done:
            guidance = _format_guidance_list("✅ 已完成: ", done)
            if guidance:
                bridge_guidance.append(guidance)
        return_signal_summary = handoff_min_pack.get("return_signal_summary")
        if isinstance(return_signal_summary, str) and return_signal_summary:
            bridge_guidance.append(f"↩ 上轮收尾: {return_signal_summary[:120]}")
        handoff_reason = handoff_min_pack.get("handoff_reason")
        if isinstance(handoff_reason, str) and handoff_reason:
            bridge_guidance.append(f"🤝 上轮交接: {handoff_reason[:120]}")
        if progress_card.get("next_recommendation"):
            bridge_guidance.append(f"📋 上轮建议: {str(progress_card['next_recommendation'])[:120]}")
        next_specialist_hint = progress_card.get("next_specialist_hint")
        if isinstance(next_specialist_hint, str) and next_specialist_hint:
            bridge_guidance.append(f"🎯 显式下一跳: {next_specialist_hint[:120]}")
        verify_targets = progress_card.get("verify_targets")
        if isinstance(verify_targets, list) and verify_targets:
            guidance = _format_guidance_list("🧪 验证目标: ", verify_targets)
            if guidance:
                bridge_guidance.append(guidance)
        risks = progress_card.get("risks")
        if isinstance(risks, list) and risks:
            guidance = _format_guidance_list("⚠ 未决风险: ", risks)
            if guidance:
                bridge_guidance.append(guidance)
        open_questions = handoff_min_pack.get("open_questions")
        if isinstance(open_questions, list) and open_questions:
            guidance = _format_guidance_list("❓ 待解问题: ", open_questions)
            if guidance:
                bridge_guidance.append(guidance)
        if not isinstance(next_specialist_hint, str) or not next_specialist_hint:
            next_specialist_hint = handoff_min_pack.get("next_specialist_hint")
            if isinstance(next_specialist_hint, str) and next_specialist_hint:
                bridge_guidance.append(f"🎯 显式下一跳: {next_specialist_hint[:120]}")
        if bridge_guidance:
            result.setdefault("context_guidance", []).extend(bridge_guidance[:5])
    if agent_pitfall_hints:
        result["pitfall_hints"] = agent_pitfall_hints[:3]
    if pitfall_warnings:
        result["pitfall_warnings"] = pitfall_warnings[:5]
    result["workspace_policy"] = {
        "required": workspace_guard.get("required", True),
        "reason": workspace_guard.get("reason", "default"),
    }
    if effective_task_context:
        result["task_context"] = effective_task_context
    chain_rem = state.get("chain_remaining")
    if chain_rem:
        result["chain_remaining"] = chain_rem
        result["chain_info"] = f"编排队列：完成后建议由硅炁 route → {' → '.join(chain_rem)}"
    if force_returned:
        result["force_returned"] = force_returned
        result["force_returned_name"] = AGENT_REGISTRY.get(force_returned, {}).get("name", force_returned)
        result["force_returned_activation_id"] = my_prev.get("activation_id") if my_prev else None
    # 并行信息
    if parallel:
        all_active = _get_active_agents(state)
        result["parallel_mode"] = True
        result["active_agents"] = [a["id"] for a in all_active]
        result["active_activation_ids"] = [a.get("activation_id") for a in all_active]
        result["parallel_slots"] = f"{len(all_active)}/{MAX_PARALLEL_AGENTS}"
    # 上下文健康度检查（漏斗压缩器）
    if rich_context and ctx_health["needs_compress"]:
        compress_result = compress_session_memory()
        result["context_health"] = {
            "warning": f"⚠ 上下文占用 {ctx_health['usage_pct']}%，已自动压缩",
            "compress_result": compress_result,
        }
    # ── W3: cognitive_map → route 认知注入（硬帽 200 tokens） ──
    if rich_context:
        try:
            from scripts.agent.cognitive_map import build_module_brief, build_global_brief
            import time as _time

            modules = AGENT_MODULE_MAP.get(agent_id)
            if modules:
                briefs = []
                for mod in modules[:2]:
                    _mod_cache = BASE_DIR / "data" / "context_cache" / f"module_{mod.replace('/', '_')}_brief.json"
                    cached = None
                    if _mod_cache.exists():
                        if _time.time() - _mod_cache.stat().st_mtime < 600:
                            cached = json.loads(_mod_cache.read_text(encoding="utf-8"))
                    if not cached:
                        cached = build_module_brief(mod)
                        _mod_cache.parent.mkdir(parents=True, exist_ok=True)
                        _mod_cache.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
                    briefs.append(cached)
                result["cognitive_context"] = briefs
            else:
                result["cognitive_context"] = build_global_brief()
            _cognitive_budget = 80 if _ultra_tight_token_budget else (120 if _tight_token_budget else 200)
            result["cognitive_context"] = _truncate_to_budget(
                {"data": result["cognitive_context"]}, _cognitive_budget
            ).get("data", {})
            if result.get("cognitive_context"):
                try:
                    from scripts.agent.thinking_breadcrumb import drop_breadcrumb

                    drop_breadcrumb("cognitive_map", "route_injected", {"agent_id": agent_id})
                except Exception:
                    pass
        except Exception:
            pass
    # VEC-09: RAG 上下文注入 — 用任务描述做语义搜索，注入 top-3 相关代码块
    _rag_query = context or ""
    if rich_context and _rag_query and not _tight_token_budget:
        try:
            from scripts.search.universal_vectorizer import UniversalVectorizer

            rag_hits = []
            for _domain in ["code", "docs"]:
                _v = UniversalVectorizer(_domain)
                _data = _v._load_vectors()
                if _data.get("blocks"):
                    _vr = _v._vector_search(_rag_query[:200], _data["blocks"], top_k=2)
                    if not _vr:
                        _vr = _v._text_search(_rag_query[:200], _data["blocks"], top_k=2)
                    for _h in _vr:
                        rag_hits.append(
                            {
                                "domain": _domain,
                                "file": _h.get("file", ""),
                                "signature": _h.get("signature", ""),
                                "summary": (_h.get("summary") or "")[:150],
                            }
                        )
            if rag_hits:
                result["rag_context"] = rag_hits[:5]
        except Exception:
            pass

    # R6: 画布相关专工自动推送节点上下文
    node_ctx = _build_node_context(agent_id, task_hint=context or "")
    if node_ctx:
        result["node_context"] = node_ctx

    # COST-HINT: 搭便车注入成本提醒（~50 tok，pitfall-36/37）
    if recon and len(recon) >= 2:
        result["cost_hint"] = "⚡ 本轮含多步Shell/Read → 打包委派Task(fast)，Opus只做决策和核心改造"

    try:
        from scripts.agent.governance_packet import build_execution_stability_packet

        _route_exec_packet = build_execution_stability_packet(
            trace_id=state["trace_id"],
            session_id=session_id,
            activation_id=activation_entry.get("activation_id", "") or "",
            phase="route",
            state_snapshot=state,
            perception=perception,
            model_gate=_route_model_gate,
            selected_mirror=_route_selected_mirror,
            selected_mirror_source=_route_selected_mirror_source,
            fallback_reason=_route_fallback_reason,
            subconscious_loaded=bool(result.get("subconscious_pack")),
            session_context_loaded=bool(result.get("session_context_pack")),
            kg_hits_loaded=bool(result.get("graph_context") or result.get("rag_context")),
            validation_status="pending",
            has_return_hooks=False,
            chain_decision=chain_decision,
            specialist_decision=specialist_decision,
        )
        result["execution_stability_packet"] = _route_exec_packet.to_summary_dict()
        _route_emotion = dict(_route_exec_packet.embodied or {})
        activation_entry["emotion_subject_id"] = str(_route_emotion.get("emotion_subject_id") or "")
        if isinstance(_route_emotion.get("emotion_bias"), dict) and _route_emotion.get("emotion_bias"):
            activation_entry["emotion_bias_packet"] = dict(_route_emotion.get("emotion_bias") or {})
        packets = state.setdefault("activation_packets", {})
        activation_packet = dict(packets.get(activation_entry.get("activation_id")) or {})
        activation_packet.update(
            {
                "agent_id": agent_id,
                "session_id": session_id,
                "trace_id": activation_entry.get("trace_id") or state.get("trace_id", ""),
                "activation_id": activation_entry.get("activation_id"),
                "selected_mirror": _route_selected_mirror,
                "selected_mirror_source": _route_selected_mirror_source,
                "model_gate": dict(_route_model_gate or {}),
                "emotion_subject_id": str(_route_emotion.get("emotion_subject_id") or ""),
                "emotion_state": dict(_route_emotion.get("emotion_state") or {}),
                "emotion_bias_packet": dict(_route_emotion.get("emotion_bias") or {}),
                "situational_activation": dict(_route_emotion.get("situational_activation") or {}),
                "emotion_policy": dict(_route_emotion.get("emotion_policy") or {}),
            }
        )
        if _route_mainline_packet:
            activation_entry["mainline_packet"] = dict(_route_mainline_packet)
            activation_packet["mainline_packet"] = dict(_route_mainline_packet)
        if _route_return_closure:
            activation_entry["return_closure"] = dict(_route_return_closure)
            activation_packet["return_closure"] = dict(_route_return_closure)
        if bridge_handoff_min_pack:
            activation_packet["handoff_min_pack"] = dict(bridge_handoff_min_pack)
        if isinstance(bridge_progress_pointer, str) and bridge_progress_pointer:
            activation_packet["progress_pointer"] = bridge_progress_pointer[:240]
        if isinstance(_high_order_guard, dict) and _high_order_guard:
            activation_entry["high_order_guard"] = dict(_high_order_guard)
            activation_packet["high_order_guard"] = dict(_high_order_guard)
        if _should_apply_high_order and isinstance(_route_cognitive_packet, dict) and _route_cognitive_packet:
            for key in (
                "cognitive_activation_packet",
                "decision_summary",
                "state_transition",
                "why_now",
                "source_ref",
                "ttl",
            ):
                value = _route_cognitive_packet.get(key)
                if value:
                    activation_packet[key] = value
        packets[activation_entry["activation_id"]] = {
            key: value for key, value in activation_packet.items() if value not in ("", [], {})
        }
        write_state(state)
    except Exception as _route_exec_err:
        logger.debug("execution_stability_packet(route) 构建失败: %s", _route_exec_err)

    # reflex_arc 开工触点：向 context_guidance 注入 think_tool suggest 引导（零 LLM 成本）
    # 只在有 task_context 且非超级紧缩预算时追加；不阻断主流程
    try:
        _reflex_task = (effective_task_context or state.get("task_context") or "").strip()
        if _reflex_task and len(_reflex_task) >= 20 and not _ultra_tight_token_budget:
            _problem_snippet = _reflex_task[:200].replace('"', "'")
            _reflex_hint = (
                f'💡 reflex_arc: python scripts/thinking/think_tool.py suggest --problem "{_problem_snippet}" --record'
            )
            result.setdefault("context_guidance", []).append(_reflex_hint)
    except Exception:
        pass

    return {
        "result": result,
        "state": state,
        "activation_entry": activation_entry,
        "route_model_gate": _route_model_gate,
        "route_selected_mirror": _route_selected_mirror,
        "route_selected_mirror_source": _route_selected_mirror_source,
        "route_fallback_reason": _route_fallback_reason,
    }
