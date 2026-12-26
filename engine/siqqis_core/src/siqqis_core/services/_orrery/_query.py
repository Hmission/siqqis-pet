"""天体仪观测查询编层：KG 遥测/诊断彗星/星图数据装配。
"""

def _kg_freshness_from_age(age_hours: float | None) -> str:
    if age_hours is None:
        return "unknown"
    if age_hours <= 24:
        return "fresh"
    return "stale"


def _build_kg_telemetry(situation: dict | None = None, *, star_limit: int = 10, link_limit: int = 24) -> Dict[str, Any]:
    """KG 遥测 — PERF-KG-FULLGUARD-04 (2026-06-05): 读 kg_metrics.json (2.5KB) 取聚合指标，
    不再加载全量 knowledge_graph.json (1.55GB)。siqqis 天体仪仅需聚合计数，不需逐节点遍历。
    """
    telemetry = _empty_kg_telemetry()
    situation = situation if isinstance(situation, dict) else {}

    # ── PERF-KG-FULLGUARD-04: 读 kg_metrics.json 替代全量 KG ──
    metrics_path = DATA_ROOT / "kg_metrics.json"
    metrics = _safe_read_json(metrics_path)
    if not metrics or not isinstance(metrics, dict):
        return telemetry

    counts = metrics.get("counts") if isinstance(metrics.get("counts"), dict) else {}
    node_count = int(counts.get("node_count", 0) or 0)
    edge_count = int(counts.get("edge_count", 0) or 0)
    if node_count == 0 and edge_count == 0:
        return telemetry

    node_types = dict(counts.get("node_types") or {})
    relation_types = dict(counts.get("relation_types") or {})

    # freshness
    freshness_info = metrics.get("freshness") if isinstance(metrics.get("freshness"), dict) else {}
    freshness = str(freshness_info.get("status") or "unknown")
    built_at = str(freshness_info.get("built_at") or metrics.get("built_at") or "")

    telemetry["source"]["sourceTier"] = "kg_metrics"
    telemetry["source"]["builtAt"] = built_at
    telemetry["source"]["freshness"] = freshness

    # shape / trust
    shape_info = metrics.get("shape") if isinstance(metrics.get("shape"), dict) else {}
    shape_summary = shape_info.get("summary") if isinstance(shape_info.get("summary"), dict) else {}
    three_iron = shape_info.get("three_iron_gates") if isinstance(shape_info.get("three_iron_gates"), dict) else {}

    edge_missing_count = int(shape_summary.get("edge_missing_count", 0) or 0)
    # 从 three_iron_gates 聚合 missing 数
    iron_gaps = {"traceable": 0, "verifiable": 0, "accountable": 0}
    for gate_key, gate_data in three_iron.items():
        if isinstance(gate_data, dict):
            normalized = gate_key.replace("可追溯", "traceable").replace("可验证", "verifiable").replace("可问责", "accountable")
            if normalized in iron_gaps:
                iron_gaps[normalized] = int(gate_data.get("missing", 0) or 0)
    gap_total = sum(iron_gaps.values())

    shape_conforms = bool(shape_info.get("conforms")) or (edge_missing_count == 0 and gap_total == 0)
    preflight = "pass"
    if edge_missing_count > 0 or gap_total > 0:
        preflight = "warn"
    if edge_missing_count > 20 or gap_total > 40:
        preflight = "fail"
    if node_count == 0:
        preflight = "unknown"

    telemetry["graph"] = {
        "nodes": node_count,
        "edges": edge_count,
        "nodeTypes": node_types,
        "relationFamilies": relation_types,
        "orphanNodes": 0,   # kg_metrics 不记录孤立节点数，前端兜底 0
        "missingOwner": int(metrics.get("governance", {}).get("gap_count", 0) or 0) if isinstance(metrics.get("governance"), dict) else 0,
    }

    telemetry["trust"] = {
        "shapeConforms": shape_conforms,
        "edgeMissingCount": edge_missing_count,
        "threeIronGaps": iron_gaps,
        "preflightVerdict": preflight,
    }

    # celestial: star/link samples 需遍历全图计算 degree，kg_metrics 无法提供
    # siqqis 天体仪已兼容空数组（降级显示）
    missing_owner = int(telemetry["graph"]["missingOwner"])
    weather_events: List[Dict[str, Any]] = []
    if freshness == "stale":
        weather_events.append({
            "id": "kg_stale", "kind": "stale", "severity": "warning",
            "label": "KG 快照已过期", "drilldownMode": "status",
        })
    if edge_missing_count > 0:
        weather_events.append({
            "id": "kg_shape_fail", "kind": "shape_fail", "severity": "critical",
            "label": f"发现 {edge_missing_count} 条坏边", "drilldownMode": "governance",
        })
    if preflight in {"warn", "fail"}:
        weather_events.append({
            "id": "kg_preflight_" + preflight, "kind": "preflight_fail",
            "severity": "warning" if preflight == "warn" else "critical",
            "label": f"KG preflight: {preflight}", "drilldownMode": "approval",
        })
    if missing_owner > 0:
        weather_events.append({
            "id": "kg_owner_gap", "kind": "owner_gap", "severity": "warning",
            "label": f"{missing_owner} 个节点缺 owner", "drilldownMode": "governance",
        })

    telemetry["celestial"] = {
        "starSamples": [],
        "linkSamples": [],
        "weatherEvents": weather_events,
    }
    return telemetry


