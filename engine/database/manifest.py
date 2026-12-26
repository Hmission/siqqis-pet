"""
database 模块 manifest — 711 自描述

7自+1人+1党 能力声明，供 agent_router 和治理工具自动读取。
"""

MANIFEST = {
    "id": "database",
    "purpose": "统一数据持久化层：StorageBridge 同步桥（PostgreSQL 主 / JSON 只读模板）",
    "layer": "infrastructure",
    "owner": "hei-xiong-jing",

    "exports": [
        "storage_bridge.storage",      # 全局同步存储门面（唯一入口）
    ],
    "imports": [
        "utils.storage_paths",         # 文件路径常量
    ],

    "governance": {
        "last_audit": "2026-02-16",
        "max_lines_per_file": 1500,
        "current_lines": {
            "storage_bridge.py": 2488,
        },
        "test_dir": "tests/database/",
        "test_coverage": 0.50,
        "known_pitfalls": [
            "StorageBridge 切换后端时需迁移数据格式",
            "_save_db: parent_workflow_id 曾因 or self fallback 产生全局自引用（2026-02-16 修复+防护）",
            "_row_to_dict: graph JSON 中 parent_workflow_id 可能过时，已改为 DB 列优先覆写",
            "_save_db: 乐观锁 ON CONFLICT WHERE updated_at <= excluded.updated_at，旧数据不覆盖新数据；force=True 跳过（迁移专用）",
            "save_workflow_version: 每次保存自动写版本快照到 workflow_versions 表，graph 为完整 JSON（大文件注意性能）",
        ],
        "health_endpoint": "/api/health (DB dimension)",
    },

    "capabilities_711": {
        "self_describe":   True,    # This file
        "self_verify":     True,    # tests/database/test_storage_bridge.py
        "self_diagnose":   True,    # storage.health_check()
        "self_heal":       True,    # write fail → retry 3x, no silent fallback
        "self_evolve":     True,    # exception → auto pitfall registration
        "self_organize":   True,    # STORAGE_BACKEND env switch
        "self_program":    True,    # aiHints 已填充 (Wave 16)
        "human_in_loop":   True,    # STORAGE_BACKEND switch requires env change
        "party_guidance":  True,    # schema vs data consistency check
    },

    "pre_read_requirements": [
        "database/bridges/ 目录下各 bridge 文件",
    ],
    "core_files": [
        "bridges/governance_bridge.py",
        "bridges/workflow_bridge.py",
        "bridges/agent_bridge.py",
    ],
    "upstream": [],
    "downstream": ["api (数据查询)", "services (持久化)", "scripts/governance (治理检查)"],

    "ai_hints": {
        "when_to_modify": "数据持久化逻辑变更、新增数据域、存储后端切换",
        "danger_zones": [
            "storage_bridge._get_conn() 每次新建连接，高并发需注意",
            "_WorkflowBridge._save_db 的 graph 字段包含完整 JSON，大文件注意性能",
            "STORAGE_BACKEND 环境变量切换需重启服务",
            "_save_db 乐观锁: rowcount==0 时自动 rollback 并返回 False，调用方需处理",
            "save_workflow_version: graph JSON 全量存储，大工作流版本快照占空间",
        ],
        "quick_start": "读 StorageBridge 门面方法 → 找到对应 _*Bridge 类 → 修改 _*_db / _*_json 方法",
        "related_modules": ["utils.storage_paths"],
    },

    "data_domains": {
        "workflow":    {"table": "workflows",           "bridge": "_WorkflowBridge"},
        "sub_workflow":{"table": "workflow_instances",   "bridge": "_SubWorkflowBridge"},
        "wf_version":  {"table": "workflow_versions",    "bridge": "StorageBridge.save_workflow_version"},
        "changelog":   {"table": "data_changelog",       "bridge": "_ChangelogBridge"},
        "execution":   {"table": "workflow_executions",  "bridge": "_ExecutionBridge"},
        "governance":  {"table": "governance_checks",    "bridge": "_GovernanceBridge"},
        "agent":       {"table": "system_state/routing", "bridge": "_AgentBridge"},
        "pitfall":     {"table": "pitfalls",             "bridge": "_PitfallBridge"},
        "index":       {"table": "N/A (JSON only)",      "bridge": "_IndexBridge"},
        "audit":       {"table": "N/A (JSONL only)",     "bridge": "_AuditBridge"},
        "edge_contract": {"table": "edge_contracts",    "bridge": "_EdgeContractBridge"},
        "metrics_bridge":  {"table": "metric_snapshots","bridge": "_SiqqisCoreMetricsBridge"},
        "dispatch":      {"table": "dispatch_projects",      "bridge": "_DispatchBridge"},
        "course_open_platform": {
            "table": "course_providers/course_catalog/course_versions/course_review_records/course_entitlements/course_publication_events/developer_apps/course_runtime_configs/course_launch_events/course_learning_events/course_learning_progress/provider_onboarding_requests/provider_console_users/course_asset_manifests/course_provider_settlement_events/course_provider_settlement_batches/course_settlement_payout_receipts/course_provider_tax_profiles/course_settlement_invoice_requests/course_settlement_invoice_attachments/course_payment_webhook_receipts/course_payment_webhook_idempotency/course_payment_provider_configs",
            "bridge": "_CourseOpenPlatformBridge",
        },
    },
}
