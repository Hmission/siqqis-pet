"""
contracts 模块 manifest — 711 自描述

7自+1人+1党 能力声明，供 agent_router 和治理工具自动读取。
"""

MANIFEST = {
    "id": "contracts",
    "purpose": "模块接口契约层：定义核心模块的输入/输出接口协议（WorkflowEngine/NodeExecutor/AgentRegistry/APIGateway/Events）",
    "layer": "foundation",
    "owner": "hei-xiong-jing",

    "exports": [
        "workflow_engine.WorkflowEngineContract",
        "node_executor.NodeExecutorContract",
        "workflow_context.WorkflowContextContract",
        "agent_registry.AgentRegistryContract",
        "api_gateway.APIGatewayContract",
        "events.EventBusContract",
    ],
    "imports": [],

    "depends_on": [],
    "depended_by": ["services", "siqqis_core.mcp"],

    "governance": {
        "last_audit": "2026-02-27",
        "max_lines_per_file": 500,
        "test_dir": "tests/contracts/",
        "test_coverage": 0.40,
        "known_pitfalls": [
            "契约接口变更需同步更新所有实现模块",
            "新增契约方法须在 events.py 中注册对应事件",
        ],
        "health_endpoint": "/api/health (contracts dimension)",
    },

    "capabilities_711": {
        "self_describe":   True,
        "self_verify":     True,
        "self_diagnose":   True,
        "self_heal":       True,     # 契约违反 → TypeError 带详细修复建议
        "self_evolve":     True,     # 接口版本追踪 + pitfall 已注册
        "self_organize":   True,     # 契约无依赖，可独立导入
        "self_program":    True,
        "human_in_loop":   True,     # 契约变更影响全局，需大王审批
        "party_guidance":  True,
    },

    "ai_hints": {
        "when_to_modify": "新增模块接口、变更现有契约签名、添加跨模块事件",
        "danger_zones": [
            "修改契约接口签名会破坏所有实现模块的兼容性",
            "events.py 的事件类型是全局枚举，需防冲突",
        ],
        "quick_start": "读 contracts/__init__.py 了解接口列表 → 找到目标契约 → 修改/新增方法签名",
    },
}