def _module_to_orrery_capability(module_id: str, node_ids: set[str]) -> str:
    mapped = _MODULE_TO_ORRERY_CAPABILITY.get(module_id, module_id)
    return mapped if mapped in node_ids else ""


def _build_orrery_registration_audit(
    nodes: List[Dict[str, Any]],
    links: List[Dict[str, Any]],
    chains: Dict[str, Any],
) -> Dict[str, Any]:
    node_ids = {str(n.get("id") or "") for n in nodes if isinstance(n, dict)}
    planet_ids = sorted(
        str(link.get("target") or "")
        for link in links
        if link.get("source") == "siqqis" and str(link.get("target") or "").startswith("chain_")
    )
    satellite_ids = sorted(
        str(n.get("id") or "")
        for n in nodes
        if n.get("group") not in {"center"} and not str(n.get("id") or "").startswith("chain_")
    )
    by_chain: Dict[str, int] = {}
    for node in nodes:
        nid = str(node.get("id") or "")
        group = str(node.get("group") or "")
        if not nid or nid.startswith("chain_") or group == "center":
            continue
        by_chain[group] = by_chain.get(group, 0) + 1

    cross_links = [link for link in links if link.get("cross")]
    bridge_types: Counter[str] = Counter(str(link.get("type") or "unknown") for link in cross_links)
    cross_pairs = {(str(link.get("source") or ""), str(link.get("target") or "")) for link in cross_links}

    report = _safe_read_json(DATA_ROOT / "module_knowledge_report.json")
    modules = report.get("modules") if isinstance(report.get("modules"), list) else []
    mapped_modules: List[Dict[str, Any]] = []
    unmapped_modules: List[Dict[str, Any]] = []
    suggested_bridges: List[Dict[str, Any]] = []
    seen_suggestions = set()

    for module in modules:
        if not isinstance(module, dict):
            continue
        module_id = str(module.get("module_id") or "").strip()
        if not module_id:
            continue
        mapped = _module_to_orrery_capability(module_id, node_ids)
        item = {
            "moduleId": module_id,
            "displayName": str(module.get("display_name") or module_id),
            "tier": str(module.get("tier") or "unknown"),
        }
        if mapped:
            item["registeredAs"] = mapped
            mapped_modules.append(item)
        else:
            unmapped_modules.append(item)

        deps = module.get("deps_out") if isinstance(module.get("deps_out"), list) else []
        for dep in deps:
            if not isinstance(dep, dict):
                continue
            target_id = str(dep.get("target") or "").strip()
            src_cap = mapped
            tgt_cap = _module_to_orrery_capability(target_id, node_ids)
            if not src_cap or not tgt_cap or src_cap == tgt_cap:
                continue
            key = (src_cap, tgt_cap)
            if key in cross_pairs or key in seen_suggestions:
                continue
            seen_suggestions.add(key)
            suggested_bridges.append(
                {
                    "source": src_cap,
                    "target": tgt_cap,
                    "relation": "module_dependency",
                    "sourceModule": module_id,
                    "targetModule": target_id,
                    "weight": int(dep.get("weight") or 0),
                }
            )
            if len(suggested_bridges) >= 12:
                break

    suggested_satellites = [
        {
            "moduleId": item["moduleId"],
            "displayName": item["displayName"],
            "tier": item["tier"],
            "suggestedChain": "business" if item["tier"] == "business" else "dev",
        }
        for item in unmapped_modules[:8]
    ]

    return {
        "schema": ORRERY_REGISTRATION_SCHEMA,
        "planetPolicy": "fixed_top_level_chains",
        "newPlanetRequired": False,
        "newPlanetReason": "现有 9 条顶层链覆盖智能、信任、认知、治理、演化、业务、可观测、开发、基础设施；新增模块先注册为卫星。",
        "planets": {
            "registered": len(planet_ids),
            "ids": planet_ids,
            "expected": sorted(f"chain_{chain_id}" for chain_id in chains.keys()),
        },
        "satellites": {
            "registered": len(satellite_ids),
            "byChain": by_chain,
            "idsSample": satellite_ids[:24],
        },
        "bridges": {
            "registered": len(cross_links),
            "types": dict(bridge_types),
        },
        "audit": {
            "externalModules": len(modules),
            "mappedModules": mapped_modules[:16],
            "unmappedModules": unmapped_modules[:16],
            "suggestedSatellites": suggested_satellites,
            "suggestedBridges": suggested_bridges,
        },
    }


