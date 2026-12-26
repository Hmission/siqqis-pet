"""天体仪能力图谱构件：九链×能力节点×成熟度的静态基因组定义。
"""

def build_capability_genome() -> dict:
    """构建系统能力图谱：九条链路 × 能力节点 × 成熟度。"""
    chain_colors = {
        "intelligence": "#f97316",
        "trust": "#22c55e",
        "cognitive": "#3b82f6",
        "governance": "#f59e0b",
        "evolution": "#a855f7",
        "business": "#ec4899",
        "observable": "#06b6d4",
        "dev": "#eab308",
        "infra": "#94a3b8",
    }
    status_colors = {
        "mature": "#22c55e",
        "emerging": "#f59e0b",
        "vision": "#374151",
    }

    nodes = [
        {
            "id": "siqqis",
            "name": "硅炁",
            "group": "center",
            "status": "mature",
            "val": 30,
            "color": "#8b5cf6",
            "desc": "SIQQIS_CORE聚变演化链路内核",
        }
    ]
    links: List[Dict[str, Any]] = []

    chains = {
        "intelligence": {
            "name": "智能链",
            "desc": "意图分类→模型路由→推理执行→token经济→健康监控",
            "capabilities": [
                {"id": "intent_classifier", "name": "意图分类器", "status": "emerging"},
                {"id": "model_router", "name": "模型路由器", "status": "mature"},
                {"id": "inference_engine", "name": "推理引擎", "status": "emerging"},
                {"id": "token_economy", "name": "Token经济", "status": "mature"},
                {"id": "model_health", "name": "模型健康度", "status": "emerging"},
                {"id": "remote_model_pulse", "name": "远端模型脉搏", "status": "emerging"},
                {"id": "multimodal_qc", "name": "多模态质检", "status": "vision"},
            ],
        },
        "trust": {
            "name": "信任链",
            "desc": "gate→route→execute→return→governance",
            "capabilities": [
                {"id": "runtime_gate", "name": "运行时门禁", "status": "mature"},
                {"id": "gate_audit", "name": "门禁审计", "status": "mature"},
                {"id": "trust_protocol", "name": "信任链协议", "status": "mature"},
                {"id": "king_daemon", "name": "守护进程", "status": "mature"},
                {"id": "process_isolation", "name": "进程隔离", "status": "mature"},
            ],
        },
        "cognitive": {
            "name": "认知链",
            "desc": "漏斗记忆→D-FORMAT→块索引→精确读取",
            "capabilities": [
                {"id": "funnel_memory", "name": "漏斗记忆", "status": "mature"},
                {"id": "d_format", "name": "D-FORMAT压缩", "status": "mature"},
                {"id": "block_index", "name": "块索引", "status": "mature"},
                {"id": "precise_read", "name": "精确定位", "status": "mature"},
                {"id": "cognitive_adaptive", "name": "认知自适应 · 九维记忆总线", "status": "emerging"},
            ],
        },
        "governance": {
            "name": "治理链",
            "desc": "8维评估→门禁执法→自动修复→趋势预警→自动策略→预见性治理",
            "capabilities": [
                {"id": "eight_dim_eval", "name": "8维评估", "status": "mature"},
                {"id": "gate_enforcement", "name": "门禁执法", "status": "mature"},
                {"id": "auto_repair", "name": "自动修复", "status": "mature"},
                {"id": "trend_tracking", "name": "趋势追踪", "status": "emerging"},
                {"id": "auto_policy", "name": "自动策略生成", "status": "emerging"},
                {"id": "predictive_governance", "name": "预见性治理", "status": "emerging"},
            ],
        },
        "evolution": {
            "name": "演化链",
            "desc": "感知→评估→复盘→建议→审批→执行→验证→积累",
            "capabilities": [
                {"id": "evo_perceive", "name": "感知", "status": "mature"},
                {"id": "evo_evaluate", "name": "评估", "status": "mature"},
                {"id": "evo_retrospect", "name": "复盘", "status": "mature"},
                {"id": "evo_suggest", "name": "进化建议", "status": "mature"},
                {"id": "evo_approve", "name": "人在回路审批", "status": "mature"},
                {"id": "evo_execute", "name": "执行变更", "status": "mature"},
                {"id": "evo_verify", "name": "效果验证", "status": "emerging"},
                {"id": "evo_accumulate", "name": "知识积累", "status": "mature"},
                {"id": "self_organization", "name": "自组织网络", "status": "vision"},
            ],
        },
        "business": {
            "name": "业务链",
            "desc": "创编→编排→管线→调度塔台→审校板→剪辑板→成片中心；大致总控串用户入口；管道工作坊闭错误环；美育创学并入未成年人支线",
            "capabilities": [
                {"id": "creative_center", "name": "创编中心", "status": "mature"},
                {"id": "workflow_studio", "name": "编排工作室", "status": "mature"},
                {"id": "pipeline_engine", "name": "管线引擎", "status": "mature"},
                {"id": "dispatch_tower", "name": "调度塔台", "status": "mature"},
                {"id": "review_board", "name": "审校板", "status": "mature"},
                {"id": "editing_board", "name": "剪辑板", "status": "mature"},
                {"id": "video_center", "name": "成片中心", "status": "emerging"},
                {"id": "dazhi_console", "name": "大致总控", "status": "mature"},
                {"id": "plumber_workshop", "name": "管道工作坊", "status": "mature"},
                {"id": "meiyu_chuangxue", "name": "美育创学", "status": "emerging"},
            ],
        },
        "observable": {
            "name": "可观测链",
            "desc": "审计日志→统计聚合→可视化→反馈闭环",
            "capabilities": [
                {"id": "audit_log", "name": "审计日志", "status": "mature"},
                {"id": "stats_aggregate", "name": "统计聚合", "status": "mature"},
                {"id": "session_memory", "name": "会话记忆", "status": "mature"},
                {"id": "system_state", "name": "系统状态", "status": "mature"},
                {"id": "sos_visualization", "name": "内核可视化", "status": "emerging"},
                {"id": "feedback_loop", "name": "反馈闭环", "status": "emerging"},
            ],
        },
        "dev": {
            "name": "开发链",
            "desc": "代码质量→git治理→测试覆盖→CI/CD→智能体路由",
            "capabilities": [
                {"id": "code_quality", "name": "代码质量", "status": "mature"},
                {"id": "git_governance", "name": "Git治理", "status": "mature"},
                {"id": "test_coverage", "name": "测试覆盖", "status": "emerging"},
                {"id": "cicd_pipeline", "name": "CI/CD流水线", "status": "emerging"},
                {"id": "agent_router", "name": "智能体路由", "status": "mature"},
            ],
        },
        "infra": {
            "name": "基础设施链",
            "desc": "本地算力→数据库→存储→网络穿透",
            "capabilities": [
                {"id": "local_compute", "name": "本地算力", "status": "vision"},
                {"id": "database_infra", "name": "数据库", "status": "mature"},
                {"id": "storage_infra", "name": "存储系统", "status": "mature"},
                {"id": "network_infra", "name": "网络穿透", "status": "vision"},
            ],
        },
    }

    for chain_id, chain in chains.items():
        chain_node_id = f"chain_{chain_id}"
        nodes.append(
            {
                "id": chain_node_id,
                "name": chain["name"],
                "group": chain_id,
                "status": "mature",
                "val": 18,
                "color": chain_colors[chain_id],
                "desc": chain["desc"],
            }
        )
        links.append({"source": "siqqis", "target": chain_node_id, "value": 5})

        prev_cap_id = chain_node_id
        for cap in chain["capabilities"]:
            cap_id = cap["id"]
            status = cap["status"]
            nodes.append(
                {
                    "id": cap_id,
                    "name": cap["name"],
                    "group": chain_id,
                    "status": status,
                    "val": 8 if status == "mature" else (6 if status == "emerging" else 4),
                    "color": status_colors[status],
                    "desc": f"{chain['name']} · {cap['name']}",
                }
            )
            links.append({"source": chain_node_id, "target": cap_id, "value": 3})
            if prev_cap_id != chain_node_id:
                links.append({"source": prev_cap_id, "target": cap_id, "value": 2})
            prev_cap_id = cap_id

    # 前 6 条与 SIQQIS_SPATIAL_CONTROL_DESIGN §3.0 一致；其余为扩展耦合（同 type 多条边供视觉密度）
    cross_links = [
        ("model_router", "runtime_gate", "智能×信任: 模型调用过门禁", "trust_gate"),
        ("inference_engine", "audit_log", "智能×可观测: 推理写审计", "audit_trail"),
        ("token_economy", "eight_dim_eval", "智能×治理: token纳入治理", "governance_eval"),
        ("model_health", "evo_perceive", "智能×演化: 模型健康驱动感知", "evolution_drive"),
        ("remote_model_pulse", "model_health", "智能×智能: 远端模型脉搏汇入健康监控", "audit_trail"),
        ("multimodal_qc", "review_board", "智能×业务: 质检反馈审校", "business_feedback"),
        ("intent_classifier", "funnel_memory", "智能×认知: 意图分类利用记忆", "cognitive_sync"),
        ("runtime_gate", "gate_enforcement", "信任×治理: 门禁双保险", "trust_gate"),
        ("funnel_memory", "system_state", "认知×可观测: 记忆与状态同步", "cognitive_sync"),
        ("eight_dim_eval", "evo_evaluate", "治理×演化: 评估驱动进化", "governance_eval"),
        ("pipeline_engine", "evo_perceive", "业务×演化: 执行触发感知", "evolution_drive"),
        ("audit_log", "gate_audit", "可观测×信任: 审计闭环", "audit_trail"),
        ("evo_accumulate", "session_memory", "演化×可观测: 知识沉淀", "audit_trail"),
        ("workflow_studio", "block_index", "业务×认知: 编排依赖索引", "cognitive_sync"),
        ("king_daemon", "evo_perceive", "信任×演化: 守护驱动感知", "evolution_drive"),
        ("code_quality", "eight_dim_eval", "开发×治理: 质量纳入评估", "governance_eval"),
        ("git_governance", "audit_log", "开发×可观测: Git审计", "audit_trail"),
        ("local_compute", "inference_engine", "基础设施×智能: 算力支撑推理", "trust_gate"),
        ("database_infra", "stats_aggregate", "基础设施×可观测: 存储监控", "audit_trail"),
        # §3.3 可观测闭环：反馈 → 统计（补文档隐含的数据回流）
        ("feedback_loop", "stats_aggregate", "可观测×可观测: 反馈汇入统计", "audit_trail"),
        # 2026-04-22 业务链 7→10 颗重构后新增的跨链桥
        ("plumber_workshop", "gate_audit", "业务×信任: 修单触发审计", "audit_trail"),
        ("meiyu_chuangxue", "gate_enforcement", "业务×治理: 未成年人门禁", "trust_gate"),
        ("editing_board", "video_center", "业务×业务: 剪辑→成片回收", "business_feedback"),
        ("dazhi_console", "funnel_memory", "业务×认知: 大致注入九维", "cognitive_sync"),
        ("predictive_governance", "evo_perceive", "治理×演化: 预见驱动感知", "evolution_drive"),
        ("agent_router", "runtime_gate", "开发×信任: 路由专工过门禁", "trust_gate"),
    ]
    for src, tgt, label, link_type in cross_links:
        links.append(
            {
                "id": cross_link_id(src, tgt),
                "source": src,
                "target": tgt,
                "value": 1,
                "cross": True,
                "label": label,
                "type": link_type,
            }
        )

    health_map = compute_node_health()
    # 2026-09-06 评分体检（ADR-0376）：不再把 health=None 熬成 0.5。
    # 旧行为使「断供/不在形」与「真中位健康」在基因组里长得一模一样：
    # 面板把无数据节点涂成黄色中等、跨链桥的 pending 跳过保护永远不触发（死码）。
    _META_KEYS = ("coverage", "n_scored", "n_in_scope", "n_members", "n_out_of_scope", "n_blind")
    for node in nodes:
        nid = node["id"]
        if nid in health_map:
            h = health_map[nid]["health"]
            node["health"] = h
            node["blind"] = h is None
            node["pulse"] = health_map[nid]["pulse"]
            node["alert"] = health_map[nid]["alert"]
            node["data_class"] = health_map[nid].get("data_class", "daemon")
            node["out_of_scope"] = bool(health_map[nid].get("out_of_scope"))
            for _k in _META_KEYS:
                if _k in health_map[nid]:
                    node[_k] = health_map[nid][_k]
        else:
            node["health"] = None
            node["blind"] = True
            node["pulse"] = 0
            node["alert"] = "无健康探针（监控盲区）"
            node["data_class"] = "unknown"
            node["out_of_scope"] = False
        h_val = health_map.get(nid, {}).get("health")
        if h_val is not None and node.get("group") not in ("center", "chain"):
            if h_val >= 0.8:
                node["status"] = "mature"
            elif h_val >= 0.5:
                node["status"] = "emerging"
            else:
                node["status"] = "vision"

    mature_count = sum(1 for n in nodes if n.get("status") == "mature")
    emerging_count = sum(1 for n in nodes if n.get("status") == "emerging")
    vision_count = sum(1 for n in nodes if n.get("status") == "vision")
    alert_count = sum(1 for n in nodes if n.get("alert"))
    orrery_registration = _build_orrery_registration_audit(nodes, links, chains)

    return {
        "nodes": nodes,
        "links": links,
        "meta": {
            "total_nodes": len(nodes),
            "total_links": len(links),
            "mature": mature_count,
            "emerging": emerging_count,
            "vision": vision_count,
            "alert_count": alert_count,
            "chains": list(chains.keys()),
            "canonical_bridge_focus": {k: cross_link_id(s, t) for k, (s, t) in CANONICAL_UI_BRIDGE_FOCUS.items()},
            "orreryRegistration": orrery_registration,
        },
    }
