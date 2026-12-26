"""天体仪统计读数：从 gate/model 审计日志计算成功率与趋势健康。
"""

def _gate_success_rate_from_audit(*, tail: int = 400) -> tuple[float, int]:
    """从 logs/gate_audit.jsonl 计算门禁成功率（与 append_gate_audit 口径一致）。"""
    path = PROJECT_ROOT / "logs" / "gate_audit.jsonl"
    entries = _safe_read_jsonl(path, tail=tail)
    # governance_blocked = 策略正确拦截，计为成功；仅系统/工作区级阻塞计为失败
    ok_results = frozenset({"idle", "agent_active", "governance_blocked"})
    bad_results = frozenset({"workspace_blocked", "lock_blocked"})
    known = [e for e in entries if e.get("gate_result") in ok_results or e.get("gate_result") in bad_results]
    if not known:
        return 0.0, 0
    wins = sum(1 for e in known if e.get("gate_result") in ok_results)
    return wins / len(known), len(known)


def _has_model_usage_failure_evidence(entry: dict) -> bool:
    """仅统计明确失败信号；不再把 provider+source+route 同时存在误判为失败。"""
    status = str(entry.get("status", "")).lower()
    return bool(entry.get("error") or status in {"error", "failed", "timeout"})


def _trend_tracking_health_from_governance_hist(governance_metrics_hist: list) -> float:
    """用治理分序列质量替代「样本量阈值」天花板。"""
    if len(governance_metrics_hist) >= 5:
        scores: list[float] = []
        for e in governance_metrics_hist[:10]:
            if not isinstance(e, dict):
                continue
            s = e.get("governance_score", e.get("score"))
            if isinstance(s, (int, float)):
                scores.append(float(s))
        if scores:
            avg = sum(scores) / len(scores)
            return max(0.0, min(1.0, avg / 100.0))
        return 0.7
    if len(governance_metrics_hist) >= 1:
        return 0.5
    return 0.3


def load_north_star_governance() -> dict:
    gov_path = DATA_ROOT / "governance" / "latest_check.json"
    latest = _safe_read_json(gov_path)
    if not latest:
        # NAS-only 或本机未跑 governance 时，用 inbox 投影避免北极星误报 alert(score=0)
        inbox = _safe_read_json(DATA_ROOT / "agent_inbox" / "system_state.json")
        if isinstance(inbox, dict) and inbox.get("governance_score") is not None:
            latest = {
                "governance_score": inbox.get("governance_score"),
                "timestamp": inbox.get("last_governance_check") or inbox.get("updated_at", ""),
                "total_checks": 0,
                "passed": 0,
                "failed": 0,
                "checks": [],
            }
    score = latest.get("governance_score", latest.get("score", 0)) or 0
    checks = latest.get("checks", []) or []
    attention_items = [c for c in checks if c.get("status") == "fail"]
    return {
        "score": score,
        "timestamp": latest.get("timestamp") or latest.get("created_at", ""),
        "total_checks": latest.get("total_checks", 0),
        "passed": latest.get("passed", 0),
        "failed": latest.get("failed", 0),
        "attention_items": attention_items,
    }


def load_north_star_711() -> dict:
    """七星/北极星 711 成熟度单一数据面 = governance/711_maturity_scores.json
    （产线 = scripts/governance/calc_711_maturity.py --json，治理面调度）。

    旧面走 PG metrics(maturity_711)：母仓无 DATABASE_URL 零数据，且 except-pass 静默吞 →
    七星恒黑 / 北极星亮度 45% 权重恒 0（2026-09-05 观测面验尸 B 案）。
    聚合口径与 data_service.get_711_for_frontend 的 _FIELD_MAP_711 等价。
    文件缺失时 avg=0/caps 全 0 = 诚实空态（产线未跑），不再伪装成 PG 故障。
    """
    raw = _safe_read_json(DATA_ROOT / "governance" / "711_maturity_scores.json") or {}
    _FIELD_MAP = {
        "self_describe": "self_desc",
        "self_verify": "self_verify",
        "self_diagnose": "self_diagnose",
        "self_heal": "self_heal",
        "self_evolve": "self_evolve",
        "self_organize": "self_organize",
        "self_program": "self_code",
    }
    modules = raw.get("modules") or []
    module_count = len(modules)
    if module_count:
        capabilities = {
            fe: round(sum(m.get("scores", {}).get(be, 0) for m in modules) / module_count * 2, 1)
            for be, fe in _FIELD_MAP.items()
        }
    else:
        capabilities = {v: 0 for v in _FIELD_MAP.values()}
    avg_pct = raw.get("average_percentage", 0) or 0
    return {
        "avg_pct": avg_pct,
        "module_count": raw.get("module_count", module_count),
        "rating_distribution": raw.get("rating_distribution", {}),
        "capabilities": capabilities,
        "level": (
            "L5"
            if avg_pct >= 90
            else "L4" if avg_pct >= 80 else "L3" if avg_pct >= 70 else "L2" if avg_pct >= 50 else "L1"
        ),
    }