def _build_living_711_projection() -> Dict[str, Any]:
    payload = _safe_read_json(DATA_ROOT / "governance" / "711_maturity_scores.json")
    avg = payload.get("average_percentage")
    if avg is None:
        avg = payload.get("avg_pct")
    try:
        overall = round(float(avg), 1)
    except (TypeError, ValueError):
        overall = None

    modules = payload.get("modules") if isinstance(payload.get("modules"), list) else []
    weak = []
    for module in modules:
        if not isinstance(module, dict):
            continue
        try:
            pct = float(module.get("percentage"))
        except (TypeError, ValueError):
            continue
        if pct < 90:
            weak.append(
                {
                    "moduleId": str(module.get("module_id") or ""),
                    "label": str(module.get("module_id") or "unknown"),
                    "percentage": round(pct, 1),
                    "owner": str(module.get("owner") or ""),
                }
            )

    if overall is None:
        posture = "unknown"
    elif overall >= 95 and not weak:
        posture = "stable"
    elif overall >= 85:
        posture = "watch"
    else:
        posture = "alert"

    events = [
        {
            "id": f"living711_{item['moduleId']}",
            "kind": "living_711_watch",
            "severity": "warning" if item["percentage"] >= 80 else "critical",
            "label": f"{item['label']} 711 {item['percentage']}%",
            "drilldownMode": "governance",
        }
        for item in weak[:4]
    ]
    if not events and overall is not None:
        events.append(
            {
                "id": "living711_stable",
                "kind": "living_711_stable",
                "severity": "info",
                "label": f"711 平均 {overall}%",
                "drilldownMode": "status",
            }
        )

    return {
        "schema": LIVING_711_PROJECTION_SCHEMA,
        "overall": overall,
        "posture": posture,
        "weakModules": weak[:8],
        "events": events,
        "source": "data/governance/711_maturity_scores.json",
    }


def _band(score: float | None, *, low: float, high: float, labels: tuple[str, str, str], unknown: str) -> str:
    if score is None:
        return unknown
    if score >= high:
        return labels[2]
    if score >= low:
        return labels[1]
    return labels[0]


def _chain_pulse_lookup(genome: dict) -> Dict[str, int]:
    pulses: Dict[str, int] = {}
    for node in genome.get("nodes", []) or []:
        if not isinstance(node, dict):
            continue
        node_id = str(node.get("id") or "")
        if not node_id.startswith("chain_"):
            continue
        chain_group = str(node.get("group") or node_id.replace("chain_", "", 1))
        try:
            pulses[chain_group] = int(node.get("pulse") or 0)
        except (TypeError, ValueError):
            pulses[chain_group] = 0
    return pulses


