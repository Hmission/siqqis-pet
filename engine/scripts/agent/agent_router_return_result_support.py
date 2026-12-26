"""Return result assembly helpers for agent router."""

from __future__ import annotations

import json

from scripts.agent.agent_router_command_helpers import (
    compress_high_order_context,
    select_high_order_guard,
    build_return_closure_packet,
    build_handoff_min_pack,
    resolve_return_validation_status,
    synthesize_context_gain_notes_for_chain_extra,
)
from scripts.agent.agent_router_stdout import emit_router_stdout
from scripts.agent.agent_router_sovereignty import mark_activation_terminal
from scripts.agent.return_memory_arbitration import build_memory_arbitration_extra
# A2: battle_perception_card 已改为函数内懒加载（避免模块级硬 import 链穿透到 scripts.search）

import logging
_ka_logger = logging.getLogger(__name__)

# ── Wave B1: D7 大王锚定捕获关键词 ──
_KING_DECISION_KEYWORDS = ["决定", "采用", "放弃", "选择", "最终方案", "确认"]


def _capture_king_anchor_from_return(
    effective_trace: dict,
    agent_id: str,
    session_id: str,
    status: str,
) -> None:
    """从 return 闭环的 conclusion/decisions 中检测大王决策关键词并写入 king_anchors。

    命中关键词 → write_king_anchor()；失败不阻断 return 主流程。
    """
    if status != "success":
        return

    conclusion = str(effective_trace.get("conclusion", "") or "")
    decisions = effective_trace.get("decisions", [])
    if isinstance(decisions, list):
        decision_texts = [str(d) for d in decisions if isinstance(d, str)]
    else:
        decision_texts = []

    combined = conclusion + " " + " ".join(decision_texts)
    if not combined.strip():
        return

    matched_keywords = [kw for kw in _KING_DECISION_KEYWORDS if kw in combined]
    if not matched_keywords:
        return

    try:
        from scripts.agent.king_anchor_utils import write_king_anchor

        anchor_text = conclusion[:200] if conclusion else (decision_texts[0][:200] if decision_texts else "大王决策")
        ctx_text = conclusion[:100] if conclusion else (decision_texts[0][:100] if decision_texts else "return_closure")

        write_king_anchor(
            anchor=anchor_text,
            context=f"return_closure:{ctx_text}",
            precedence=7,
            source="return_closure",
            agent_id=agent_id,
            session_id=session_id,
        )
        _ka_logger.info("D7 king_anchor captured: keywords=%s agent=%s", matched_keywords, agent_id)
    except Exception as e:
        _ka_logger.debug("D7 king_anchor capture failed (non-blocking): %s", e)


def _bind_return_support():
    from scripts.agent import agent_router_return_support as return_support

    return_support._bind_commands()
    g = globals()
    for name in dir(return_support):
        if name.startswith("__"):
            continue
        g[name] = getattr(return_support, name)
    return return_support


def _is_risk_level_token(value: object) -> bool:
    if not isinstance(value, str):
        return False
    return value.strip().lower() in {"low", "medium", "high", "critical", "warning", "info"}


def _extract_return_scope_paths(target_entry: dict | None, activation_packet: dict | None) -> tuple[list[str], str]:
    """Resolve the path boundary used by task validation during return."""
    auto_claim = {}
    if isinstance(target_entry, dict):
        auto_claim = dict(target_entry.get("auto_claim") or {})
    if not auto_claim and isinstance(activation_packet, dict):
        auto_claim = dict(activation_packet.get("auto_claim") or {})
    paths = [str(path).replace("\\", "/") for path in auto_claim.get("paths", []) if str(path or "").strip()]
    if paths:
        return paths, str(auto_claim.get("source") or "claimed_paths")
    return [], "unscoped"


def _build_repo_hygiene_packet(
    *,
    raw_changed_files: list[str],
    scoped_changed_files: list[str],
    scope_paths: list[str],
    scope_mode: str,
) -> dict:
    raw_count = len(raw_changed_files or [])
    scoped_count = len(scoped_changed_files or [])
    ignored_count = max(raw_count - scoped_count, 0)
    status = "warn" if ignored_count > 0 else "pass"
    if scope_mode == "unscoped":
        status = "warn" if raw_count > 0 else "pass"
    return {
        "packet_type": "repo_hygiene",
        "status": status,
        "scope_mode": "claimed_paths" if scope_paths else "unscoped",
        "scope_source": scope_mode,
        "scope_paths": scope_paths[:20],
        "unscoped_changed_file_count": raw_count,
        "scoped_changed_file_count": scoped_count,
        "ignored_by_task_validation": ignored_count,
        "reason": "outside_claim_paths" if ignored_count else "",
    }


def _build_battle_perception_return_packet() -> dict:
    """Build a compact, non-blocking battle perception summary for return output."""
    try:
        from scripts.governance.battle_perception_card import build_battle_perception_card
        card = build_battle_perception_card()
        perception = card.get("perception") if isinstance(card.get("perception"), dict) else {}
        signals = [item for item in (card.get("signals") or []) if isinstance(item, dict)]
        attention_signals = [item for item in signals if str(item.get("status") or "") in {"warn", "fail", "missing"}]
        next_actions = card.get("next_actions") if isinstance(card.get("next_actions"), list) else []
        return {
            "schema": "siqqis_core_battle_perception_return_summary.v1",
            "source_schema": card.get("schema", "siqqis_core_battle_perception_card.v1"),
            "status": "ok",
            "blocking": False,
            "score": perception.get("score", 0.0),
            "grade": perception.get("grade", ""),
            "summary": perception.get("summary", ""),
            "next_action": str(next_actions[0])[:160] if next_actions else "",
            "warn_signal_count": len(attention_signals),
            "signals": [
                {
                    "id": str(item.get("id") or "")[:80],
                    "status": str(item.get("status") or "")[:24],
                    "label": str(item.get("label") or "")[:80],
                }
                for item in attention_signals[:6]
            ],
        }
    except Exception as exc:
        return {
            "schema": "siqqis_core_battle_perception_return_summary.v1",
            "source_schema": "siqqis_core_battle_perception_card.v1",
            "status": "degraded",
            "blocking": False,
            "summary": "战斗感知卡读取失败",
            "next_action": "检查 battle_perception_card 聚合链路",
            "degraded_reason": f"{type(exc).__name__}:{str(exc)[:120]}",
            "warn_signal_count": 0,
            "signals": [],
        }


def _build_progress_card(
    *,
    state: dict,
    trace: dict | None,
    trace_id: str,
    phase: str,
    updated_at: str,
    next_agent: str | None = None,
) -> dict | None:
    trace = trace if isinstance(trace, dict) else {}
    goal = trace.get("goal") if isinstance(trace.get("goal"), str) else state.get("task_context")
    done: list[str] = []
    raw_done = trace.get("done")
    if isinstance(raw_done, list):
        done.extend(item[:200] for item in raw_done if isinstance(item, str) and item)
    for key in ("summary", "conclusion"):
        value = trace.get(key)
        if isinstance(value, str) and value and value[:200] not in done:
            done.append(value[:200])

    risks: list[str] = []
    raw_risks = trace.get("risks")
    if isinstance(raw_risks, list):
        risks.extend(
            item[:200] for item in raw_risks if isinstance(item, str) and item and not _is_risk_level_token(item)
        )
    risk = trace.get("risk")
    if isinstance(risk, str) and risk and not _is_risk_level_token(risk) and risk[:200] not in risks:
        risks.append(risk[:200])

    verify_targets: list[str] = []
    raw_verify = trace.get("verify_targets")
    if isinstance(raw_verify, list):
        verify_targets.extend(item[:200] for item in raw_verify if isinstance(item, str) and item)
    elif isinstance(raw_verify, str) and raw_verify:
        verify_targets.append(raw_verify[:200])

    raw_validators = trace.get("validators")
    if isinstance(raw_validators, list):
        for item in raw_validators:
            if isinstance(item, str) and item and item[:200] not in verify_targets:
                verify_targets.append(item[:200])

    next_recommendation = (
        trace.get("next_recommendation") or trace.get("next_suggestion") or trace.get("next_hint") or ""
    )
    next_specialist_hint = trace.get("next_specialist_hint") or trace.get("next_agent") or ""
    next_specialist_source = ""
    if isinstance(trace.get("next_specialist_hint"), str) and trace.get("next_specialist_hint"):
        next_specialist_source = "trace_hint"
    elif isinstance(trace.get("next_agent"), str) and trace.get("next_agent"):
        next_specialist_source = "trace_next_agent"
    source_ref = trace.get("source_ref") if isinstance(trace.get("source_ref"), str) else f"trace:{trace_id}"

    card = {
        "_type": "progress_card",
        "goal": goal[:240] if isinstance(goal, str) and goal else "",
        "done": done,
        "risks": risks,
        "next_recommendation": (
            next_recommendation[:200] if isinstance(next_recommendation, str) and next_recommendation else ""
        ),
        "next_specialist_hint": (
            next_specialist_hint[:80] if isinstance(next_specialist_hint, str) and next_specialist_hint else ""
        ),
        "next_specialist_source": (
            next_specialist_source[:40] if isinstance(next_specialist_source, str) and next_specialist_source else ""
        ),
        "verify_targets": verify_targets,
        "phase": phase,
        "trace_id": trace_id,
        "updated_at": updated_at,
        "source_ref": source_ref[:240] if isinstance(source_ref, str) and source_ref else "",
    }
    if not any(
        card.get(key)
        for key in ("goal", "done", "risks", "next_recommendation", "next_specialist_hint", "verify_targets")
    ):
        return None
    return {key: value for key, value in card.items() if value not in ("", [], {})}


