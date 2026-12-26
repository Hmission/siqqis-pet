"""
agents 模块 manifest — 711 自描述

7自+1人+1党 能力声明，供 agent_router 和治理工具自动读取。
"""

MANIFEST = {
    "id": "agents",
    "purpose": "智能体节点注册中心：管理所有Agent定义、注册表、自动发现，提供统一的AgentRegistry接口",
    "layer": "business",
    "owner": "hei-xiong-jing",

    "exports": [
        "agent_registry.AgentRegistry",
        "agent_registry.get_registry",
        "agent_registry.AgentNodeDefinition",
        "agent_registry.register_agent",
        "agent_registry.AgentCategory",
    ],
    "imports": [
        "core.agent.BaseAgent",
        "core.message.AgentMessage",
    ],

    "governance": {
        "last_audit": "2026-02-15",
        "max_lines_per_file": 500,
        "current_lines": {},
        "test_dir": "test_scripts/",
        "test_coverage": 0.0,
        "coverage_source": "declared_low",
        "known_pitfalls": [
            "agent_registry.register_agent() 重复注册会静默覆盖"
],
        "health_endpoint": "/api/health/agents",
    },

    "capabilities_711": {
        "self_describe":   True,     # 本文件
        "self_verify":     True,     # registry 一致性校验（重复注册检测）
        "self_diagnose":   True,     # SIQQIS_CORE-MANIFEST-1: /api/health/agents
        "self_heal":       True,     # 重复注册 → 警告+覆盖，缺失定义 → 默认兜底
        "self_evolve":     True,     # pitfall 已注册，注册异常自动追加
        "self_organize":   True,     # registry supports dynamic register/unregister
        "self_program":    True,     # aiHints 已填充 (Wave 16)
        "human_in_loop":   True,     # 关键变更需大王审批
        "party_guidance":  True,     # registry validates node definitions
    },

    "pre_read_requirements": [
        "agents/agent_registry.py (PortType 枚举定义)",
    ],
    "core_files": [
        "agent_registry.py",
        "register_control_nodes.py",
        "register_api_nodes.py",
        "register_domain_nodes.py",
        "control_nodes/data_nodes.py",
        "control_nodes/flow_control.py",
        "control_nodes/qc_nodes.py",
    ],
    "upstream": ["schemas (port_registry)"],
    "downstream": ["services (执行引擎)", "human_review (前端引脚系统)"],

    "ai_hints": {
        "when_to_modify": "新增智能体类型、修改节点注册逻辑、变更Agent接口定义",
        "danger_zones": [
            "agent_registry.py 是全局单例，修改需谨慎",
            "PortDefinition 变更影响所有节点的引脚",
            "AgentCategory 枚举扩展需同步前端菜单",
        ],
        "quick_start": "读 agent_registry.py → 找 AgentNodeDefinition → 参考已有 agent 注册方式",
        "related_modules": ["core", "pipeline", "api"],
    },
}