def _build_chain_tides(
    situation: dict | None = None,
    *,
    kg_telemetry: dict | None = None,
    living_711_projection: dict | None = None,
) -> Dict[str, Any]:
    situation = situation if isinstance(situation, dict) else {}
    kg_telemetry = kg_telemetry if isinstance(kg_telemetry, dict) else {}
    living_711_projection = living_711_projection if isinstance(living_711_projection, dict) else {}

    try:
        genome = build_capability_genome()
    except Exception:
        genome = {"nodes": [], "links": []}

    chain_scores = compute_chain_scores_ssot(genome)
    chain_pulses = _chain_pulse_lookup(genome)
    score_keys = sorted(chain_scores.keys())

    trust = kg_telemetry.get("trust") if isinstance(kg_telemetry.get("trust"), dict) else {}
    celestial = kg_telemetry.get("celestial") if isinstance(kg_telemetry.get("celestial"), dict) else {}
    weather_events = celestial.get("weatherEvents") if isinstance(celestial.get("weatherEvents"), list) else []
    living_posture = str(living_711_projection.get("posture") or "unknown")
    recent_executions = int(situation.get("recent_execution_count", 0) or 0)
    active_alerts = int((situation.get("health") or {}).get("active_alerts", 0) or 0)

    preflight = str(trust.get("preflightVerdict") or "unknown")
    source_tier = "full"
    if not score_keys:
        source_tier = "unknown"
    elif preflight in {"unknown", "fail"}:
        source_tier = "partial"

    chains: List[Dict[str, Any]] = []
    for chain_group in score_keys:
        score_payload = chain_scores.get(chain_group) or {}
        raw_health = score_payload.get("score")
        try:
            health_score = float(raw_health) if raw_health is not None else None
        except (TypeError, ValueError):
            health_score = None

        pulse = chain_pulses.get(chain_group, 0)
        load_score = min(100.0, round(float(pulse) * 8.0, 1))

        risk_score = 100.0 - (health_score if health_score is not None else 50.0)
        if preflight in {"warn", "fail"}:
            risk_score = min(100.0, risk_score + 12.0)
        if score_payload.get("blind"):
            risk_score = min(100.0, risk_score + 20.0)
        if active_alerts > 0:
            risk_score = min(100.0, risk_score + min(15.0, active_alerts * 2.0))
        risk_score = round(max(0.0, risk_score), 1)

        reward_score = 50.0
        if health_score is not None:
            reward_score = min(100.0, max(0.0, 35.0 + health_score * 0.5))
        if living_posture == "stable":
            reward_score = min(100.0, reward_score + 12.0)
        elif living_posture == "alert":
            reward_score = max(0.0, reward_score - 18.0)
        reward_score = round(reward_score, 1)

        evolution_score = min(100.0, round(30.0 + min(40.0, recent_executions * 4.0), 1))
        if chain_group == "evolution":
            evolution_score = min(100.0, evolution_score + 18.0)
        if living_posture in {"watch", "alert"}:
            evolution_score = min(100.0, evolution_score + 8.0)

        events: List[Dict[str, Any]] = []
        if risk_score >= 70:
            events.append(
                {
                    "id": f"{chain_group}_risk_watch",
                    "kind": "chain_risk_watch",
                    "severity": "critical" if risk_score >= 85 else "warning",
                    "label": f"{chain_group} 风险上升 {risk_score}%",
                    "drilldownMode": "governance",
                }
            )
        if reward_score >= 75:
            events.append(
                {
                    "id": f"{chain_group}_reward_hot",
                    "kind": "chain_reward_hot",
                    "severity": "info",
                    "label": f"{chain_group} 价值升温 {reward_score}%",
                    "drilldownMode": "status",
                }
            )
        if evolution_score >= 75:
            events.append(
                {
                    "id": f"{chain_group}_evolution_active",
                    "kind": "chain_evolution_active",
                    "severity": "info",
                    "label": f"{chain_group} 演化活跃 {evolution_score}%",
                    "drilldownMode": "impact",
                }
            )
        if not events and weather_events:
            events.append(
                {
                    "id": f"{chain_group}_weather_link",
                    "kind": "chain_weather_hint",
                    "severity": "info",
                    "label": f"{chain_group} 关注 KG 天气联动",
                    "drilldownMode": "status",
                }
            )

        chains.append(
            {
                "chainId": f"chain_{chain_group}",
                "group": chain_group,
                "health": {
                    "score": round(health_score, 1) if health_score is not None else 0.0,
                    "band": _band(
                        health_score, low=60.0, high=80.0, labels=("critical", "watch", "healthy"), unknown="unknown"
                    ),
                },
                "load": {
                    "score": load_score,
                    "band": _band(load_score, low=35.0, high=70.0, labels=("low", "medium", "high"), unknown="unknown"),
                },
                "risk": {
                    "score": risk_score,
                    "band": _band(risk_score, low=35.0, high=70.0, labels=("low", "medium", "high"), unknown="unknown"),
                },
                "reward": {
                    "score": reward_score,
                    "band": _band(reward_score, low=40.0, high=75.0, labels=("cold", "warm", "hot"), unknown="unknown"),
                },
                "evolution": {
                    "score": evolution_score,
                    "band": _band(
                        evolution_score, low=45.0, high=75.0, labels=("steady", "active", "surging"), unknown="unknown"
                    ),
                },
                "events": events[:3],
            }
        )

    return {
        "schema": CHAIN_TIDES_SCHEMA,
        "sourceTier": source_tier,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "chains": chains[:9],
    }


