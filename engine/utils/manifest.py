"""
utils 模块 manifest — 711 自描述

7自+1人+1党 能力声明，供 agent_router 和治理工具自动读取。
"""

MANIFEST = {
    "id": "utils",
    "purpose": "通用工具函数层：日志设置、存储路径常量、动作执行框架、多模态验证、记忆检索等基础工具",
    "layer": "infrastructure",
    "owner": "hei-xiong-jing",

    "exports": [
        "logger.setup_logger",
        "storage_paths.PROJECT_ROOT",
        "storage_paths.DATA_ROOT",
        "storage_paths.WORKFLOWS_DIR",
        "action_executor.validate_action",
        "action_executor.log_action",
        "multimodal_validator",
        "memory_retrieval",
    ],
    "imports": [],

    "governance": {
        "last_audit": "2026-02-15",
        "max_lines_per_file": 500,
        "current_lines": {},
        "test_dir": "tests/utils/",
        "test_coverage": 0.0,
        "coverage_source": "declared_low",
        "known_pitfalls": [
            "storage_paths 返回相对路径，需用 Path.resolve() 获取绝对路径"
],
        "health_endpoint": "/api/health/utils",
    },

    "capabilities_711": {
        "self_describe":   True,     # 本文件
        "self_verify":     True,     # path 校验 + action_executor 单测
        "self_diagnose":   True,     # SIQQIS_CORE-MANIFEST-1: /api/health/utils
        "self_heal":       True,     # 路径不存在 → 自动创建 + 日志告警
        "self_evolve":     True,     # pitfall 已注册，路径异常自动追加
        "self_organize":   True,     # 纯函数无状态，可独立导入
        "self_program":    True,     # aiHints 已填充 (Wave 16)
        "human_in_loop":   True,     # storage_paths 变更需大王确认
        "party_guidance":  True,     # 路径规范遵循项目标准
    },

    "pre_read_requirements": [],
    "core_files": [
        "storage_paths.py",
        "model_gateway.py",
    ],
    "upstream": [],
    "downstream": ["services", "pipeline", "api", "agents"],

    "ai_hints": {
        "when_to_modify": "新增通用工具函数、修改路径常量、变更日志配置",
        "danger_zones": [
            "storage_paths.py 路径常量被全项目引用，改动影响面广",
            "logger.py 日志格式变更影响所有模块日志输出",
            "action_executor 是安全校验入口，误改可能绕过安全检查",
        ],
        "quick_start": "读 storage_paths.py 了解目录结构 → 看 logger.py 配置 → 新工具函数参考已有模式",
        "related_modules": ["core", "api", "services", "pipeline"],
    },
}