def load_north_star_router() -> dict:
    from scripts.agent.agent_router_state import read_state

    state = read_state()
    current_agent = state.get("current_agent")
    pending = state.get("governance_pending")
    gate = "idle"
    if current_agent:
        gate = "agent_active"
    if pending and pending.get("required"):
        gate = "governance_blocked"

    session_views = state.get("session_views", {}) or {}
    active_agents = state.get("active_agents", []) or []
    active_sessions = len(session_views)
    active_activation_ids = [a.get("activation_id") for a in active_agents if a.get("activation_id")]
    active_trace_ids = [a.get("trace_id") for a in active_agents if a.get("trace_id")]

    current_activation_id = None
    current_trace_id = None
    for view in session_views.values():
        if not isinstance(view, dict):
            continue
        ids = view.get("active_activation_ids", []) or []
        if current_agent and any(
            (agent.get("agent_id") or agent.get("id")) == current_agent for agent in view.get("active_agents", []) or []
        ):
            current_activation_id = view.get("current_activation_id")
            current_trace_id = view.get("current_trace_id")
            break
        if not current_activation_id and ids:
            current_activation_id = view.get("current_activation_id") or ids[-1]
            current_trace_id = view.get("current_trace_id") or ((view.get("active_trace_ids") or [None])[-1])

    return {
        "gate": gate,
        "current_agent": current_agent,
        "routed_at": state.get("routed_at"),
        "trace_id": state.get("trace_id"),
        "current_trace_id": current_trace_id or state.get("trace_id"),
        "current_activation_id": current_activation_id,
        "active_activation_ids": active_activation_ids,
        "active_trace_ids": active_trace_ids,
        "active_sessions": active_sessions,
        "governance_pending": pending,
    }


def derive_north_star_visual(governance: dict, maturity: dict, router: dict) -> dict:
    score = governance.get("score", 0) or 0
    avg_pct = maturity.get("avg_pct", 0) or 0
    has_pending = bool((router.get("governance_pending") or {}).get("required"))
    gate = router.get("gate")
    if score < 60 or gate == "governance_blocked":
        state = "alert"
    elif has_pending or avg_pct < 70:
        state = "watch"
    else:
        state = "healthy"

    return {
        "state": state,
        "brightness": round(((score / 100) * 0.55) + ((avg_pct / 100) * 0.45), 3),
        "pulse": min(100, 20 + governance.get("failed", 0) * 10 + len(router.get("active_activation_ids", [])) * 8),
        "color": {
            "healthy": "#4ade80",
            "watch": "#f59e0b",
            "alert": "#f87171",
        }.get(state, "#94a3b8"),
        "reason": (
            "治理门禁阻塞或治理分过低"
            if state == "alert"
            else "存在待处理主权/审批/成熟度信号" if state == "watch" else "治理方向与主权秩序稳定"
        ),
    }


def build_big_dipper_payload(maturity: dict) -> dict:
    caps = maturity.get("capabilities", {}) or {}
    star_defs = [
        ("tian_shu", "天枢", "自描述", "self_desc"),
        ("tian_xuan", "天璇", "自验证", "self_verify"),
        ("tian_ji", "天玑", "自诊断", "self_diagnose"),
        ("tian_quan", "天权", "自愈", "self_heal"),
        ("yu_heng", "玉衡", "自进化", "self_evolve"),
        ("kai_yang", "开阳", "自组织", "self_organize"),
        ("yao_guang", "摇光", "自编程", "self_code"),
    ]
    stars = []
    for star_id, star_name, label, cap_key in star_defs:
        score = float(caps.get(cap_key, 0) or 0)
        if score >= 8:
            status = "healthy"
        elif score >= 5:
            status = "watch"
        elif score > 0:
            status = "alert"
        else:
            status = "offline"
        stars.append(
            {
                "id": star_id,
                "star": star_name,
                "label": label,
                "score": round(score, 1),
                "status": status,
                "source_key": cap_key,
            }
        )
    return {
        "stars": stars,
        "avg_score": round(sum(s["score"] for s in stars) / max(len(stars), 1), 1),
        "healthy_count": sum(1 for s in stars if s["status"] == "healthy"),
        "watch_count": sum(1 for s in stars if s["status"] == "watch"),
        "alert_count": sum(1 for s in stars if s["status"] in ("alert", "offline")),
    }


