"""
core 模块 manifest — 711 自描述

7自+1人+1党 能力声明，供 agent_router 和治理工具自动读取。
"""

MANIFEST = {
    "id": "core",
    "purpose": "系统基础核心层：所有智能体必须继承的抽象基类 BaseAgent，以及基础数据模型 AgentMessage",
    "layer": "foundation",
    "owner": "hei-xiong-jing",

    "exports": [
        "agent.BaseAgent",
        "agent.AgentStatus",
        "message.AgentMessage",
        "message.ContentType",
    ],
    "imports": [],  # core is the foundation, no project-internal imports

    "governance": {
        "last_audit": "2026-02-15",
        "max_lines_per_file": 500,
        "current_lines": {},
        "test_dir": "tests/core/",
        "test_coverage": 0.0,
        "known_pitfalls": [
            "BaseAgent 子类必须调用 super().__init__"
],
        "health_endpoint": "/api/health/core",
    },

    "capabilities_711": {
        "self_describe":   True,     # 本文件
        "self_verify":     True,     # BaseAgent 子类 __init_subclass__ 校验
        "self_diagnose":   True,     # SIQQIS_CORE-MANIFEST-1: /api/health/core
        "self_heal":       True,     # BaseAgent 异常边界兜底 + 结构化错误
        "self_evolve":     True,     # pitfall 已注册，子类异常自动追加
        "self_organize":   True,     # 零依赖基础层，可独立加载
        "self_program":    True,     # aiHints 已填充 (Wave 16)
        "human_in_loop":   True,     # 关键变更需大王审批
        "party_guidance":  True,     # BaseAgent enforces interface contract
    },

    "ai_hints": {
        "when_to_modify": "变更智能体基类接口、修改消息模型结构",
        "danger_zones": [
            "BaseAgent 接口变更影响所有智能体实现",
            "AgentMessage 结构变更需同步所有消费者",
            "极少需要改动，改前必问大王",
        ],
        "quick_start": "读 agent.py 的 BaseAgent → 看 message.py 的 AgentMessage → 全局搜索引用",
        "related_modules": ["agents", "pipeline", "quality_control", "services"],
    },
}