def _build_diagnostic_inspections(limit: int = 3) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """把天眼结构化诊断折成诊断彗星；明细仍归 drawer/天眼端点。"""
    decoupling = _safe_read_json(DATA_ROOT / "governance" / "decoupling_metrics.json")
    system_state = _safe_read_json(DATA_ROOT / "agent_inbox" / "system_state.json")
    maturity = _safe_read_json(DATA_ROOT / "governance" / "711_maturity_scores.json")
    self_desc = _safe_read_json(DATA_ROOT / "governance" / "self_description_coverage.json")

    diagnostics: List[Dict[str, Any]] = []
    reverse_deps = decoupling.get("reverse_dependency_violations", [])
    if reverse_deps:
        diagnostics.append(
            {
                "id": "reverse_deps",
                "severity": "warning" if len(reverse_deps) <= 10 else "high",
                "label": f"{len(reverse_deps)} 条反向依赖违规",
                "count": len(reverse_deps),
                "source": "data/governance/decoupling_metrics.json",
            }
        )

    log_warnings = system_state.get("log_warnings", [])
    if log_warnings:
        diagnostics.append(
            {
                "id": "log_health",
                "severity": "warning",
                "label": f"{len(log_warnings)} 个日志告警",
                "count": len(log_warnings),
                "source": "data/agent_inbox/system_state.json",
            }
        )

    modules = maturity.get("modules", [])
    low_score_modules = [m for m in modules if m.get("percentage", 100) < 80]
    if low_score_modules:
        diagnostics.append(
            {
                "id": "low_maturity",
                "severity": "warning",
                "label": f"{len(low_score_modules)} 个模块 711 < 80%",
                "count": len(low_score_modules),
                "source": "data/governance/711_maturity_scores.json",
            }
        )

    desc_missing = int(self_desc.get("missing_count", 0) or 0)
    if desc_missing > 20:
        diagnostics.append(
            {
                "id": "self_desc_gap",
                "severity": "info",
                "label": f"{desc_missing} 个文件缺失自描述",
                "count": desc_missing,
                "source": "data/governance/self_description_coverage.json",
            }
        )

    phase_by_severity = {
        "critical": "active",
        "high": "active",
        "error": "active",
        "warning": "incoming",
        "warn": "incoming",
        "info": "incoming",
    }
    now_iso = datetime.now(timezone.utc).isoformat()
    inspections: List[Dict[str, Any]] = []
    for item in diagnostics[:limit]:
        severity = str(item.get("severity") or "info").lower()
        diag_id = str(item.get("id") or "diagnostic")
        inspections.append(
            {
                "id": f"diagnostic_{diag_id}",
                "label": item.get("label") or diag_id,
                "phase": phase_by_severity.get(severity, "incoming"),
                "source": item.get("source", "skyeye/diagnostics"),
                "source_path": item.get("source", "skyeye/diagnostics"),
                "time_field": "generated_at",
                "freshness_basis": "diagnostic_signal_present",
                "timestamp": now_iso,
                "event_key": f"diagnostic:{diag_id}:{severity}:{item.get('count', 0)}",
                "severity": severity,
                "color": _diagnostic_color(severity),
            }
        )
    return diagnostics, inspections


