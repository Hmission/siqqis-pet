"""天体仪节点健康编排：从真实数据计算基因组节点的健康/脉搏/告警映射。
"""

def compute_node_health() -> Dict[str, Dict[str, Any]]:
    """Compute dynamic health/pulse/alert for each genome node from real data."""
    health_map: Dict[str, Dict[str, Any]] = {}
    today_str = date.today().isoformat()

    router_state = _safe_read_json(DATA_ROOT / "king_evolution" / "agent_routing_state.json")
    if not router_state:
        router_state = _safe_read_json(DATA_ROOT / "agent_router_state.json")
    gov_check = _safe_read_json(DATA_ROOT / "governance" / "latest_check.json")
    m711: Dict[str, Any] = {}
    try:
        from siqqis_core.data_service import siqqis_core_data

        m711 = siqqis_core_data.get_latest_711() or {}
    except Exception:
        # SIQQIS_CORE-only 发行包 / 无 DATABASE_URL：跳过 PG 成熟度快照 · 仍返回基于文件的 health 映射
        m711 = {}
    retro_state = _safe_read_json(DATA_ROOT / "king_evolution" / "retrospective_state.json")
    log_index = []
    try:
        li_path = DATA_ROOT / "log_index.json"
        if li_path.exists():
            log_index = json.loads(li_path.read_text(encoding="utf-8"))
            if not isinstance(log_index, list):
                log_index = []
    except Exception:
        pass

    block_index = _safe_read_json(DATA_ROOT / "block_index.json")
    log_alerts = _safe_read_jsonl(DATA_ROOT / "governance" / "log_alerts.jsonl", tail=50)
    governance_metrics_hist = _read_split_metrics_tail("governance", tail=20)
    runtime_metrics_hist = _read_split_metrics_tail("runtime", tail=20)
    model_usage = _safe_read_jsonl(DATA_ROOT / "model_usage_unified.jsonl", tail=MODEL_USAGE_HEALTH_TAIL)
    checks = {c.get("check"): c for c in gov_check.get("checks", []) if isinstance(c, dict) and c.get("check")}

    gov_score = gov_check.get("governance_score", 0)
    gov_passed = gov_check.get("passed", 0)
    gov_failed = gov_check.get("failed", 0)
    gov_total = gov_check.get("total_checks", 0)
    history = router_state.get("history", [])
    _king_routing_path = DATA_ROOT / "king_evolution" / "agent_routing_state.json"
    _router_state_path = DATA_ROOT / "agent_router_state.json"
    router_state_persisted = _king_routing_path.exists() or _router_state_path.exists()

    def _clamp(v: float) -> float:
        return max(0.0, min(1.0, v))

    def _check_status_health(check_name: str, default: float = 0.5) -> float:
        status = (checks.get(check_name) or {}).get("status")
        if status == "pass":
            return 0.95
        if status == "warn":
            return 0.7
        if status == "fail":
            return 0.35
        return default

    def _local_port_open(port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            return False

    audit_rate, audit_n = _gate_success_rate_from_audit()
    if audit_n > 0:
        gate_rate = audit_rate
        gate_total = audit_n
        gate_pulse = min(audit_n, 100)
    else:
        gate_total = len(history)
        gate_success = sum(1 for h in history if h.get("status") in ("success", "partial", None))
        gate_rate = gate_success / max(gate_total, 1)
        gate_pulse = min(gate_total, 100)
        if gate_total == 0 and router_state_persisted:
            last_gate = router_state.get("last_gate_at")
            recent_gate = False
            if last_gate:
                try:
                    lg = datetime.fromisoformat(str(last_gate).replace("Z", "+00:00"))
                    recent_gate = (datetime.now(timezone.utc) - lg).total_seconds() <= 72 * 3600
                except Exception:
                    recent_gate = False
            base = _clamp((float(gov_score or 0) / 100.0) if gov_score else 0.72)
            if recent_gate:
                gate_rate = max(0.82, base)
            else:
                gate_rate = max(0.58, min(0.82, base))
            gate_total = 1
            gate_pulse = 1

    health_map["runtime_gate"] = {
        "health": _clamp(gate_rate),
        "pulse": gate_pulse,
        "alert": None if gate_rate > 0.8 else f"门禁成功率偏低: {gate_rate:.0%}",
        "data_class": "event",
    }
    _gate_audit_entries = _safe_read_jsonl(PROJECT_ROOT / "logs" / "gate_audit.jsonl", tail=100)
    _audit_cov = min(len(_gate_audit_entries) / 50.0, 1.0)
    _gate_audit_health = _clamp(_audit_cov * 0.85 + 0.1) if _gate_audit_entries else 0.5
    health_map["gate_audit"] = {
        "health": _gate_audit_health,
        "pulse": min(max(len(_gate_audit_entries), 1), 80),
        "alert": None if _gate_audit_health >= 0.75 else "审计落盘样本偏少",
        "data_class": "event",
    }
    if router_state or router_state_persisted:
        trust_health = round(_clamp(gate_rate * 0.8 + 0.2), 3)
        health_map["trust_protocol"] = {
            "health": trust_health,
            "pulse": gate_pulse,
            "alert": None if gate_rate > 0.8 else f"门禁成功率偏低 {gate_rate:.0%}",
            "data_class": "event",
        }
    else:
        health_map["trust_protocol"] = {
            "health": 0.0,
            "pulse": 0,
            "alert": "路由状态文件缺失",
            "data_class": "event",
        }

    # 2026-11-25 W3：king_daemon = 进程存活（真实心跳文件 timestamp/status），
    # 不再由 retrospective age 求分（旧迹：复盘 45 天没做 → 心跳故障 0.55，且无复盘
    # 状态时默认 0.9 假绿）。复盘新鲜度/逾期标注归 evo_retrospect。
    health_map["king_daemon"] = daemon_liveness_signal_live()

    active = router_state.get("active_agents", [])
    sessions = set(a.get("owner_session") for a in active if a.get("owner_session"))
    if len(sessions) >= 2:
        health_map["process_isolation"] = {
            "health": 0.95,
            "pulse": len(sessions),
            "alert": None,
            "data_class": "event",
        }
    elif len(sessions) == 1:
        health_map["process_isolation"] = {
            "health": 0.9,
            "pulse": 1,
            "alert": None,
            "data_class": "event",
        }
    else:
        recent_route = router_state.get("last_route_at") or router_state.get("last_gate_at")
        if recent_route:
            health_map["process_isolation"] = {
                "health": 0.85,
                "pulse": 0,
                "alert": None,
                "data_class": "event",
            }
        else:
            health_map["process_isolation"] = {
                "health": None,
                "pulse": 0,
                "alert": "无数据",
                "data_class": "event",
            }

    log_count = len(log_index)
    block_count = len(block_index)
    dformat_health = _check_status_health("dformat_coverage", default=0.7)
    health_map["d_format"] = {
        "health": dformat_health,
        "pulse": 40,
        "alert": None if dformat_health >= 0.8 else "D-FORMAT 覆盖待提升",
        "data_class": "daemon",
    }
    health_map["block_index"] = {
        "health": _clamp(0.7 + min(block_count, 30) * 0.01),
        "pulse": min(block_count, 100),
        "alert": None if block_count > 0 else "块索引为空",
        "data_class": "batch",
    }
    precise_health = _clamp(0.65 + min(block_count, 80) / 400)
    health_map["precise_read"] = {
        "health": precise_health,
        "pulse": min(block_count, 90),
        "alert": None if block_count > 0 else "块索引为空",
        "data_class": "batch",
    }
    memory_bus_health = _check_status_health("memory_bus_health", default=0.65)
    health_map["cognitive_adaptive"] = {
        "health": memory_bus_health,
        "pulse": 20,
        "alert": None if memory_bus_health >= 0.8 else "记忆总线存在陈旧维度",
        "data_class": "daemon",
    }

    health_map["eight_dim_eval"] = {
        "health": _clamp(gov_score / 100),
        "pulse": min(gov_total * 8, 100),
        "alert": None if gov_score >= 60 else f"治理分 {gov_score} 低于阈值60",
        "data_class": "daemon",
    }
    health_map["gate_enforcement"] = {
        "health": _clamp(gov_passed / max(gov_total, 1)),
        "pulse": 60,
        "alert": None if gov_failed == 0 else f"{gov_failed}项检查未通过",
        "data_class": "daemon",
    }
    auto_repair_health = _clamp(0.55 + (gov_passed / max(gov_total, 1)) * 0.35)
    health_map["auto_repair"] = {
        "health": auto_repair_health,
        "pulse": 30,
        "alert": None if gov_failed <= 3 else f"{gov_failed}项检查待收敛",
        "data_class": "daemon",
    }
    _trend_h = _trend_tracking_health_from_governance_hist(governance_metrics_hist)
    health_map["trend_tracking"] = {
        "health": _trend_h,
        "pulse": min(len(governance_metrics_hist) * 5, 80),
        "alert": None,
        "data_class": "daemon",
    }
    auto_policy_health = (
        0.8 if len(governance_metrics_hist) >= 10 else (0.65 if len(governance_metrics_hist) >= 5 else 0.45)
    )
    health_map["auto_policy"] = {
        "health": auto_policy_health,
        "pulse": min(len(governance_metrics_hist) * 4, 60),
        "alert": None if auto_policy_health >= 0.6 else "趋势样本不足",
        "data_class": "low_freq",
    }
    # predictive_governance 预见性治理 · AC-14 Wave 49 PATROL-10
    pred_gov_script = PROJECT_ROOT / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "predictive_governance.py"
    pred_gov_out = DATA_ROOT / "governance"
    pred_gov_fresh = False
    if pred_gov_out.exists():
        try:
            pred_gov_fresh = any(p.name.startswith("predictive_") and p.is_file() for p in pred_gov_out.iterdir())
        except Exception:
            pred_gov_fresh = False
    _pg_health = 0.82 if (pred_gov_script.exists() and pred_gov_fresh) else (0.68 if pred_gov_script.exists() else 0.4)
    health_map["predictive_governance"] = {
        "health": _pg_health,
        "pulse": 35 if pred_gov_fresh else 15,
        "alert": None if pred_gov_script.exists() else "预见性治理脚本缺失",
        "data_class": "low_freq",
    }

    # 2026-09-06 评分体检（ADR-0376 L1/L3）：演化链 8 阶段不再共用一个
    # `retrospective_count`（只有人工 retro-done 会写，一个 1-bit 信号点亮整条链），
    # 改为按阶段各读自己的实测源；无独立观测源的 execute/verify 保持 None + 指名缺口。
    for _evo_id, _evo_sig in evolution_stage_health(retro_state).items():
        health_map[_evo_id] = _evo_sig
    routing_history = router_state.get("routing_history", []) or router_state.get("history", [])
    recent_agents = []
    for h in routing_history[-20:] if isinstance(routing_history, list) else []:
        if not isinstance(h, dict):
            continue
        aid = h.get("agent") or h.get("agent_id") or h.get("target_agent")
        if aid:
            recent_agents.append(str(aid))
    recent_collabs = len(set(recent_agents))
    if len(sessions) >= 2:
        self_org_health = 0.88
    elif active:
        self_org_health = 0.75
    elif recent_collabs >= 3:
        self_org_health = 0.82
    elif recent_collabs >= 1:
        self_org_health = 0.7
    else:
        self_org_health = 0.5
    health_map["self_organization"] = {
        "health": self_org_health,
        "pulse": max(5, len(active) * 8),
        "alert": None if (active or recent_collabs >= 1) else "当前无活跃协作链",
        "data_class": "event",
    }

    cost_dir = DATA_ROOT / "cost" / "dispatch" / "costs"
    cost_today_path = cost_dir / f"{today_str}.jsonl"
    cost_lines = _safe_read_jsonl(cost_today_path)
    total_cost = sum(e.get("cost_amount", 0) for e in cost_lines)
    pipeline_runs = len(cost_lines)
    creative_template = PROJECT_ROOT / "human_review" / "web_ui" / "templates" / "creative-center.html"
    workflow_template = PROJECT_ROOT / "lab" / "templates" / "lab_workflow_studio.html"
    dispatch_template = PROJECT_ROOT / "dispatch" / "templates" / "dispatch.html"
    review_template = PROJECT_ROOT / "video_center" / "templates" / "video_center.html"
    editing_projects_dir = DATA_ROOT / "assets" / "review_editing" / "projects"
    editing_projects = len(list(editing_projects_dir.glob("*.json"))) if editing_projects_dir.exists() else 0
    health_map["creative_center"] = {
        "health": 0.85 if creative_template.exists() else 0.4,
        "pulse": min(editing_projects * 5 + 10, 90),
        "alert": None if creative_template.exists() else "创编中心模板缺失",
        "data_class": "static",
    }
    health_map["workflow_studio"] = {
        "health": 0.85 if workflow_template.exists() else 0.4,
        "pulse": min(block_count // 2 + 20, 90),
        "alert": None if workflow_template.exists() else "编排工作室模板缺失",
        "data_class": "static",
    }
    health_map["pipeline_engine"] = {
        "health": _clamp(0.65 + min(pipeline_runs, 20) * 0.015),
        "pulse": min(pipeline_runs * 5 + 10, 100),
        "alert": f"今日成本 ¥{total_cost:.2f}" if total_cost > 10 else None,
        "data_class": "static",
    }
    health_map["dispatch_tower"] = {
        "health": 0.82 if dispatch_template.exists() else 0.4,
        "pulse": min(editing_projects * 4 + 10, 90),
        "alert": None if dispatch_template.exists() else "调度塔台模板缺失",
        "data_class": "static",
    }
    health_map["review_board"] = {
        "health": 0.82 if review_template.exists() else 0.4,
        "pulse": min(editing_projects * 4 + 10, 90),
        "alert": None if review_template.exists() else "审校板模板缺失",
        "data_class": "static",
    }
    # editing_board 剪辑板 · director_editing 主场（原 delivery 拆出）
    # 口径：用 review_editing/projects 下 json 计数（即实际的剪辑工程数）
    health_map["editing_board"] = {
        "health": 0.82 if editing_projects > 0 else 0.55,
        "pulse": min(editing_projects * 4 + 5, 90),
        "alert": None if editing_projects > 0 else "暂无剪辑工程样本",
        "data_class": "static",
    }
    # video_center 成片中心 · 视频回收/分发（原 delivery 的真正归属）
    video_center_svc = PROJECT_ROOT / "services" / "video_center_media.py"
    video_center_ok = video_center_svc.exists() and review_template.exists()
    health_map["video_center"] = {
        "health": 0.88 if video_center_ok else (0.65 if video_center_svc.exists() else 0.45),
        "pulse": min(editing_projects * 3 + 15, 80),
        "alert": None if video_center_ok else "成片中心链路未完全就绪",
        "data_class": "static",
    }
    # dazhi_console 大致总控 · 用户入口 + 四行口径绑定者
    dazhi_api_path = PROJECT_ROOT / "api" / "dazhi_endpoints.py"
    dazhi_sessions_dir = DATA_ROOT / "dazhi" / "sessions"
    dazhi_sessions = len(list(dazhi_sessions_dir.glob("*.json"))) if dazhi_sessions_dir.exists() else 0
    health_map["dazhi_console"] = {
        "health": _clamp(0.7 + (0.18 if dazhi_api_path.exists() else 0) + min(dazhi_sessions, 20) * 0.002),
        "pulse": min(dazhi_sessions * 2 + 20, 80),
        "alert": None if dazhi_api_path.exists() else "大致总控 API 缺失",
        "data_class": "session",
    }
    # plumber_workshop 管道工作坊 · EC-01 流水线执行错误链终点
    plumber_api_path = PROJECT_ROOT / "api" / "dazhi_plumber_tickets.py"
    plumber_tickets_file = DATA_ROOT / "dazhi" / "plumber_tickets.json"
    plumber_open_count = 0
    if plumber_tickets_file.exists():
        try:
            with plumber_tickets_file.open("r", encoding="utf-8") as _pf:
                _pdata = json.load(_pf) or {}
            _tickets = _pdata.get("tickets") if isinstance(_pdata, dict) else _pdata
            if isinstance(_tickets, list):
                plumber_open_count = sum(
                    1 for t in _tickets if isinstance(t, dict) and t.get("status") in ("open", "pending", "triaged")
                )
        except Exception:
            plumber_open_count = 0
    # 修单越多 health 越低：每条 open 单扣 3%，封顶扣 30%
    _plumber_penalty = min(plumber_open_count * 0.03, 0.3)
    health_map["plumber_workshop"] = {
        "health": _clamp((0.88 if plumber_api_path.exists() else 0.4) - _plumber_penalty),
        "pulse": min(plumber_open_count * 5 + 15, 90),
        "alert": (
            f"{plumber_open_count} 张待处理修单"
            if plumber_open_count > 3
            else (None if plumber_api_path.exists() else "管道工 API 缺失")
        ),
        "data_class": "event",
    }
    # meiyu_chuangxue 美育创学 · 未成年人业务支线（最严重漏账修补）
    meiyu_api_path = PROJECT_ROOT / "api" / "meiyu_endpoints.py"
    meiyu_data_dir = DATA_ROOT / "meiyu"
    meiyu_files = 0
    if meiyu_data_dir.exists():
        try:
            meiyu_files = sum(1 for _ in meiyu_data_dir.rglob("*.json"))
        except Exception:
            meiyu_files = 0
    _meiyu_base = 0.82 if meiyu_api_path.exists() else 0.45
    health_map["meiyu_chuangxue"] = {
        "health": _clamp(_meiyu_base + (0.05 if meiyu_files > 5 else 0)),
        "pulse": min(meiyu_files + 15, 70),
        "alert": None if meiyu_api_path.exists() else "美育创学 API 缺失",
        "data_class": "low_freq",
    }

    alert_count = len(log_alerts)
    recent_alerts = [a for a in log_alerts if a.get("alert_type") == "size_block"]
    log_health, log_alert = freshness_health_for_path(
        DATA_ROOT / "log_index.json",
        fresh_hours=30,
        base=0.82,
        data_class="batch",
    )
    health_map["audit_log"] = {
        "health": _clamp(log_health - min(len(recent_alerts) * 0.05, 0.2)),
        "pulse": min(alert_count + len(log_index), 100),
        "alert": log_alert,
        "data_class": "batch",
    }
    health_map["stats_aggregate"] = {
        "health": 1.0 if runtime_metrics_hist else None,
        "pulse": min(len(runtime_metrics_hist) * 5, 80),
        "alert": None if runtime_metrics_hist else "无运行时指标数据",
        "data_class": "batch",
    }
    # 2026-09-06 评分体检（ADR-0376）：短记忆探针改宿主感知。
    # 旧版只探 docs/_cursor_session/<today>.md（Cursor 时代路径，母仓 Qoder 宿主已停写），
    # 导致 session_memory 恒判假断供 0.35，并拖垮 evo_accumulate→session_memory 跨链桥。
    _sess_path = latest_session_memory_path()
    session_file = _sess_path if _sess_path is not None else (PROJECT_ROOT / "docs" / "_cursor_session" / f"{today_str}.md")
    session_health, session_alert = freshness_health_for_path(
        session_file,
        fresh_hours=12,
        base=0.8,
        data_class="session",
    )
    health_map["session_memory"] = {
        "health": session_health,
        "pulse": 50,
        "alert": session_alert,
        "data_class": "session",
    }
    health_map["funnel_memory"] = {
        "health": _clamp(max(session_health, 0.55 if log_count > 0 else 0.35)),
        "pulse": max(min(log_count, 100), 20 if session_file.exists() else 0),
        "alert": session_alert or (None if log_count > 0 else "会话漏斗投影缺失"),
        "data_class": "session",
    }
    system_state_file = DATA_ROOT / "agent_inbox" / "system_state.json"
    system_health, system_alert = freshness_health_for_path(
        system_state_file,
        fresh_hours=12,
        base=0.82,
        data_class="daemon",
    )
    health_map["system_state"] = {
        "health": system_health,
        "pulse": 55,
        "alert": system_alert,
        "data_class": "daemon",
    }
    # 2026-09-06 评分体检（ADR-0376）：可视化探针改指母仓真实天体仪资产。
    # 旧版探 human_review/web_ui/static/js/siqqis_kernel_feed.js（产品仓旧 UI，母仓不存在），
    # 天体仪明明活在 siqqis_core/admin_ui/js/orrery/*（14 个模块）却被判 0.4“可视化资产缺失”。
    orrery_asset_count = sum(1 for p in (PROJECT_ROOT / "siqqis_core" / "admin_ui" / "js" / "orrery").glob("*.js"))
    visualization_ok = orrery_asset_count >= 5
    if visualization_ok:
        orrery_ok = (PROJECT_ROOT / "siqqis_core" / "src" / "siqqis_core" / "services" / "kernel_orrery_service.py").exists()
        aux_cards = (
            PROJECT_ROOT / "king_console" / "web_ui" / "src" / "components" / "ObservabilityAuxCards.tsx"
        ).exists()
        vis_h = 0.76 + (0.08 if orrery_ok else 0) + (0.08 if aux_cards else 0)
        vis_h = max(0.0, min(1.0, vis_h))
    else:
        vis_h = 0.4
    health_map["sos_visualization"] = {
        "health": vis_h,
        "pulse": min(orrery_asset_count * 5, 60),
        "alert": None if visualization_ok else "天体仪前端资产缺失（siqqis_core/admin_ui/js/orrery）",
        "data_class": "static",
    }
    fb_health = round(max(0.0, 1.0 - len(recent_alerts) * 0.2), 3)
    health_map["feedback_loop"] = {
        "health": fb_health,
        "pulse": max(5, min(len(log_alerts) * 2, 80)),
        "alert": f"{len(recent_alerts)}个日志超限告警" if recent_alerts else None,
        "data_class": "evolution",
    }

    file_lines_check = next(
        (c for c in gov_check.get("checks", []) if c.get("check") == "file_lines"),
        {},
    )
    violations = file_lines_check.get("violations", [])
    block_files = sum(1 for v in violations if v.get("level") == "block")
    uncommitted_check = next(
        (c for c in gov_check.get("checks", []) if c.get("check") == "uncommitted_changes"),
        {},
    )
    uncommitted = uncommitted_check.get("count", 0)
    health_map["code_quality"] = {
        "health": _clamp(1.0 - block_files * 0.1 - len(violations) * 0.02),
        "pulse": min(len(violations) * 5, 80),
        "alert": f"{block_files}个文件超限" if block_files > 0 else None,
        "data_class": "daemon",
    }
    git_penalty = min(math.log1p(float(uncommitted)) * 0.04, 0.3)
    health_map["git_governance"] = {
        "health": _clamp(1.0 - git_penalty),
        "pulse": min(uncommitted * 5, 90),
        "alert": f"{uncommitted}个未提交文件" if uncommitted > 10 else None,
        "data_class": "daemon",
    }
    modules_711 = m711.get("modules", []) if isinstance(m711.get("modules", []), list) else []
    verify_scores = [(m.get("scores") or {}).get("self_verify") for m in modules_711 if isinstance(m, dict)]
    verify_scores = [float(v) for v in verify_scores if isinstance(v, (int, float))]
    verify_health = _clamp((sum(verify_scores) / len(verify_scores)) / 5) if verify_scores else 0.7
    health_map["test_coverage"] = {
        "health": verify_health,
        "pulse": int(verify_health * 100),
        "alert": None if verify_health >= 0.7 else "测试覆盖仍偏弱",
        "data_class": "daemon",
    }
    workflow_ci = PROJECT_ROOT / ".github" / "workflows"
    if workflow_ci.exists():
        wf_count = len(list(workflow_ci.glob("*.yml"))) + len(list(workflow_ci.glob("*.yaml")))
        cicd_h = max(0.0, min(0.95, 0.75 + wf_count * 0.05))
        cicd_pulse = min(15 + wf_count * 2, 40)
    else:
        cicd_h = 0.55
        cicd_pulse = 5
    health_map["cicd_pipeline"] = {
        "health": cicd_h,
        "pulse": cicd_pulse,
        "alert": None if workflow_ci.exists() else "未发现 CI 工作流目录",
        "data_class": "static",
    }
    # agent_router 智能体路由 · AC-16/17/18/19 全链
    agent_router_main = PROJECT_ROOT / "scripts" / "agent" / "agent_router.py"
    agent_router_dir = PROJECT_ROOT / "scripts" / "agent"
    agent_router_modules = 0
    if agent_router_dir.exists():
        try:
            agent_router_modules = sum(1 for p in agent_router_dir.glob("agent_router*.py") if p.is_file())
        except Exception:
            agent_router_modules = 0
    _ar_health = 0.92 if agent_router_modules >= 10 else (0.75 if agent_router_main.exists() else 0.4)
    health_map["agent_router"] = {
        "health": _ar_health,
        "pulse": min(agent_router_modules * 4 + 10, 90),
        "alert": None if agent_router_main.exists() else "agent_router 主入口缺失",
        "data_class": "static",
    }

    try:
        import psutil

        cpu = psutil.cpu_percent(interval=0.1)
        disk_path = "C:\\" if __import__("sys").platform == "win32" else "/"
        disk = psutil.disk_usage(disk_path).percent
    except Exception:
        cpu, disk = 50, 50

    health_map["local_compute"] = {
        "health": 1.0 if cpu <= 95 else _clamp(1.0 - (cpu - 95) / 5),
        "pulse": int(cpu),
        "alert": f"CPU {cpu:.0f}% 过载" if cpu > 95 else None,
        "data_class": "realtime",
    }
    health_map["database_infra"] = {
        "health": _check_status_health("db_health", default=0.75),
        "pulse": 40,
        "alert": None if _check_status_health("db_health", default=0.75) >= 0.8 else "数据库健康待关注",
        "data_class": "realtime",
    }
    health_map["storage_infra"] = {
        "health": 1.0 if disk <= 80 else _clamp(1.0 - (disk - 80) / 20),
        "pulse": int(disk),
        "alert": f"磁盘 {disk:.0f}% 告警" if disk > 85 else (f"磁盘 {disk:.0f}% 偏紧" if disk > 80 else None),
        "data_class": "realtime",
    }
    # 2026-09-06 评分体检（ADR-0376）：网络形态健康改表驱动。
    # 旧版硬编 (8001, 8099) 且分母写死 3：8001 属产品仓未部署、母仓真在形的
    # 8888/8100/5432 却不探 → 健度上限被结构性锁在 0.667（永远达不到 0.8）、infra 链抖动。
    _tbl = _deployment_table()
    _port_targets = _tbl.listening_port_targets() if _tbl is not None else []
    if not _port_targets:
        # 表不可用/无端口服务：保守回落到已知在形端口（宁吵勿默，不静默给满分）
        _port_targets = [{"name": "fallback_king_console_8099", "host": "127.0.0.1", "port": 8099}]
    _open_targets = [t for t in _port_targets if _local_port_open(int(t["port"]))]
    _down_names = ", ".join(f"{t['name']}:{t['port']}" for t in _port_targets if t not in _open_targets)
    network_health = _clamp(len(_open_targets) / max(len(_port_targets), 1))
    health_map["network_infra"] = {
        "health": network_health,
        "pulse": len(_open_targets) * 30,
        "alert": None if not _down_names else f"在形服务端口未开放：{_down_names}",
        "data_class": "realtime",
        "expected_ports": [{"name": t["name"], "port": t["port"]} for t in _port_targets],
    }

    def _row_in_intel_window(u: dict) -> bool:
        return bool(u.get("ts", "").startswith(today_str) and (u.get("task_type") or u.get("model")))

    raw_today_usage = [u for u in model_usage if _row_in_intel_window(u)]
    today_usage = [u for u in raw_today_usage if u.get("chain_health_eligible") is not False]
    if len(today_usage) < 8 and len(raw_today_usage) >= 8:
        today_usage = raw_today_usage
    model_calls = len(today_usage)
    fail_rows = [u for u in today_usage if u.get("success") is False and _has_model_usage_failure_evidence(u)]
    fp_counts = Counter((str(u.get("route") or ""), str(u.get("error") or "")[:160]) for u in fail_rows)
    model_errors_weighted = sum(min(c, INTEL_FAILURE_BURST_CAP) for c in fp_counts.values())
    model_errors_raw = len(fail_rows)
    model_err_rate = model_errors_weighted / max(model_calls, 1)
    intent_entries = [
        u
        for u in model_usage
        if "intent" in u.get("task_type", "").lower() or "classify" in u.get("task_type", "").lower()
    ]
    if intent_entries:
        success_rate = sum(1 for u in intent_entries if u.get("success", True)) / len(intent_entries)
        health_map["intent_classifier"] = {
            "health": round(success_rate, 3),
            "pulse": len(intent_entries),
            "alert": None,
            "data_class": "event",
        }
    else:
        # 2026-09-06 评分体检（ADR-0376）：无样本不得记满分（旧版 1.0 把断供伪装成健康）
        # L10 已接：正源在 PG chat.messages（get_intent_metrics_from_db），但 PG 查询不进 genome
        # 热路径 → 由 scripts/governance/refresh_intent_metrics_cache.py 低频写快照，本处只读快照。
        # 快照不存在/超 TTL/存储后端非 PG 时，health 仍为 None，但 alert 会指名真卡在哪个环节。
        health_map["intent_classifier"] = intent_metrics_signal()
    circuit_penalty = 0.0
    circuit_open = 0
    try:
        from services.model_router import get_circuit_state_snapshot

        _cs = get_circuit_state_snapshot()
        _provs = _cs.get("providers") or {}
        circuit_open = sum(1 for _k, e in _provs.items() if (e or {}).get("state") == "open")
        circuit_penalty = min(0.12, circuit_open * 0.04)
    except Exception:
        pass
    _mr_health = _clamp(1.0 - model_err_rate - circuit_penalty)
    _mr_alert = None
    if model_err_rate > 0.2:
        _mr_alert = f"错误率 {model_err_rate:.0%}"
    elif circuit_open > 0:
        _mr_alert = f"{circuit_open} 个 provider 断路器打开"
    health_map["model_router"] = {
        "health": _mr_health,
        "pulse": min(model_calls, 100),
        "alert": _mr_alert,
        "data_class": "event",
    }
    # 2026-09-06 评分体检（ADR-0376）：延迟健度改分层 SLO 口径。
    # 旧公式 1-(p50-500ms)/5000ms + 地板 0.2：母仓今日 14 条样本（daemon_llm/本地副脑、
    # p50≈10s、0 失败）被永久钉在 0.2 → 属度量错配非器官衰弱；失败率已由
    # model_router / model_health 承担，不重复计分。无样本→None（旧版给 1.0 满分）。
    _ie_rows = [
        u
        for u in today_usage
        if u.get("latency_ms", 0) > 0 and (u.get("success", True) or _has_model_usage_failure_evidence(u))
    ]
    _ie_health, _ie_meta = inference_latency_health(_ie_rows)
    health_map["inference_engine"] = {
        "health": _ie_health,
        "pulse": min(int(_ie_meta.get("samples") or 0), 100),
        "alert": None if _ie_health is not None else "推理延迟样本为空（断供，不计满分）",
        "data_class": "session",
        "latency_slo": _ie_meta,
    }

    token_entries = [u for u in today_usage if _unified_usage_token_total(u) > 0]
    token_signal = len(token_entries) / max(model_calls, 1)
    cost_signal = 1.0 if cost_lines else 0.6
    token_health = _clamp(0.45 + token_signal * 0.35 + cost_signal * 0.2)
    health_map["token_economy"] = {
        "health": token_health,
        "pulse": min(len(token_entries) * 4, 100),
        "alert": None if token_entries else "暂无 token 计量样本",
        "data_class": "session",
    }
    health_map["model_health"] = {
        "health": _clamp(1.0 - model_err_rate * 0.5),
        "pulse": min(model_calls, 80),
        "alert": f"今日{model_errors_raw}次调用失败" if model_errors_raw > 3 else None,
        "data_class": "session",
    }
    # 2026-09-06 评分体检（ADR-0376 L11）：旧实现读 services.model_call_monitor 的旧两桶
    # （按 122B 与 9701 frob 模型名判别），而双脑已归位 qwen3.8-max/flash、122B 已退休
    # → 两桶恒 0，该节点在任何日子都不可能出分（永久假断供）。
    # 现改由探针自算远端脉搏（详 _common_orrery.remote_model_pulse 里的取证注释）。
    health_map["remote_model_pulse"] = remote_model_pulse(model_usage)
    multimodal_entries = [
        u for u in model_usage if any(kw in u.get("task_type", "").lower() for kw in ("multimodal", "vision", "image"))
    ]
    if multimodal_entries:
        success_rate = sum(1 for u in multimodal_entries if u.get("success", True)) / len(multimodal_entries)
        health_map["multimodal_qc"] = {
            "health": round(success_rate, 3),
            "pulse": len(multimodal_entries),
            "alert": None,
            "data_class": "low_freq",
        }
    else:
        # 2026-09-06 评分体检（ADR-0376）：无样本→断供（旧版给 1.0 满分）
        health_map["multimodal_qc"] = {
            "health": None,
            "pulse": 0,
            "alert": "多模态质检样本为空（断供，不计满分）",
            "data_class": "low_freq",
        }

    all_healths = [v["health"] for v in health_map.values() if isinstance(v, dict) and v.get("health") is not None]
    avg_health = sum(all_healths) / len(all_healths) if all_healths else None
    alert_nodes = sum(1 for v in health_map.values() if v.get("alert"))
    health_map["siqqis"] = {
        "health": round(avg_health, 3) if avg_health is not None else None,
        "pulse": 75,
        "alert": f"{alert_nodes}个节点有告警" if alert_nodes > 3 else None,
        "data_class": "aggregate",
    }

    # 2026-09-06 评分体检（ADR-0376）：母仓不在形的器官一律投影 health=None + out_of_scope，
    # 不进链分母（未部署≠故障；证据逐条见 config/deployed_services.json.capability_nodes）。
    # 单一收口点：不逐个改上面 9 处探针，产品仓同码跑时只靠表区分形态。
    for _nid in list(health_map.keys()):
        if capability_out_of_scope(_nid):
            health_map[_nid] = {
                "health": None,
                "pulse": 0,
                "alert": "母仓形态不含此器官（deployed_services.capability_nodes）",
                "data_class": health_map[_nid].get("data_class", "static"),
                "out_of_scope": True,
                "scope_evidence": capability_out_of_scope_evidence(_nid),
            }

    chain_node_ids = {
        "intelligence": [
            "intent_classifier",
            "model_router",
            "inference_engine",
            "token_economy",
            "model_health",
            "remote_model_pulse",
            "multimodal_qc",
        ],
        "trust": ["runtime_gate", "gate_audit", "trust_protocol", "king_daemon", "process_isolation"],
        "cognitive": ["funnel_memory", "d_format", "block_index", "precise_read", "cognitive_adaptive"],
        "governance": [
            "eight_dim_eval",
            "gate_enforcement",
            "auto_repair",
            "trend_tracking",
            "auto_policy",
            "predictive_governance",
        ],
        "evolution": [
            "evo_perceive",
            "evo_evaluate",
            "evo_retrospect",
            "evo_suggest",
            "evo_approve",
            "evo_execute",
            "evo_verify",
            "evo_accumulate",
            "self_organization",
        ],
        # 2026-04-22 业务链 7→10 颗重构：删 vace_integration（已并入 OneTake 无独立实现）；
        # dispatch_console→dispatch_tower、review_center→review_board（对齐 business_*.mdc 塔台/板 口径）；
        # delivery 拆成 editing_board（director_editing 主场）+ video_center（成片回流）；
        # 新增 dazhi_console / plumber_workshop / meiyu_chuangxue 三颗业务 agent 主场卫星。
        "business": [
            "creative_center",
            "workflow_studio",
            "pipeline_engine",
            "dispatch_tower",
            "review_board",
            "editing_board",
            "video_center",
            "dazhi_console",
            "plumber_workshop",
            "meiyu_chuangxue",
        ],
        "observable": [
            "audit_log",
            "stats_aggregate",
            "session_memory",
            "system_state",
            "sos_visualization",
            "feedback_loop",
        ],
        "dev": ["code_quality", "git_governance", "test_coverage", "cicd_pipeline", "agent_router"],
        "infra": ["local_compute", "database_infra", "storage_infra", "network_infra"],
    }
    for chain_id, cap_ids in chain_node_ids.items():
        # 2026-09-06 评分体检（ADR-0376）：链分只由「在形且有数据」的成员均值，
        # 并把覆盖度/断供数显式暴露到 meta——旧实现默默排除 None 成员，
        # 导致演化链 8/9 器官无数据反而算出 0.88 高分（断供被算成健康）。
        in_scope = [c for c in cap_ids if not health_map.get(c, {}).get("out_of_scope")]
        scored = [c for c in in_scope if c in health_map and health_map[c]["health"] is not None]
        cap_healths = [health_map[c]["health"] for c in scored]
        chain_avg = sum(cap_healths) / len(cap_healths) if cap_healths else None
        chain_alerts = sum(1 for c in in_scope if health_map.get(c, {}).get("alert"))
        n_blind = len(in_scope) - len(scored)
        n_oos = len(cap_ids) - len(in_scope)
        # 2026-09-19 W3：分母改「在形成员」——out_of_scope 成员按设计不在母仓形态，
        # 把设计缺位算进覆盖率会让该类链永久低覆盖假警（business 1/10 实为 1/1 满分）。
        # 不可见面仍由 n_out_of_scope / n_members / n_blind 三字段明示，不掩信息。
        coverage = round(len(scored) / max(len(in_scope), 1), 3)
        if chain_avg is None:
            if not in_scope:
                _na_reason = f"全 {len(cap_ids)} 个器官均不在母仓形态"
            else:
                _na_reason = f"在形 {len(in_scope)} 个器官均无数据（断供）"
            alert = f"九链 N/A：{_na_reason}"
        elif n_blind:
            _tail = f"；{n_blind} 个在形器官无数据未计入均值" if n_blind else ""
            alert = (f"{chain_alerts}个能力节点告警{_tail}" if chain_alerts else f"{n_blind} 个在形器官无数据未计入均值")
        else:
            alert = f"{chain_alerts}个能力节点告警" if chain_alerts > 0 else None
        health_map[f"chain_{chain_id}"] = {
            "health": round(chain_avg, 3) if chain_avg is not None else None,
            "pulse": int(sum(health_map.get(c, {}).get("pulse", 0) for c in cap_ids) / max(len(cap_ids), 1)),
            "alert": alert,
            "data_class": "aggregate",
            "coverage": coverage,
            "n_scored": len(scored),
            "n_in_scope": len(in_scope),
            "n_members": len(cap_ids),
            "n_out_of_scope": n_oos,
            "n_blind": n_blind,
        }

    stab = checks.get("chain_execution_stability") or {}
    mc = int(stab.get("missing_core", 0) or 0)
    if mc > 0:
        reasons = stab.get("missing_core_reasons") or []
        tail = "; ".join(str(x) for x in reasons[:6]) if reasons else f"execution_stability 缺核 {mc} 条"
        cg_key = "chain_governance"
        cg = dict(health_map.get(cg_key) or {})
        try:
            prev_h = float(cg["health"]) if cg.get("health") is not None else 0.55
        except (TypeError, ValueError):
            prev_h = 0.55
        nh = min(prev_h, 0.42)
        old_a = cg.get("alert")
        new_a = str(tail)[:140]
        if old_a:
            new_a = f"{new_a} | {str(old_a)[:50]}"
        cg["health"] = round(nh, 3)
        cg["alert"] = new_a[:160]
        cg.setdefault("data_class", "daemon")
        health_map[cg_key] = cg

    return health_map