def build_north_star_payload() -> dict:
    governance = load_north_star_governance()
    maturity = load_north_star_711()
    router = load_north_star_router()
    return {
        "north_star": derive_north_star_visual(governance, maturity, router),
        "governance": governance,
        "maturity": maturity,
        "router": router,
    }


def build_sovereignty_payload(session_id: str | None = None) -> dict:
    """Build a session/activation/trace sovereignty snapshot for UI and API consumption."""
    from scripts.agent.agent_router_state import read_state

    state = read_state()
    session_views = state.get("session_views", {}) or {}
    active_agents = state.get("active_agents", []) or []
    router = load_north_star_router()

    resolved_session_id = session_id if session_id in session_views else None
    if not resolved_session_id and router.get("current_trace_id"):
        resolved_session_id = next(
            (
                sid
                for sid, view in session_views.items()
                if isinstance(view, dict) and view.get("current_trace_id") == router.get("current_trace_id")
            ),
            None,
        )
    if not resolved_session_id and session_views:
        resolved_session_id = next(iter(session_views.keys()))

    focus_view = session_views.get(resolved_session_id, {}) if resolved_session_id else {}
    session_summaries = []
    for sid, view in session_views.items():
        if not isinstance(view, dict):
            continue
        session_summaries.append(
            {
                "session_id": sid,
                "current_activation_id": view.get("current_activation_id"),
                "current_trace_id": view.get("current_trace_id"),
                "active_activation_ids": view.get("active_activation_ids", []) or [],
                "active_trace_ids": view.get("active_trace_ids", []) or [],
                "active_agents": view.get("active_agents", []) or [],
            }
        )

    normalized_active_agents = [
        {
            "session_id": entry.get("owner_session"),
            "activation_id": entry.get("activation_id"),
            "trace_id": entry.get("trace_id"),
            "parent_activation_id": entry.get("parent_activation_id"),
            "parent_trace_id": entry.get("parent_trace_id"),
            "agent_id": entry.get("agent_id") or entry.get("id"),
            "parallel": bool(entry.get("parallel")),
            "status": entry.get("status", "active"),
            "phase": entry.get("phase", "executing"),
            "routed_at": entry.get("routed_at"),
            "last_heartbeat": entry.get("last_heartbeat"),
        }
        for entry in active_agents
    ]
    trace_ids = [entry["trace_id"] for entry in normalized_active_agents if entry.get("trace_id")]
    activation_packets = state.get("activation_packets") or {}

    return {
        "schema_version": "sov-2.v1",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "ssot": {
            "state_source": "active_agents",
            "observability_source": "session_views",
            "compatibility_focus_fields": ["current_agent", "routed_at", "trace_id"],
        },
        "router": router,
        "focus": {
            "requested_session_id": session_id,
            "resolved_session_id": resolved_session_id,
            "current_activation_id": focus_view.get("current_activation_id"),
            "current_trace_id": focus_view.get("current_trace_id"),
            "active_activation_ids": focus_view.get("active_activation_ids", []) or [],
            "active_trace_ids": focus_view.get("active_trace_ids", []) or [],
            "active_agents": focus_view.get("active_agents", []) or [],
        },
        "sessions": session_summaries,
        "active_agents": normalized_active_agents,
        "activation_packets": {
            "count": len(activation_packets),
            "activation_ids": list(activation_packets.keys()),
        },
        "invariants": {
            "activation_first": True,
            "session_view_derived": True,
            "all_active_agents_have_trace": all(entry.get("trace_id") for entry in normalized_active_agents),
            "trace_collision_detected": len(trace_ids) != len(set(trace_ids)),
        },
    }