def build_orrery_live_payload(situation: dict | None = None) -> Dict[str, Any]:
    """页面天体仪统一 live payload：治理、告警、执行活跃度、彗星事件、本体感觉。"""
    situation = situation if isinstance(situation, dict) else {}
    governance = load_north_star_governance()
    maturity = load_north_star_711()
    executions = _recent_execution_activity()
    core_pulse = _read_core_pulse()
    cognitive_base = _build_cmb_density(situation)
    diagnostics, diagnostic_inspections = _build_diagnostic_inspections()
    kg_telemetry = _build_kg_telemetry(situation)
    living_711_projection = _build_living_711_projection()
    chain_tides = _build_chain_tides(
        situation,
        kg_telemetry=kg_telemetry,
        living_711_projection=living_711_projection,
    )

    retro_ts, retro_source = _latest_retro_timestamp()
    governance_ts, governance_source = _latest_governance_timestamp()
    evolution_ts, evolution_source = _latest_evolution_timestamp()

    inspections: List[Dict[str, Any]] = []
    for inspection_id, ts_value, source in (
        ("retro", retro_ts, retro_source),
        ("governance", governance_ts, governance_source),
        ("evolution", evolution_ts, evolution_source),
    ):
        payload = _build_inspection_payload(inspection_id, ts_value, source)
        if payload:
            inspections.append(payload)
    inspections.extend(diagnostic_inspections)

    brief_governance = situation.get("governance") or {}
    brief_health = situation.get("health") or {}
    attention_items = governance.get("attention_items") or []
    main_bridge_index = read_main_bridge_index_projection()
    alerts = max(
        int(brief_health.get("active_alerts", 0) or 0),
        len(attention_items),
    )
    return {
        "governanceScore": brief_governance.get("score") or governance.get("score", 0) or 0,
        "health711": maturity.get("avg_pct", (situation.get("711_maturity") or {}).get("avg_pct", 0)) or 0,
        "alerts": alerts,
        "recentExecutions": int(executions.get("count", 0) or 0),
        "blockCount": int(executions.get("count", 0) or 0),
        "inboxPending": int(situation.get("inbox_pending", 0) or 0),
        "modelsOnline": int(situation.get("models_online", 0) or 0),
        "inspections": inspections,
        "mainBridgeIndex": {
            "status": main_bridge_index.get("status", "unknown"),
            "liveMissingIndices": main_bridge_index.get("live_missing_indices", []),
            "snapshot": main_bridge_index.get("snapshot", {}),
            "sourcePath": main_bridge_index.get("source_path", ""),
            "sourceKind": main_bridge_index.get("source_kind", "missing"),
        },
        "corePulse": core_pulse,
        "cmbDensity": cognitive_base["density"],
        "cognitiveBase": cognitive_base,
        "diagnostics": diagnostics,
        "kgTelemetry": kg_telemetry,
        "living711Projection": living_711_projection,
        "chainTides": chain_tides,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "sources": {
            "retro": retro_source or ORRERY_INSPECTION_SPECS["retro"]["source"],
            "governance": governance_source or ORRERY_INSPECTION_SPECS["governance"]["source"],
            "evolution": evolution_source or ORRERY_INSPECTION_SPECS["evolution"]["source"],
        },
        "sourceContracts": {
            inspection_id: {
                "source_path": source_value or ORRERY_INSPECTION_SPECS[inspection_id]["source"],
                "time_field": ORRERY_INSPECTION_SPECS[inspection_id].get("time_field", "timestamp"),
                "freshness_basis": ORRERY_INSPECTION_SPECS[inspection_id].get("freshness_basis", "unknown"),
            }
            for inspection_id, source_value in (
                ("retro", retro_source),
                ("governance", governance_source),
                ("evolution", evolution_source),
            )
        },
    }