def _persist_progress_card(progress_card: dict, *, session_id: str, trace_id: str) -> str | None:
    try:
        path = get_session_detail_path("progress_card", session_id=session_id, trace_id=trace_id)
        path.write_text(json.dumps(progress_card, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            return str(path.relative_to(BASE_DIR))
        except Exception:
            return str(path)
    except Exception:
        return None


def _resolve_return_next_agent(
    *,
    agent_id: str,
    state: dict,
    target_entry: dict | None,
    trace: dict | None,
    status: str,
) -> str | None:
    if status != "success":
        return None

    trace = trace if isinstance(trace, dict) else {}
    target_entry = target_entry if isinstance(target_entry, dict) else {}
    activation_id = str(target_entry.get("activation_id") or "")
    activation_packet = {}
    if activation_id:
        activation_packet = dict((state.get("activation_packets") or {}).get(activation_id) or {})
    handoff_min_pack = activation_packet.get("handoff_min_pack")
    if not isinstance(handoff_min_pack, dict):
        handoff_min_pack = {}

    candidates = [
        trace.get("next_specialist_hint"),
        trace.get("next_agent"),
        (
            (target_entry.get("specialist_decision") or {}).get("recommended_next")
            if isinstance(target_entry.get("specialist_decision"), dict)
            else ""
        ),
        activation_packet.get("next_specialist_hint"),
        handoff_min_pack.get("next_specialist_hint"),
        (
            (state.get("last_specialist_decision") or {}).get("recommended_next")
            if isinstance(state.get("last_specialist_decision"), dict)
            else ""
        ),
    ]
    for candidate in candidates:
        if isinstance(candidate, str) and candidate and candidate != agent_id and candidate in AGENT_REGISTRY:
            return candidate

    chain_remaining = state.get("chain_remaining", [])
    if isinstance(chain_remaining, list) and chain_remaining:
        candidate = chain_remaining.pop(0)
        if isinstance(candidate, str) and candidate and candidate != agent_id and candidate in AGENT_REGISTRY:
            return candidate
    return None


def _persist_return_learning_evidence(
    *,
    status: str,
    trace: dict | None,
    changed_files: list[str] | None,
    trace_id: str,
    session_id: str,
    activation_id: str,
) -> dict:
    """Persist calibrated confidence and verified growth without hiding failures."""
    payload = {
        "status": status,
        "trace": trace if isinstance(trace, dict) else {},
        "changed_files": list(changed_files or []),
        "trace_id": str(trace_id or ""),
        "session_id": str(session_id or ""),
        "activation_id": str(activation_id or ""),
    }
    results: dict[str, dict] = {}
    writers = []
    try:
        from scripts.agent.agent_confidence_loop import update_confidence_after_return

        writers.append(("confidence_calibration", update_confidence_after_return))
    except Exception as exc:
        results["confidence_calibration"] = {"ok": False, "error": f"import:{type(exc).__name__}: {exc}"}
    try:
        from scripts.agent.verified_growth import record_verified_growth_after_return

        writers.append(("verified_growth", record_verified_growth_after_return))
    except Exception as exc:
        results["verified_growth"] = {"ok": False, "error": f"import:{type(exc).__name__}: {exc}"}

    for component, writer in writers:
        try:
            value = writer(**payload)
            results[component] = {"ok": True, "result": value}
        except Exception as exc:
            results[component] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    for component, result in results.items():
        if result.get("ok"):
            continue
        _ka_logger.warning(
            "return learning persistence failed: component=%s trace_id=%s activation_id=%s error=%s",
            component,
            payload["trace_id"],
            payload["activation_id"],
            result.get("error"),
        )
        try:
            append_log(
                {
                    "event": "return_learning_persist_failed",
                    "component": component,
                    "trace_id": payload["trace_id"],
                    "session_id": payload["session_id"],
                    "activation_id": payload["activation_id"],
                    "error": result.get("error"),
                    "timestamp": now(),
                }
            )
        except Exception as log_exc:
            _ka_logger.error("return learning failure audit could not be written: %s", log_exc)
    return results


def _fast_validation_status(status: str, trace: dict | None) -> str:
    """fast 路径的验收态：**只认调用方实跑的 checks 证据，无证据不宣称 passed**。

    fast 跳过前台校验钩子，若直接调 resolve_return_validation_status(status, None)
    会因「无错误信号」返回 passed —— 那是把「没验」说成「验过」，属假绿。
    故：trace.checks 缺失/空 → 返回 ""（未知，收口契约保持 open）；
    有 checks 则逐条按 rc == expected_rc 判（缺 expected_rc 视为 0），任一不符即 failed。
    """
    checks = (trace or {}).get("checks")
    if not isinstance(checks, list) or not checks:
        return ""
    for c in checks:
        if not isinstance(c, dict):
            return "failed"
        try:
            rc = int(c.get("rc"))
            expected = int(c.get("expected_rc", 0))
        except (TypeError, ValueError):
            return "failed"
        if rc != expected:
            return "failed"
    return resolve_return_validation_status(status, None)


def _finalize_return_result_fast(
    *,
    status: str,
    agent_id: str,
    state: dict,
    session_id: str,
    session_scope: dict,
    target_entry: dict | None,
    routed_at: str | None,
    duration: float | None,
    host_id: str | None,
    control_mode: str | None,
    transition_reason: str | None,
    fallback_level: str,
    verbose: bool,
    trace: dict | None = None,
    changed_files: list[str] | None = None,
) -> None:
    """快速回归路径：仅核心状态变更，跳过 git扫描/图谱/钩子/记忆总线等所有重操作。
    用于 MCP agent_return 场景，确保 <5s 返回。

    2026-09-06（ADR-0376 L15）：本路径以前**不写 chain_logs**，而母仓 return 默认就是 fast
    → 实测 `data/chain_logs/*.jsonl` 里只有 routed 条目、没有 return 条目，进化输入链
    （边界信号 / decisions / 短记忆投影）在默认路径上整段冻结。现补一条轻量链日志
    （不做 git 扫描·不带重字段），失败只记 warning 不影响回归。"""
    _bind_return_support()

    # ── 标记 terminal ──
    mark_activation_terminal(
        state,
        entry=target_entry,
        session_id=session_id,
        status=f"returned:{status}",
        command="return",
        timestamp=now(),
    )

    # ── 移除活跃 agent ──
    _remove_active_agent_by_activation(state, target_entry.get("activation_id") if target_entry else None)
    remaining_active = _get_active_agents(state)

    # ── 历史记录 ──
    agent_name = AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id)
    history_entry = {
        "agent": agent_id,
        "activation_id": target_entry.get("activation_id") if target_entry else None,
        "agent_name": agent_name,
        "routed_at": routed_at,
        "returned_at": now(),
        "duration_seconds": round(duration, 1) if duration else None,
    }
    history = state.get("history", [])
    history = [h for h in history if h.get("agent") in AGENT_REGISTRY]
    history.append(history_entry)
    if len(history) > 50:
        history = history[-50:]
    state["history"] = history

    # ── 并行感知：更新 focus fields ──
    # 决策快照必须在 pop 之前取：下面无活跃 agent 时会清掉这两个键，
    # 而长链收口契约要用它们做输入（取晚了就等于喂空决策，链形态会被抹平）。
    _chain_decision_snapshot = dict(state.get("last_chain_decision") or {})
    _specialist_decision_snapshot = dict(state.get("last_specialist_decision") or {})
    if remaining_active:
        _sync_legacy_focus_fields(state, session_id)
    else:
        _sync_legacy_focus_fields(state, session_id)
        state.pop("last_chain_decision", None)
        state.pop("last_specialist_decision", None)
    state.pop("chain_remaining", None)

    # ── 控制面过渡 ──
    return_host = _normalize_host_id(host_id, source="task")
    host_transition = _record_host_transition(
        state,
        to_host=return_host,
        session_id=session_id,
        source="task",
        reason=transition_reason or ("return_failed" if status == "failed" else "return"),
        control_mode=control_mode or ("parallel" if remaining_active else "exclusive"),
        fallback_level=fallback_level,
        fallback_pending=(status != "success"),
    )

    # ── 长链收口契约推进（2026-11-23 修）──
    # 病灶：本快路径原先完全不碰 long_chain_state，而母仓 return 默认就是 fast
    # ⇒ 该字段永远停在 route 时刻快照（current_phase=route / closure_contract.return_status=""），
    # gate 恒报「收尾:pending」，night_watch 的 done_if(closure_contract.done=true) 永远等不到翻面；
    # 且 fast 已消耗 activation，随后完整 return 成空操作，该长链再也无法补收口。
    # 修法：复用**完整路径同一个构建器**（禁另造收口逻辑），纯 dict 计算不引入重操作，保 <5s。
    state["long_chain_state"] = dict(_build_long_chain_state(
        state=state,
        session_id=session_id,
        phase="return",
        trace_id=str((target_entry or {}).get("trace_id") or state.get("trace_id") or ""),
        activation_id=str((target_entry or {}).get("activation_id") or ""),
        task_context=state.get("task_context"),
        chain_decision=_chain_decision_snapshot,
        specialist_decision=_specialist_decision_snapshot,
        next_action={"tool": ""},
        return_status=status,
        validation_status=_fast_validation_status(status, trace),
        next_agent="",
    ))

    write_state(state)

    # ── 日志 ──
    trace_id_val = (target_entry or {}).get("trace_id") or state.get("trace_id", "unknown")
    log_entry = {
        "event": "return",
        "agent": agent_id,
        "agent_self": AGENT_REGISTRY.get(agent_id, {}).get("self", ""),
        "activation_id": target_entry.get("activation_id") if target_entry else None,
        "status": status,
        "source": "task",
        "duration_seconds": round(duration, 1) if duration else None,
        "timestamp": now(),
        "trace_id": trace_id_val,
        "fast_return": True,
    }
    append_log(log_entry)

    # ── 轻量链日志（与完整路径同一个写入函数，仅字段集不同）──
    _tr = trace if isinstance(trace, dict) else {}
    learning_results = _persist_return_learning_evidence(
        status=status,
        trace=_tr,
        changed_files=changed_files,
        trace_id=str(trace_id_val or ""),
        session_id=str(session_id or ""),
        activation_id=str((target_entry or {}).get("activation_id") or ""),
    )
    try:
        # 增益注记必须与完整路径同源同构（同一合成器），否则 fast 常用收口永远写不出 extra：
        # 2026-11-24 实测 data/chain_logs 226 行 context_gain_notes 命中 0，根因即本调用缺 extra。
        _fast_extra: dict = {}
        _cgn = synthesize_context_gain_notes_for_chain_extra(
            _tr, changed_files=changed_files, state=state
        )
        if _cgn is not None:
            _fast_extra["context_gain_notes"] = _cgn
        _chain_log_write(
            trace_id=trace_id_val,
            agent_id=agent_id,
            agent_name=agent_name,
            status=status,
            duration_seconds=duration,
            phase=_tr.get("phase"),
            decisions=_tr.get("decisions"),
            confidence=_tr.get("confidence"),
            errors=_tr.get("errors"),
            next_suggestion=_tr.get("next_suggestion"),
            summary=(str(_tr.get("summary") or ""))[:40] or None,
            conclusion=(str(_tr.get("conclusion") or ""))[:60] or None,
            session_id=session_id,
            activation_id=target_entry.get("activation_id") if target_entry else None,
            parent_activation_id=target_entry.get("parent_activation_id") if target_entry else None,
            # 仓维度不能缺：session_scope 已在参数里，取三个字符串不走 git 扫描，
            # 不算本路径要跳的「重字段」（2026-09-06 ADR-0377 W3 实测：fast return 写的链行
            # 不带 worktree → chain_logs 353 行里 30 行无法按仓归因，属「没记」而非「不属本仓」）。
            git_branch=session_scope.get("git_branch"),
            git_worktree_root=session_scope.get("git_worktree_root"),
            git_worktree_name=session_scope.get("git_worktree_name"),
            extra=_fast_extra or None,
        )
    except Exception as _cl_err:  # 链日志不能阻断回归
        logger.warning("fast return 链日志写入失败（观测面会缺一条）: %s", _cl_err)

    # ── 系统状态 ──
    status_emoji = {"success": "✓", "failed": "✗", "partial": "⚠"}.get(status, "?")
    duration_str = f"{round(duration, 1)}s" if duration else "?"
    update_system_state(agent_name, f"{agent_name} {status_emoji} ({duration_str})")

    # ── deferred 观测链（kernel_events W2 / love / debug_track / cursor / gov-health …）──
    # fast 的设计意图是跳过同步重操作保 <5s；deferred hooks 本就在后台子进程异步执行，
    # 不受 fast 影响——旧版 fast 整条不 spawn 导致母仓（return 默认 fast）观测面冻结：
    # governance/kernel_events.jsonl 停更、mind-vitals 永驻 synthetic（2026-09-05 观测面验尸 D 案）。
    try:
        # ADR-0383 C5：deferred ctx 必须携带**真实** trace / duration。
        # 旧实现在此处喂 {"summary": ""} 且根本没有 duration 键 → thinking_chain_audit 的
        # D2 恒 0.3、D6 恒 0.7、duration_s 恒 0（实测 120 次审计一字不差，即使本轮
        # return 传全 --phase/--confidence/--decision/--trace-file 且 duration=236.1s 也不变）。
        # 与完整路径 finalize_return_result 的 _deferred_ctx 保持同源同字段。
        spawn_deferred_hooks({
            "agent_id": agent_id,
            "status": status,
            "source": "task",
            "session_id": session_id,
            "activation_id": (target_entry or {}).get("activation_id"),
            "trace_id": trace_id_val,
            "trace": _tr,
            "duration": duration or 0,
            "feedback": str(_tr.get("feedback") or ""),
            "next_suggestion": str(_tr.get("next_suggestion") or ""),
            "blocking_results": {},
            "has_governance": False,
            "fast_return": True,
        })
    except Exception:
        pass

    # ── 输出 ──
    _dur_str = f" ({round(duration, 1)}s)" if duration else ""
    _status_icon = {"success": "✓", "failed": "✗", "partial": "⚠"}.get(status, "?")
    result = {
        "ok": True,
        "action": "return",
        "trace_id": trace_id_val,
        "returned_from": agent_id,
        "returned_activation_id": target_entry.get("activation_id") if target_entry else None,
        "returned_from_name": agent_name,
        "status": status,
        "source": "task",
        "duration_seconds": round(duration, 1) if duration else None,
        "has_governance": False,
        "skip_governance": True,
        "_display": f"🏔 {agent_name}回归硅炁 {_status_icon}{_dur_str} [fast]",
        "fast_return": True,
        "return_learning": learning_results,
    }
    result.update(_build_control_plane_snapshot(state, session_id))
    result["host_transition"] = host_transition
    if remaining_active:
        result["parallel_remaining"] = [a["id"] for a in remaining_active]
        result["parallel_slots"] = f"{len(remaining_active)}/{MAX_PARALLEL_AGENTS}"

    emit_router_stdout("return", result, verbose=verbose, indent=2)


def finalize_return_result(return_ctx: dict) -> None:
    _bind_return_support()
    status = return_ctx["status"]
    source = return_ctx["source"]
    trace = return_ctx["trace"]
    agent_id = return_ctx["agent_id"]
    state = return_ctx["state"]
    session_id = return_ctx["session_id"]
    session_scope = return_ctx["session_scope"]
    target_entry = return_ctx["target_entry"]
    routed_at = return_ctx["routed_at"]
    duration = return_ctx["duration"]
    host_id = return_ctx["host_id"]
    control_mode = return_ctx["control_mode"]
    transition_reason = return_ctx["transition_reason"]
    fallback_level = return_ctx["fallback_level"]
    verbose = bool(return_ctx.get("verbose", False))
    fast = bool(return_ctx.get("fast", False))

    # ── FAST PATH: 仅核心状态变更，跳过所有重分析操作（git扫描/图谱/钩子/记忆总线等）──
    if fast:
        _finalize_return_result_fast(
            status=status,
            agent_id=agent_id,
            state=state,
            session_id=session_id,
            session_scope=session_scope,
            target_entry=target_entry,
            routed_at=routed_at,
            duration=duration,
            host_id=host_id,
            control_mode=control_mode,
            transition_reason=transition_reason,
            fallback_level=fallback_level,
            verbose=verbose,
            trace=trace,
            changed_files=list(return_ctx.get("changed_files") or []),
        )
        return

    # ── 变更扫描 + 治理提示 ──
    # P0 fix: 治理 return 或治理智能体 return 时，跳过扫描防止治理循环
    _state_pre = read_state()
    _pending_pre = _state_pre.get("governance_pending")
    _activation_id = str((target_entry or {}).get("activation_id") or "")
    _target_activation_packet = (
        dict((_state_pre.get("activation_packets") or {}).get(_activation_id) or {}) if _activation_id else {}
    )
    _claimed_governance_route = bool(
        (target_entry or {}).get("governance_claimed") or _target_activation_packet.get("governance_claimed")
    )
    _is_governance_agent = (
        _pending_pre and isinstance(_pending_pre.get("required"), list) and agent_id in _pending_pre["required"]
    )
    if _is_governance_agent or _claimed_governance_route:
        source = "governance"

    _auto_claim_info = dict((target_entry or {}).get("auto_claim") or {})
    _return_scope_paths, _return_scope_source = _extract_return_scope_paths(
        target_entry if isinstance(target_entry, dict) else None,
        _target_activation_packet,
    )
    base_hash = state.get("git_head_at_route")
    if source == "governance":
        raw_changed_files = []
        changed_files = []
        governance_hints = generate_governance_hints([])
    else:
        raw_changed_files = scan_changed_files(base_hash)
        if _return_scope_paths:
            from scripts.agent.agent_router_governance import filter_changed_files_by_pathspecs

            changed_files = filter_changed_files_by_pathspecs(raw_changed_files, _return_scope_paths)
        else:
            changed_files = raw_changed_files
        governance_hints = generate_governance_hints(changed_files)
    repo_hygiene_packet = _build_repo_hygiene_packet(
        raw_changed_files=raw_changed_files,
        scoped_changed_files=changed_files,
        scope_paths=_return_scope_paths,
        scope_mode=_return_scope_source,
    )

    # ── 图谱影响扫描（保底机制：检测变更的跨模块影响）──
    impact_result = graph_impact_scan(changed_files)

    # ── 断链#7连通：图影响→治理触发 ──
    if impact_result and impact_result.get("cross_module_impact", 0) > 2:
        if governance_hints and "auto" in governance_hints:
            governance_hints["auto"]["deep_governance"] = True
            governance_hints["auto"]["deep_reason"] = f"跨模块影响({impact_result['cross_module_impact']}个模块)"

    # ── 三层风险评估（零 LLM token，纯规则引擎）──
    risk_result = assess_risk(agent_id, "return", target_files=changed_files)
    cognitive_packet = _extract_cognitive_packet(trace if isinstance(trace, dict) else None)

    # 记录历史
    history_entry = {
        "agent": agent_id,
        "activation_id": target_entry.get("activation_id") if target_entry else None,
        "agent_name": AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id),
        "routed_at": routed_at,
        "returned_at": now(),
        "duration_seconds": round(duration, 1) if duration else None,
    }
    if cognitive_packet:
        history_entry["cognitive_packet"] = cognitive_packet
    if trace:
        history_entry["execution_trace"] = trace

    history = state.get("history", [])
    history = [h for h in history if h.get("agent") in AGENT_REGISTRY]
    history.append(history_entry)
    if len(history) > 50:
        history = history[-50:]

    # ── 路由后验：检查 task_context 是否匹配当前智能体关键词 ──
    routing_mismatch = None
    ctx = state.get("task_context", "")
    if ctx and agent_id in AGENT_REGISTRY:
        agent_kw = AGENT_REGISTRY[agent_id].get("keywords", [])
        if agent_kw and not any(kw.lower() in ctx.lower() for kw in agent_kw):
            for other_id, other_info in AGENT_REGISTRY.items():
                if other_id == agent_id:
                    continue
                if other_info.get("idle"):
                    continue
                other_kw = other_info.get("keywords", [])
                if any(kw.lower() in ctx.lower() for kw in other_kw):
                    routing_mismatch = {
                        "warning": "疑似误路由",
                        "current": agent_id,
                        "better_match": other_id,
                        "better_name": other_info["name"],
                    }
                    break

    # ── chain 续接检查 ──
    chain_remaining = state.get("chain_remaining", [])
    if not isinstance(chain_remaining, list):
        chain_remaining = []
        state["chain_remaining"] = chain_remaining
    next_agent = _resolve_return_next_agent(
        agent_id=agent_id,
        state=state,
        target_entry=target_entry,
        trace=trace if isinstance(trace, dict) else None,
        status=status,
    )

    trace_id_val = (target_entry or {}).get("trace_id") or state.get("trace_id", "unknown")
    # ── 自动 trace 预构建（hook 之前，让 D2 审计能看到结构化数据）──
    _pre_auto_trace = _build_auto_trace(
        agent_id,
        routed_at,
        changed_files,
        {},
        trace_id=trace_id_val,
        trace_override=trace if isinstance(trace, dict) else None,
    )
    _effective_trace_for_hooks = {**_pre_auto_trace}
    if isinstance(trace, dict):
        _effective_trace_for_hooks.update({k: v for k, v in trace.items() if v is not None})
    cognitive_packet = cognitive_packet or _extract_cognitive_packet(_effective_trace_for_hooks)
    _activation_packet_seed = {}
    if target_entry and target_entry.get("activation_id"):
        _activation_packet_seed = dict(
            (state.get("activation_packets") or {}).get(target_entry.get("activation_id")) or {}
        )
    _high_order_guard = select_high_order_guard(state, state.get("task_context"))
    if not isinstance(_high_order_guard, dict) or not _high_order_guard:
        _high_order_guard = dict(_activation_packet_seed.get("high_order_guard") or {})
    if isinstance(_activation_packet_seed, dict) and _activation_packet_seed:
        cognitive_packet = dict(cognitive_packet or {})
        for key in (
            "cognitive_activation_packet",
            "decision_summary",
            "state_transition",
            "why_now",
            "source_ref",
            "ttl",
        ):
            value = _activation_packet_seed.get(key)
            if value and not cognitive_packet.get(key):
                cognitive_packet[key] = value
    if isinstance(cognitive_packet, dict) and cognitive_packet and _high_order_guard.get("should_escalate"):
        if not cognitive_packet.get("decision_summary"):
            _decision_summary = _effective_trace_for_hooks.get("summary") or _effective_trace_for_hooks.get(
                "conclusion"
            )
            if isinstance(_decision_summary, str) and _decision_summary:
                cognitive_packet["decision_summary"] = _decision_summary[:200]
        if not cognitive_packet.get("state_transition"):
            _phase = str(_effective_trace_for_hooks.get("phase") or (target_entry or {}).get("phase") or "returning")
            cognitive_packet["state_transition"] = f"{_phase}->{status}"[:160]
        if not cognitive_packet.get("why_now"):
            _reasons = list(_high_order_guard.get("reasons") or [])
            if _reasons:
                cognitive_packet["why_now"] = f"high_order:{','.join(str(item) for item in _reasons[:2])}"[:160]
        cognitive_packet.setdefault("ttl", "current_handoff")
    if cognitive_packet:
        history_entry["cognitive_packet"] = cognitive_packet
    else:
        history_entry.pop("cognitive_packet", None)

    # ── Return 钩子（增强模块扩展点）──
    _hook_ctx = {
        "agent_id": agent_id,
        "status": status,
        "source": source,
        "trace": _effective_trace_for_hooks,
        "changed_files": changed_files,
        "raw_changed_files": raw_changed_files,
        "repo_hygiene_packet": repo_hygiene_packet,
        "return_scope_paths": _return_scope_paths,
        "return_scope_source": _return_scope_source,
        "base_hash": base_hash,
        "duration": duration,
        "trace_id": trace_id_val,
        "session_id": session_id,
        "activation_id": target_entry.get("activation_id") if target_entry else None,
        "state": state,
        "model_gate": dict((target_entry or {}).get("model_gate") or {}),
        "chain_decision": dict((target_entry or {}).get("chain_decision") or state.get("last_chain_decision") or {}),
        "specialist_decision": dict(
            (target_entry or {}).get("specialist_decision") or state.get("last_specialist_decision") or {}
        ),
        "selected_mirror": str((target_entry or {}).get("selected_mirror", "") or ""),
        "selected_mirror_source": str((target_entry or {}).get("selected_mirror_source", "gate") or "gate"),
        "stability_fallback_reason": str((target_entry or {}).get("stability_fallback_reason", "") or ""),
    }
    hook_results = run_return_hooks(_hook_ctx)

    # v0.9.1 · SOP §K.8 补救: 读 auto_claim 结果 · 准备 return 后 release

    mark_activation_terminal(
        state,
        entry=target_entry,
        session_id=session_id,
        status=f"returned:{status}",
        command="return",
        timestamp=now(),
    )
    # 清除当前状态（并行感知）
    _remove_active_agent_by_activation(state, target_entry.get("activation_id") if target_entry else None)
    remaining_active = _get_active_agents(state)

    # v0.9.1 · SOP §K.8 补救: return 自动 release agent_owner_registry
    # 策略: 只有当本 session 已无其他活跃 activation 时才 release · 否则保留
    # marker 让剩余 activation 继续受 §K mutex 保护。
    _auto_release_result: dict = {}
    try:
        if _auto_claim_info.get("claimed"):
            _session_still_active = any((e or {}).get("owner_session") == session_id for e in remaining_active)
            if _session_still_active:
                _auto_release_result = {
                    "released": False,
                    "reason": "session still has other active activations · keep claim",
                    "owner_agent_id": _auto_claim_info.get("owner_agent_id") or session_id,
                }
            else:
                from scripts.governance.agent_owner_registry import release as _owner_release

                _rr = _owner_release(
                    agent_id=_auto_claim_info.get("owner_agent_id") or session_id,
                )
                _auto_release_result = {
                    "released": bool(_rr.get("ok")),
                    "existed": bool(_rr.get("existed")),
                    "owner_agent_id": _auto_claim_info.get("owner_agent_id") or session_id,
                    "registry_return": _rr,
                }
    except Exception as _release_exc:
        _auto_release_result = {
            "released": False,
            "reason": f"release raised: {_release_exc}",
            "owner_agent_id": _auto_claim_info.get("owner_agent_id") or session_id,
        }

    if remaining_active:
        # 并行模式：legacy focus fields 只跟随当前 session 的焦点实例
        _sync_legacy_focus_fields(state, session_id)
        _current_focus = _get_session_current_entry(state, session_id)
        if _current_focus:
            state["last_chain_decision"] = dict(_current_focus.get("chain_decision") or {})
            state["last_specialist_decision"] = dict(_current_focus.get("specialist_decision") or {})
    else:
        # 全部回归，回到硅炁
        _sync_legacy_focus_fields(state, session_id)
        state.pop("last_chain_decision", None)
        state.pop("last_specialist_decision", None)

    state["history"] = history
    if chain_remaining:
        state["chain_remaining"] = chain_remaining
    else:
        state.pop("chain_remaining", None)
    # Wave 48: D5 记忆传递 — 链式编排时写入 prior_trace_id 供下一 agent 的 memory_bus 加载
    if next_agent:
        state["prior_trace_id"] = trace_id_val
    else:
        state.pop("prior_trace_id", None)
    _ret_specialist_decision = dict(
        (target_entry or {}).get("specialist_decision") or state.get("last_specialist_decision") or {}
    )
    _ret_governance_packet = None
    try:
        from scripts.agent.governance_packet import build_governance_packet_from_perception

        _ret_perception_for_packet = state.get("perception") or {}
        _ret_gov_pkt_for_packet = build_governance_packet_from_perception(
            _ret_perception_for_packet, trace_id_val or ""
        )
        if not _ret_gov_pkt_for_packet.is_empty():
            _ret_governance_packet = _ret_gov_pkt_for_packet.to_summary_dict()
    except Exception:
        _ret_governance_packet = None
    _seed_mainline_packet = {}
    if cognitive_packet and target_entry and target_entry.get("activation_id"):
        _activation_packet = {
            "agent_id": agent_id,
            "session_id": session_id,
            "trace_id": trace_id_val,
            "activation_id": target_entry.get("activation_id"),
            "parent_activation_id": target_entry.get("parent_activation_id"),
            "returned_at": now(),
            **cognitive_packet,
        }
        if _ret_specialist_decision:
            _activation_packet["specialist_decision"] = _ret_specialist_decision
        if _ret_governance_packet:
            _activation_packet["governance_packet"] = _ret_governance_packet
        if isinstance(_high_order_guard, dict) and _high_order_guard:
            _activation_packet["high_order_guard"] = dict(_high_order_guard)
        if isinstance(trace, dict):
            _progress_pointer = trace.get("progress_pointer")
            if isinstance(_progress_pointer, str) and _progress_pointer:
                _activation_packet["progress_pointer"] = _progress_pointer[:240]
            _open_questions = trace.get("open_questions")
            if isinstance(_open_questions, list):
                _activation_packet["open_questions"] = [
                    item[:160] for item in _open_questions if isinstance(item, str) and item
                ]
        _seed_mainline_packet = (
            _activation_packet_seed.get("mainline_packet")
            if isinstance(_activation_packet_seed.get("mainline_packet"), dict)
            else {}
        )
        if _seed_mainline_packet:
            _activation_packet["mainline_packet"] = dict(_seed_mainline_packet)
        _return_closure_packet = build_return_closure_packet(
            agent_id=agent_id,
            activation_id=target_entry.get("activation_id"),
            trace_id=trace_id_val,
            routed_at=routed_at,
            task_context=state.get("task_context"),
            mainline_packet=_seed_mainline_packet,
            status="returned" if status == "success" else status,
        )
        if _return_closure_packet:
            _activation_packet["return_closure"] = _return_closure_packet
        packets = state.setdefault("activation_packets", {})
        packets[target_entry["activation_id"]] = _activation_packet
    return_host = _normalize_host_id(host_id, source=source)
    host_transition = _record_host_transition(
        state,
        to_host=return_host,
        session_id=session_id,
        source=source,
        reason=transition_reason or ("return_failed" if status == "failed" else "return"),
        control_mode=control_mode or ("parallel" if remaining_active else "exclusive"),
        fallback_level=fallback_level,
        fallback_pending=(status != "success"),
    )
    write_state(state)

    # 记录日志
    log_entry = {
        "event": "return",
        "agent": agent_id,
        "agent_self": AGENT_REGISTRY.get(agent_id, {}).get("self", ""),
        "activation_id": target_entry.get("activation_id") if target_entry else None,
        "status": status,
        "source": source,
        "duration_seconds": round(duration, 1) if duration else None,
        "next_in_chain": next_agent,
        "timestamp": now(),
    }
    if cognitive_packet:
        log_entry["cognitive_packet"] = cognitive_packet
    if trace:
        log_entry["execution_trace"] = trace
    log_entry["trace_id"] = trace_id_val
    append_log(log_entry)

    # ── 自动 trace 最终版（含 hook_results 中的 validation/test 数据）──
    auto_trace = _build_auto_trace(
        agent_id,
        routed_at,
        changed_files,
        hook_results,
        trace_id=trace_id_val,
        trace_override=trace if isinstance(trace, dict) else None,
    )
    effective_trace = {**auto_trace}
    if isinstance(trace, dict):
        effective_trace.update({k: v for k, v in trace.items() if v is not None})
    # P3: 写入率保障 — summary/conclusion 缺失则 return 降级为 partial（9D S6.5）
    if not effective_trace.get("summary") and not effective_trace.get("conclusion"):
        if status == "success":
            status = "partial"
            effective_trace["_degraded_reason"] = "missing_summary"

    learning_results = _persist_return_learning_evidence(
        status=status,
        trace=effective_trace,
        changed_files=changed_files,
        trace_id=str(trace_id_val or ""),
        session_id=str(session_id or ""),
        activation_id=str((target_entry or {}).get("activation_id") or ""),
    )

    # ── Wave B1: D7 大王锚定捕获 — return闭环中检测大王决策关键词并写入 king_anchors ──
    _capture_king_anchor_from_return(
        effective_trace=effective_trace,
        agent_id=agent_id,
        session_id=session_id,
        status=status,
    )

    # ── 链路日志写入（L1感知核心）──
    agent_name = AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id)
    _token_extra: dict = {}
    try:
        _ses_tok = state.get("session_estimated_tokens", 0)
        if _ses_tok:
            _token_extra["session_tokens"] = _ses_tok
    except Exception:
        pass
    _token_extra["memory_arbitration"] = build_memory_arbitration_extra(
        trace_id=trace_id_val,
        session_id=session_id,
        activation_id=target_entry.get("activation_id") if target_entry else None,
        return_status=status,
        source=source,
    )
    _handoff_chain = [x for x in (target_entry.get("parent_trace_id") if target_entry else None, trace_id_val) if x]
    _token_extra["organization_layer"] = {
        k: v
        for k, v in {
            "life_layer": "organization",
            "specialist_id": agent_id,
            "activation_id": target_entry.get("activation_id") if target_entry else None,
            "parent_activation_id": target_entry.get("parent_activation_id") if target_entry else None,
            "parent_trace_id": target_entry.get("parent_trace_id") if target_entry else None,
            "handoff_chain": _handoff_chain[:8],
            "phase": effective_trace.get("phase"),
        }.items()
        if v not in (None, "", [])
    }
    _framework_usage = hook_results.get("framework_usage") if isinstance(hook_results, dict) else None
    if isinstance(_framework_usage, dict) and _framework_usage.get("framework_tag"):
        _token_extra["framework_runtime"] = {
            k: v
            for k, v in {
                "framework_tag": _framework_usage.get("framework_tag"),
                "framework_lifecycle_event": _framework_usage.get("framework_lifecycle_event"),
                "framework_adoption_token": _framework_usage.get("framework_adoption_token"),
                "nodes": _framework_usage.get("nodes"),
            }.items()
            if v not in (None, "", [])
        }
    _cgn_extra = synthesize_context_gain_notes_for_chain_extra(
        effective_trace if isinstance(effective_trace, dict) else None,
        hook_results=hook_results if isinstance(hook_results, dict) else None,
        changed_files=changed_files,
        state=state,
    )
    if _cgn_extra is not None:
        _token_extra["context_gain_notes"] = _cgn_extra
    _chain_log_write(
        trace_id=trace_id_val,
        agent_id=agent_id,
        agent_name=agent_name,
        status=status,
        duration_seconds=duration,
        phase=effective_trace.get("phase"),
        findings=effective_trace.get("findings"),
        decisions=effective_trace.get("decisions"),
        files_touched=changed_files[:20] if changed_files else None,
        confidence=effective_trace.get("confidence"),
        errors=effective_trace.get("errors"),
        next_suggestion=effective_trace.get("next_suggestion"),
        summary=(effective_trace.get("summary") or "")[:40] or None,
        conclusion=(effective_trace.get("conclusion") or "")[:60] or None,
        risk=effective_trace.get("risk"),
        session_id=session_id,
        activation_id=target_entry.get("activation_id") if target_entry else None,
        parent_activation_id=target_entry.get("parent_activation_id") if target_entry else None,
        parent_trace_id=target_entry.get("parent_trace_id") if target_entry else None,
        git_branch=session_scope.get("git_branch"),
        git_worktree_root=session_scope.get("git_worktree_root"),
        git_worktree_name=session_scope.get("git_worktree_name"),
        chain_id=state.get("last_chain_decision", {}).get("recommended_chain"),
        extra=_token_extra,
    )

    # ── 短记忆 SSOT 投影（从 chain_log 刚写入的条目投影）──
    write_session_memory_from_chain_log(trace_id_val)

    # ── 短记忆行数检查 ──
    session_info = check_session_memory_lines()
    session_info["session_id"] = session_id
    session_info["agent_id"] = agent_id
    session_info["governance_mode"] = "worker"
    distill_trigger_info = None
    # ── 认知蒸馏触发（return hook）──
    # 仅在非治理 return 执行；失败不阻断主流程。
    if source != "governance":
        try:
            from scripts.hooks.distill_trigger import maybe_trigger_distill

            _distill = maybe_trigger_distill(force=False)
            distill_trigger_info = {
                "triggered": bool(_distill.get("triggered", False)),
                "reason": _distill.get("reason", ""),
                "error": _distill.get("error", ""),
            }
            _dr = _distill.get("distill_result")
            if isinstance(_dr, dict):
                distill_trigger_info["new_drafts"] = int(_dr.get("new_drafts", 0) or 0)
                distill_trigger_info["patterns_analyzed"] = int(_dr.get("patterns_analyzed", 0) or 0)
        except Exception as _distill_err:
            logger.debug("distill_trigger 触发失败: %s", _distill_err)

    # ── 判断是否需要治理 ──
    has_governance = False
    skip_governance = source == "governance"
    if not skip_governance:
        a = governance_hints["auto"]
        m = governance_hints["manual"]
        if a["doc_sync"] or a["index_update"] or a["kb_sync"] or a["d_format_check"]:
            has_governance = True
        if a.get("git_commit_due"):
            has_governance = True
        if m.get("large_file_count", 0) > 0:
            has_governance = True
        if session_info["needs_archive"]:
            has_governance = True

    # ── 治理门禁：写入 / 消解 governance_pending ──
    _state_for_gov = read_state()
    _gov_agent_id = agent_id
    if skip_governance:
        # 治理智能体 return → 从 pending 中消解自己
        pending = _state_for_gov.get("governance_pending")
        if pending and isinstance(pending.get("required"), list):
            if _gov_agent_id in pending["required"]:
                pending["required"].remove(_gov_agent_id)
            if not pending["required"]:
                _state_for_gov.pop("governance_pending", None)
            else:
                _state_for_gov["governance_pending"] = pending
            write_state(_state_for_gov)
        elif pending and not _state_for_gov.get("current_agent"):
            _state_for_gov.pop("governance_pending", None)
            write_state(_state_for_gov)
        if isinstance(_state_for_gov.get("governance_pending"), dict):
            state["governance_pending"] = dict(_state_for_gov["governance_pending"])
        else:
            state.pop("governance_pending", None)
    auto_gov_log = None
    _governance_pending_written = False

    # Phase 2: 后台子进程 — deferred hooks + governance execution
    _deferred_ctx = {
        **_hook_ctx,
        "blocking_results": hook_results,
        "has_governance": has_governance,
    }
    if not (source == "governance") and has_governance:
        _deferred_ctx["governance_hints"] = governance_hints
        _deferred_ctx["session_info"] = session_info
    spawn_deferred_hooks(_deferred_ctx)

    # ── 程序化更新 system_state ──
    agent_name = AGENT_REGISTRY.get(agent_id, {}).get("name", agent_id)
    duration_str = f"{round(duration, 1)}s" if duration else "?"
    status_emoji = {"success": "✓", "failed": "✗", "partial": "⚠"}.get(status, "?")
    update_system_state(agent_name, f"{agent_name} {status_emoji} ({duration_str})")

    # ── 跨模块影响也触发治理（在构造输出之前判断）──
    if impact_result and impact_result.get("cross_module_impact", 0) > 0:
        has_governance = True

    # 输出（条件包含：skip_governance 时省略 governance_hints / graph_impact）
    trace_id = trace_id_val
    _status_icon = {"success": "✓", "failed": "✗", "partial": "⚠"}.get(status, "?")
    _dur_str = f" ({round(duration, 1)}s)" if duration else ""
    result = {
        "ok": True,
        "action": "return",
        "trace_id": trace_id,
        "returned_from": agent_id,
        "returned_activation_id": target_entry.get("activation_id") if target_entry else None,
        "returned_from_name": agent_name,
        "status": status,
        "source": source,
        "duration_seconds": round(duration, 1) if duration else None,
        "has_governance": has_governance,
        "skip_governance": skip_governance,
        "_display": f"🏔 {agent_name}回归硅炁 {_status_icon}{_dur_str}",
        "return_learning": learning_results,
    }
    if distill_trigger_info:
        result["distill_trigger"] = distill_trigger_info
    result.update(_build_control_plane_snapshot(state, session_id))
    result["host_transition"] = host_transition
    if cognitive_packet:
        result["cognitive_packet_saved"] = True
    if isinstance(_high_order_guard, dict) and _high_order_guard:
        result["high_order_guard"] = dict(_high_order_guard)
    _high_order_context = compress_high_order_context(
        cognitive_packet,
        minimal=True,
    )
    if _high_order_context:
        result["high_order_context"] = _high_order_context
    _pending_after_return = read_state().get("governance_pending") or {}
    _gov_req = (
        list(_pending_after_return.get("required", []))
        if isinstance(_pending_after_return, dict) and isinstance(_pending_after_return.get("required"), list)
        else []
    )
    # 非治理 return → 输出治理自动执行结果 + session_memory + risk
    # 治理 return → 只输出 governance_pending 消解结果（省略冗余）
    if not skip_governance:
        if has_governance:
            result["governance_background"] = True
        _gh = governance_hints
        _a = _gh.get("auto", {})
        _m = _gh.get("manual", {})
        deferred_items = []
        if _a.get("git_commit_due"):
            deferred_items.append(f"git_commit(uncommitted:{_a.get('uncommitted_count', 0)})")
        if _a.get("d_format_check"):
            d_count = len(_a["d_format_check"]) if isinstance(_a["d_format_check"], list) else 1
            deferred_items.append(f"d_format({d_count}files)")
        if _m.get("large_file_count", 0) > 0:
            deferred_items.append(f"large_files({_m['large_file_count']})")
        if deferred_items:
            result["governance_deferred"] = deferred_items
        if _gov_req:
            result["next_governance_agent"] = _gov_req[0]
        result["session_memory"] = {
            "file": session_info.get("file", ""),
            "needs_archive": session_info.get("needs_archive", False),
        }
        result["risk_assessment"] = {
            "level": risk_result.get("level", "L1") if risk_result else "L1",
        }
        if impact_result and impact_result.get("cross_module_impact", 0) > 0:
            result["graph_impact"] = {
                "cross_module_impact": impact_result.get("cross_module_impact", 0),
            }
    else:
        # 治理 return 只保留 needs_archive 信号
        result["session_memory"] = {"needs_archive": session_info["needs_archive"]}
        # 输出 pending 消解状态，让 LLM 知道还剩谁
        _gov_state = read_state()
        pending = _gov_state.get("governance_pending")
        if pending:
            result["governance_remaining"] = pending["required"]
        else:
            result["governance_cleared"] = True

    try:
        from scripts.agent.memory_bus import assemble_memory_package

        _return_mem_pkg = assemble_memory_package(
            agent_id=agent_id,
            trace_id=trace_id or "",
            env="cursor",
            task_hint=str(changed_files[:3]) if changed_files else "",
            prior_trace_id=target_entry.get("parent_trace_id") if target_entry else None,
            stats_only=True,
            sync_to_qoder=True,
        )
        _return_mem_stats = _return_mem_pkg.pop("_stats", {})
        if _return_mem_stats:
            result["memory_bus"] = {
                "total_tokens": _return_mem_stats.get("total_tokens", 0),
                "storage_only_tokens": _return_mem_stats.get("storage_only_tokens", 0),
                "utilization": _return_mem_stats.get("utilization", 0),
                "empty_dimensions": _return_mem_stats.get("empty_dimensions", 0),
                "latency_ms": _return_mem_stats.get("latency_ms", 0),
            }
            result["memory_packet"] = {
                "packet_type": "memory",
                "trace_id": trace_id or "",
                "agent_id": agent_id,
                "summary": result["memory_bus"],
            }
    except Exception as _return_mem_err:
        logger.debug("return memory_bus 装填失败: %s", _return_mem_err)

    # ── Wave 66-4: GovernancePacket 注入 return 返回体 ──
    try:
        from scripts.agent.governance_packet import build_governance_packet_from_perception

        _ret_perception = {}
        try:
            from scripts.agent.agent_router_perception import _collect_perception

            _ret_perception = _collect_perception() or {}
        except Exception:
            pass
        _ret_gov_pkt = build_governance_packet_from_perception(_ret_perception, trace_id or "")
        if not _ret_gov_pkt.is_empty():
            result["governance_packet"] = _ret_gov_pkt.to_summary_dict()
    except Exception as _gp_ret_err:
        logger.debug("return governance_packet 构建失败: %s", _gp_ret_err)
    if hook_results:
        result["hook_results"] = _slim_hook_results(hook_results)
        result["has_full_hook_results"] = True
        result["hook_results_file"] = "data/debug_snapshots/default/last_hook_results.json"
    _resolved_validation_status = resolve_return_validation_status(status, hook_results)
    result["validation_packet"] = {
        "packet_type": "validation",
        "trace_id": trace_id or "",
        "agent_id": agent_id,
        "status": _resolved_validation_status,
        "blocking": _resolved_validation_status == "failed",
        "scope_mode": repo_hygiene_packet.get("scope_mode"),
        "scope_paths": list(repo_hygiene_packet.get("scope_paths") or []),
        "checks": sorted(list((hook_results or {}).keys()))[:10],
    }
    result["repo_hygiene_packet"] = dict(repo_hygiene_packet)
    _ret_chain_decision = dict((target_entry or {}).get("chain_decision") or state.get("last_chain_decision") or {})
    _ret_specialist_decision = dict(
        (target_entry or {}).get("specialist_decision") or state.get("last_specialist_decision") or {}
    )
    long_chain_state = _build_long_chain_state(
        state=state,
        session_id=session_id,
        phase="return",
        trace_id=trace_id or "",
        activation_id=(target_entry.get("activation_id") if target_entry else "") or "",
        task_context=state.get("task_context"),
        chain_decision=_ret_chain_decision,
        specialist_decision=_ret_specialist_decision,
        next_action={"tool": "agent_route" if next_agent else ""},
        return_status=status,
        validation_status=result["validation_packet"]["status"],
        next_agent=next_agent or "",
    )
    state["long_chain_state"] = dict(long_chain_state)
    result["long_chain_state"] = long_chain_state
    _return_router_suggestion = _pick_next_action_from_long_chain(
        long_chain_state,
        fallback={
            "tool": "continue_or_return",
            "args": {"agent_id": agent_id},
            "hint": "当前波已回归，按长链状态继续或收口",
        },
    )
    result["next_action"] = _return_router_suggestion
    result["router_suggestion"] = dict(_return_router_suggestion)
    result["routing_authority"] = {
        "owner": "siqqis",
        "specialist_may_only_suggest": True,
        "activation_changes_require_route": True,
    }
    write_state(state)
    result["git_packet"] = {
        "packet_type": "git",
        "trace_id": trace_id or "",
        "base_head": base_hash,
        "current_head": get_git_head(),
        "changed_files": changed_files[:20],
        "changed_file_count": len(changed_files),
        "scoped_changed_file_count": len(changed_files),
        "unscoped_changed_file_count": len(raw_changed_files or []),
        "scope_mode": repo_hygiene_packet.get("scope_mode"),
        "scope_source": repo_hygiene_packet.get("scope_source"),
        "scope_paths": list(repo_hygiene_packet.get("scope_paths") or []),
        "repo_hygiene_status": repo_hygiene_packet.get("status"),
        "governance_deferred": list(result.get("governance_deferred") or []),
    }
    battle_perception_packet = _build_battle_perception_return_packet()
    result["battle_perception_packet"] = dict(battle_perception_packet)
    try:
        from scripts.agent.governance_packet import build_execution_stability_packet
        from siqqis_core.services.emotion_engine import persist_emotion_runtime

        _ret_model_gate = dict((target_entry or {}).get("model_gate") or {})
        _ret_selected_mirror = str((target_entry or {}).get("selected_mirror", "") or "")
        _ret_selected_mirror_source = str((target_entry or {}).get("selected_mirror_source", "gate") or "gate")
        _ret_fallback_reason = str((target_entry or {}).get("stability_fallback_reason", "") or "")
        _ret_exec_packet = build_execution_stability_packet(
            trace_id=trace_id or "",
            session_id=session_id,
            activation_id=(target_entry.get("activation_id") if target_entry else "") or "",
            phase="return",
            state_snapshot=state,
            perception=_ret_perception if "_ret_perception" in locals() else {},
            model_gate=_ret_model_gate,
            selected_mirror=_ret_selected_mirror,
            selected_mirror_source=_ret_selected_mirror_source,
            fallback_reason=_ret_fallback_reason,
            subconscious_loaded=bool(_ret_selected_mirror),
            session_context_loaded=bool(session_info.get("file")),
            kg_hits_loaded=False,
            validation_status=result["validation_packet"]["status"],
            validation_missing=[],
            has_governance_check=bool((hook_results or {}).get("governance_health")),
            has_return_hooks=bool(hook_results),
            chain_decision=_ret_chain_decision,
            specialist_decision=_ret_specialist_decision,
        )
        result["execution_stability_packet"] = _ret_exec_packet.to_summary_dict()
        _result_mainline_packet = {}
        if target_entry and target_entry.get("activation_id"):
            _result_packet = dict((state.get("activation_packets") or {}).get(target_entry["activation_id"]) or {})
            _result_mainline_packet = dict(_result_packet.get("mainline_packet") or _seed_mainline_packet or {})
        _result_return_closure = build_return_closure_packet(
            agent_id=agent_id,
            activation_id=(target_entry.get("activation_id") if target_entry else "") or "",
            trace_id=trace_id or "",
            routed_at=routed_at,
            task_context=state.get("task_context"),
            mainline_packet=_result_mainline_packet,
            status=(
                "completed"
                if result["validation_packet"]["status"] == "passed"
                else ("needs_review" if result["validation_packet"]["status"] == "needs_review" else "failed")
            ),
            validation_status=result["validation_packet"]["status"],
            transition_status=str((long_chain_state.get("transition_gate") or {}).get("status", "") or ""),
            closure_status=str((long_chain_state.get("closure_contract") or {}).get("status", "") or ""),
        )
        if _result_return_closure:
            result["return_closure"] = _result_return_closure
        state = persist_emotion_runtime(
            state,
            emotion_state=dict((_ret_exec_packet.embodied or {}).get("emotion_state") or {}),
            latest_event=dict((_ret_exec_packet.embodied or {}).get("latest_event") or {}),
        )
        if target_entry and target_entry.get("activation_id"):
            packets = state.setdefault("activation_packets", {})
            packet = dict(packets.get(target_entry["activation_id"]) or {})
            packet.setdefault("agent_id", agent_id)
            packet.setdefault("session_id", session_id)
            packet.setdefault("trace_id", trace_id or "")
            packet.setdefault("activation_id", target_entry["activation_id"])
            if target_entry.get("parent_activation_id"):
                packet.setdefault("parent_activation_id", target_entry.get("parent_activation_id"))
            if _result_mainline_packet and not isinstance(packet.get("mainline_packet"), dict):
                packet["mainline_packet"] = dict(_result_mainline_packet)
            packet.update(
                {
                    "emotion_subject_id": str((_ret_exec_packet.embodied or {}).get("emotion_subject_id") or ""),
                    "emotion_state": dict((_ret_exec_packet.embodied or {}).get("emotion_state") or {}),
                    "emotion_bias_packet": dict((_ret_exec_packet.embodied or {}).get("emotion_bias") or {}),
                    "situational_activation": dict(
                        (_ret_exec_packet.embodied or {}).get("situational_activation") or {}
                    ),
                    "emotion_policy": dict((_ret_exec_packet.embodied or {}).get("emotion_policy") or {}),
                    "latest_emotion_event": dict((_ret_exec_packet.embodied or {}).get("latest_event") or {}),
                }
            )
            if _result_return_closure:
                packet["return_closure"] = dict(_result_return_closure)
            if battle_perception_packet:
                packet["battle_perception_packet"] = dict(battle_perception_packet)
            _handoff_min_pack = build_handoff_min_pack(packet)
            if _handoff_min_pack:
                packet["handoff_min_pack"] = dict(_handoff_min_pack)
            packets[target_entry["activation_id"]] = {
                key: value for key, value in packet.items() if value not in ("", [], {})
            }
        write_state(state)
    except Exception as _ret_exec_err:
        logger.debug("execution_stability_packet(return) 构建失败: %s", _ret_exec_err)
        if target_entry and target_entry.get("activation_id") and battle_perception_packet:
            packets = state.setdefault("activation_packets", {})
            packet = dict(packets.get(target_entry["activation_id"]) or {})
            packet["battle_perception_packet"] = dict(battle_perception_packet)
            packets[target_entry["activation_id"]] = {
                key: value for key, value in packet.items() if value not in ("", [], {})
            }
            write_state(state)
    if routing_mismatch:
        result["routing_mismatch"] = routing_mismatch
    # ── 断链#4连通：检查点→自动恢复 ──
    if status == "failed":
        trace_id_val = trace_id
        checkpoint_file = BASE_DIR / "data" / "checkpoints" / f"{trace_id_val}.diff"
        if trace_id_val and checkpoint_file.exists():
            result["recovery_hint"] = {
                "has_checkpoint": True,
                "trace_id": trace_id_val,
                "command": f"python scripts/agent/agent_router.py rollback --trace {trace_id_val}",
                "hint": "可从检查点恢复，执行上面的命令回滚变更",
            }
    if next_agent:
        next_info = AGENT_REGISTRY.get(next_agent, {})
        result["suggested_next_agent"] = next_agent
        result["suggested_next_agent_name"] = next_info.get("name", next_agent)
        result["next_in_chain"] = next_agent
        result["next_in_chain_name"] = next_info.get("name", next_agent)
        result["chain_info"] = f"编排续接建议：请由硅炁 route 到 {next_info.get('name', next_agent)}（{next_agent}）"
        result["next_in_chain_advisory_only"] = True
        if chain_remaining:
            result["chain_remaining"] = chain_remaining
    # 并行状态
    if remaining_active:
        result["parallel_remaining"] = [a["id"] for a in remaining_active]
        result["parallel_slots"] = f"{len(remaining_active)}/{MAX_PARALLEL_AGENTS}"
    # ── Pitfall 注册触发 ──
    pitfall_hint = None
    if status in ("failed", "partial"):
        pitfall_hint = "⚠ 建议注册 pitfall: 本次执行未完全成功，记录教训防止重蹈覆辙"
    elif effective_trace and isinstance(effective_trace, dict) and effective_trace.get("errors"):
        pitfall_hint = "⚠ 执行中有异常记录，建议评估是否注册 pitfall"
    if pitfall_hint:
        result["pitfall_hint"] = pitfall_hint
    progress_card = _build_progress_card(
        state=state,
        trace=effective_trace,
        trace_id=trace_id_val,
        phase=str(effective_trace.get("phase") or (target_entry or {}).get("phase") or "returning"),
        updated_at=now(),
        next_agent=next_agent,
    )
    if progress_card:
        progress_pointer = _persist_progress_card(progress_card, session_id=session_id, trace_id=trace_id_val)
        if progress_pointer:
            result["progress_pointer"] = progress_pointer
            if target_entry and target_entry.get("activation_id"):
                packets = state.setdefault("activation_packets", {})
                packet = packets.setdefault(target_entry["activation_id"], {})
                packet["progress_pointer"] = progress_pointer
            write_state(state)
    # ── TOKEN-OPT-1: return 精简输出，重型字段写文件 ──
    _heavy_keys = ("auto_governance", "hook_results")
    _detail = {}
    for _k in _heavy_keys:
        if _k in result:
            _detail[_k] = result.pop(_k)
    if _detail:
        _detail_path = get_session_detail_path("return_detail", session_id=session_id, trace_id=trace_id_val)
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
        _cur = _get_session_current_entry(state, session_id)
        _aid = _cur.get("id") if _cur else None
        _act = _cur.get("activation_id") if _cur else None
        if _gov_req:
            result.update(
                gate_observability_envelope(
                    state=state,
                    session_id=session_id,
                    gate_posture="governance_blocked",
                    current_activation_id=_act,
                    active_agent_id=_aid,
                    my_agent=_cur,
                    governance_required=_gov_req,
                    exec_packet_summary=result.get("execution_stability_packet"),
                )
            )
        elif _aid:
            result.update(
                gate_observability_envelope(
                    state=state,
                    session_id=session_id,
                    gate_posture="agent_active",
                    current_activation_id=_act,
                    active_agent_id=_aid,
                    my_agent=_cur,
                    exec_packet_summary=result.get("execution_stability_packet"),
                )
            )
        else:
            result.update(
                gate_observability_envelope(
                    state=state,
                    session_id=session_id,
                    gate_posture="idle",
                    current_activation_id=None,
                    active_agent_id=None,
                    my_agent=None,
                    exec_packet_summary=result.get("execution_stability_packet"),
                )
            )
    except Exception:
        pass
    result["recon_evidence"] = {
        "required": True,
        "status": ("completed" if list(effective_trace.get("recon_tools") or []) else "missing"),
        "tools": list(effective_trace.get("recon_tools") or [])[:6],
    }
    result["detail_entrypoints"] = {
        "status": "python scripts/agent/agent_router.py status --verbose",
        "inspect_hooks": "python scripts/agent/agent_router.py inspect --target hooks",
    }
    # v0.9.1 · SOP §K.8 补救: 把 auto_claim / auto_release 状态挂到 return 主包
    if _auto_claim_info:
        result["auto_claim"] = _auto_claim_info
    if _auto_release_result:
        result["auto_release"] = _auto_release_result
    # ── writeback_evidence 完整性校验（EVOLUTION_CHAIN_DESIGN §7.5 硬约束）──
    # 检查 trace 是否携带 writeback_evidence，不足3项时输出 warn 提示但不阻断执行
    _trace_for_wb = trace if isinstance(trace, dict) else {}
    _writeback_evidence = dict(_trace_for_wb.get("writeback_evidence") or {})
    _wb_items = [k for k, v in _writeback_evidence.items() if v]
    if len(_wb_items) < 3:
        _wb_hint_items = ["score", "graph", "memory", "pitfall", "lineage"]
        _wb_missing = [k for k in _wb_hint_items if k not in _writeback_evidence]
        result["writeback_completeness"] = {
            "status": "incomplete" if _writeback_evidence else "missing",
            "present": _wb_items,
            "missing_candidates": _wb_missing,
            "required_min": 3,
            "warn": "writeback_incomplete: return --trace JSON 中 writeback_evidence 少于3项，闭环视为冷尾巴",
            "fix_anchor": "docs/platform/EVOLUTION_CHAIN_DESIGN.md §7.5",
            "hint": (
                'return 时传入 --trace \'{"writeback_evidence": {"score": "...", "graph": "...", "memory": "..."}}\''
            ),
        }
    else:
        result["writeback_completeness"] = {
            "status": "complete",
            "present": _wb_items,
            "required_min": 3,
        }
    emit_router_stdout("return", result, verbose=verbose, indent=2)


# ============================================================
# 协作移交
# ============================================================
