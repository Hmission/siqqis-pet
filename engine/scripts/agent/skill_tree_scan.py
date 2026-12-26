"""
技能树12维度量化扫描 v3.0 — SIQQIS_CORE演化感知的核心仪表盘数据源。

v3.0 变更：
  12维度（原9 + self_programming/dual_brain/memory_bus）
  三层评分（T1 Exists / T2 Healthy / T3 Integrated）
  支持 manifest 声明优先，硬编码检查兜底

统一评分（2026-04）：
  若 config/capability_manifest.json 存在，则先 save_manifest（含 manifest_scoring）
  再对「manifest 中已有能力条目」的维度用机器账本投影总分；其余维度仍走 legacy 扫描。

v2.0 变更（开服大礼包）：
  全面盘点系统已有能力，每个维度计入所有已知模块/脚本/数据/钩子。
  不再只检查"感知基建新增"的少量指标，而是完整反映系统家底。

扫描系统现有能力，对12维度进行星级评分（0-4星）。
输出：data/governance/skill_tree_scores.json

用法：python scripts/agent/skill_tree_scan.py [--json] [--daemon]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
DATA_DIR = BASE_DIR / "data"
OUTPUT_FILE = DATA_DIR / "governance" / "skill_tree_scores.json"
DIMENSIONS_CONFIG = BASE_DIR / "config" / "skill_tree_dimensions.json"


def _star(score: float) -> str:
    full = int(score)
    half = score - full >= 0.25
    return "★" * full + ("½" if half else "") + "☆" * (4 - full - (1 if half else 0))


def _file_exists(rel: str) -> bool:
    return (BASE_DIR / rel).exists()


def _file_contains(rel: str, needle: str) -> bool:
    p = BASE_DIR / rel
    if not p.exists():
        return False
    try:
        return needle in p.read_text(encoding="utf-8")
    except Exception:
        return False


def _count_glob(directory: str, pattern: str) -> int:
    d = BASE_DIR / directory
    return len(list(d.glob(pattern))) if d.exists() else 0


def _json_field(rel: str, *keys, default=None):
    p = BASE_DIR / rel
    if not p.exists():
        return default
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        for k in keys:
            data = data[k]
        return data
    except Exception:
        return default


def scan_perception() -> dict:
    """感知维度：系统对自身和环境的观察能力。"""
    score = 0.0
    details = []

    checks = [
        (_file_exists("scripts/agent/perception_collector.py"), 0.6, "gate感知层(_collect_perception)"),
        (_file_exists("scripts/agent/chain_logger.py"), 0.5, "链路日志模块"),
        (
            _count_glob("data/chain_logs", "*.jsonl") > 0,
            0.3,
            f"链路日志数据({_count_glob('data/chain_logs', '*.jsonl')} traces)",
        ),
        (
            _json_field("data/governance/cursor_health.json", "total_returns", default=0) > 0,
            0.4,
            f"Cursor执行监测({_json_field('data/governance/cursor_health.json', 'total_returns', default=0)} returns)",
        ),
        (_file_exists("data/agent_inbox/pending"), 0.3, "daemon→opus意识桥"),
        (_file_exists("scripts/hooks/cursor_monitor.py"), 0.3, "L0执行环境钩子"),
        (_file_exists("utils/metrics_collector.py"), 0.2, "指标收集器"),
        (_file_exists("utils/structured_logger.py"), 0.2, "结构化日志"),
        (_file_exists("services/workflow_context.py"), 0.2, "执行监视器(ExecutionMonitor)"),
        (_file_exists("api/monitor_endpoints.py"), 0.2, "监控API端点"),
        (_file_exists("king_agent_daemon.py"), 0.3, "守护进程(daemon)"),
        (_file_exists("data/log_index.json"), 0.1, "日志索引"),
        (_file_exists("data/governance/log_alerts.jsonl"), 0.1, "日志告警记录"),
        (
            (
                _file_contains("scripts/agent/perception_collector.py", "known_pitfalls")
                if _file_exists("scripts/agent/perception_collector.py")
                else False
            ),
            0.2,
            "断链#3连通:异常模式→感知",
        ),
        (
            (
                _file_contains("scripts/agent/perception_collector.py", "token_budget")
                if _file_exists("scripts/agent/perception_collector.py")
                else False
            ),
            0.2,
            "断链:预算→感知",
        ),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "感知",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_decision() -> dict:
    """决策维度：路由、规划、判断能力。"""
    score = 0.0
    details = []

    checks = [
        (_file_exists("scripts/agent/task_planner.py"), 0.8, "任务规划器(task_planner)"),
        (
            _file_exists("scripts/agent/agent_router_registry.py"),
            0.5,
            f"路由表({_count_glob('scripts', 'agent_router_registry.py')} registry)",
        ),
        (_file_exists("scripts/agent/cognitive_map.py"), 0.5, "认知地图(cognitive_map)"),
        (_file_exists("scripts/agent/decision_chain_viewer.py"), 0.3, "决策链可视化"),
        (_file_contains("scripts/agent/agent_router.py", "cmd_gate"), 0.3, "gate门禁决策"),
        (_file_contains("scripts/agent/agent_router.py", "cmd_handoff"), 0.3, "handoff转手决策"),
        (_file_exists("data/governance/risk_register.json"), 0.3, "风险登记(决策支持)"),
        (_file_exists("data/agent_profiles.json"), 0.2, "智能体画像"),
        (_file_exists("agents/auto_editing_agent/skills/decide_execution_path.py"), 0.2, "执行路径决策技能"),
        (_file_exists("scripts/agent/agent_router_governance.py"), 0.3, "治理提示生成(决策输入)"),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "route_warnings")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.2,
            "断链#1连通:感知→路由决策",
        ),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "pitfall_hints")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.2,
            "断链#3连通:异常→路由预警",
        ),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "risk_alert")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.2,
            "断链#5连通:风险→门禁预警",
        ),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "graph_context")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.2,
            "断链#2连通:图谱→路由决策",
        ),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "context_guidance")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.2,
            "断链#6连通:前序上下文→执行指导",
        ),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "决策",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_planning() -> dict:
    """规划维度：任务分解、DAG编排、链路规划。"""
    score = 0.0
    details = []

    checks = [
        (
            (
                _file_contains("scripts/agent/task_planner.py", "create")
                if _file_exists("scripts/agent/task_planner.py")
                else False
            ),
            0.6,
            "DAG任务规划(create/status/complete)",
        ),
        (_file_contains("scripts/agent/agent_router.py", "chain_remaining"), 0.5, "chain编排(chain_remaining)"),
        (_file_exists("docs/platform/SYSTEM_CHAIN_MAP.md"), 0.4, "链路地图(SYSTEM_CHAIN_MAP)"),
        (_file_exists("docs/platform/EVOLUTION_CHAIN_DESIGN.md"), 0.3, "演化链设计"),
        (_file_exists("docs/platform/COGNITIVE_PLANNING_CHAIN_DESIGN.md"), 0.3, "认知规划链设计"),
        (_file_exists("docs/platform/MASTER_EXECUTION_PLAN.md"), 0.3, "总执行计划"),
        (_file_exists("scripts/agent/cognitive_map.py"), 0.4, "情境压缩(cognitive_map)"),
        (_file_exists("scripts/agent/scaffold_manifest.py"), 0.3, "能力边界脚手架"),
        (_file_exists("data/code_dependency_graph.json"), 0.3, "代码依赖图(规划输入)"),
        (_file_exists("data/chain_map.json"), 0.3, "链路图索引"),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "规划",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_execution() -> dict:
    """执行维度：路由、引擎、智能体执行能力。"""
    score = 0.0
    details = []

    router_cmds = ["cmd_route", "cmd_return", "cmd_gate", "cmd_handoff", "cmd_cancel"]
    if _file_exists("scripts/agent/agent_router.py"):
        content = (BASE_DIR / "scripts/agent/agent_router.py").read_text(encoding="utf-8")
        found = sum(1 for f in router_cmds if f in content)
    else:
        found = 0

    checks = [
        (found >= 5, 0.6, f"路由器命令({found}/{len(router_cmds)})"),
        (_file_exists("services/workflow_engine.py"), 0.5, "工作流引擎"),
        (_file_exists("services/workflow_engine_executors.py"), 0.3, "节点执行器"),
        (_file_exists("pipeline/main_pipeline_engine.py"), 0.4, "主流水线引擎"),
        # ADR_cluster_orchestrator_deprecation: 已废弃，权重归零
        # (_file_exists("pipeline/cluster_orchestrator.py"), 0.3, "集群编排器"),
        (_file_exists("pipeline/concurrent_execution_manager.py"), 0.3, "并发执行管理"),
        (_file_exists("utils/action_executor.py"), 0.2, "动作执行器(安全检查)"),
        (_file_exists("services/api_node_executors.py"), 0.2, "API节点执行器"),
        (_json_field("data/governance/cursor_health.json", "total_returns", default=0) > 0, 0.3, "return成功率追踪"),
        (_file_exists("king_console/server.py"), 0.2, "King控制台服务"),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "执行",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_verification() -> dict:
    """验证维度：测试、校验、质量检查。"""
    score = 0.0
    details = []

    hook_count = _count_glob("scripts/hooks", "*.py") - (_count_glob("scripts/hooks", "__init__.py"))
    test_count = _count_glob("tests", "test_*.py") + _count_glob("tests", "**/test_*.py")

    checks = [
        (hook_count >= 5, 0.4, f"return钩子({hook_count}个)"),
        (test_count >= 50, 0.5, f"测试文件({test_count}个)"),
        (_file_exists("scripts/hooks/auto_test.py"), 0.3, "自动测试钩子"),
        (_file_exists("scripts/hooks/criteria_check.py"), 0.3, "语义验收钩子"),
        (_file_exists("scripts/hooks/validation.py"), 0.2, "变更校验钩子"),
        (_file_exists("quality_control/qc_engine.py"), 0.4, "QC引擎"),
        (
            _count_glob("quality_control/validators", "*.py") > 0,
            0.3,
            f"验证器({_count_glob('quality_control/validators', '*.py')}个)",
        ),
        (_file_exists("scripts/governance/check_test_coverage.py"), 0.2, "覆盖率检查"),
        (_file_exists("scripts/governance/validate_changes.py"), 0.2, "变更验证"),
        (_file_exists(".githooks/pre-commit"), 0.5, "pre-commit流水线(10项检查)"),
        (_file_exists("scripts/governance/run_governance_pipeline.py"), 0.3, "治理流水线"),
        (_file_exists("scripts/testing/auto_test_runner.py"), 0.3, "E2E测试编排器(web/desktop/visual/all)"),
        (_file_exists("scripts/testing/visual_test_analyzer.py"), 0.3, "视觉测试分析(像素对比+AI Vision)"),
        (_file_exists("scripts/testing/test_bridge_generator.py"), 0.2, "前端测试桥生成器"),
        (_file_exists("config/visual_test_config.json"), 0.1, "视觉测试配置(视口+路由+阈值)"),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "验证",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_recovery() -> dict:
    """恢复维度：回滚、检查点、容错。"""
    score = 0.0
    details = []

    cp_count = _count_glob("data/checkpoints", "*.diff")

    checks = [
        (_file_exists("scripts/hooks/checkpoint.py"), 0.4, "checkpoint钩子(return自动保存)"),
        (cp_count > 0, 0.3, f"检查点数据({cp_count}个diff)"),
        (_file_contains("scripts/agent/agent_router.py", "cmd_cancel"), 0.3, "cancel中止命令"),
        (_file_exists("pipeline/recovery_manager.py"), 0.5, "流水线恢复管理器"),
        (_file_exists("pipeline/checkpoint_manager.py"), 0.4, "流水线检查点管理器"),
        (
            (
                _file_contains("scripts/agent/agent_router.py", '"rollback"')
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.3,
            "路由器rollback命令",
        ),
        (
            (
                _file_contains("scripts/deploy/deploy.py", "rollback")
                if _file_exists("scripts/deploy/deploy.py")
                else False
            ),
            0.3,
            "部署回滚",
        ),
        (
            _file_contains("king_agent_daemon.py", "rollback") if _file_exists("king_agent_daemon.py") else False,
            0.3,
            "daemon回滚",
        ),
        (_file_exists("data/governance/incidents.json"), 0.2, "事件记录"),
        (_file_exists("api_gateway/governance/circuit_breaker.py"), 0.3, "API熔断器(circuit_breaker)"),
        (_file_exists("api_gateway/governance/retry.py"), 0.2, "API重试机制"),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "recovery_hint")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.2,
            "断链#4连通:检查点→自动恢复",
        ),
        (_file_exists("scripts/session/session_manager.py"), 0.2, "会话生命周期(bootstrap/checkpoint/handoff)"),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "恢复",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_accumulation() -> dict:
    """积累维度：知识积累、记忆、学习。"""
    score = 0.0
    details = []

    kg_nodes = _json_field("data/knowledge_graph.json", default={})
    kg_count = len(kg_nodes.get("nodes", [])) if isinstance(kg_nodes, dict) else 0
    doc_count = len(_json_field("data/doc_index.json", default=[]))
    code_count = len(_json_field("data/code_index.json", default=[]))

    checks = [
        (kg_count > 500, 0.5, f"知识图谱({kg_count}节点)"),
        (doc_count > 100, 0.3, f"文档索引({doc_count}篇)"),
        (code_count > 100, 0.3, f"代码索引({code_count}文件)"),
        (_file_exists("data/block_index.json"), 0.2, "大文件块索引"),
        (_file_exists("data/chain_map.json"), 0.2, "链路图索引"),
        (_file_exists("scripts/search/build_all_indexes.py"), 0.3, "统一索引构建器"),
        (_file_exists("scripts/search/knowledge_graph_query.py"), 0.2, "知识图谱查询"),
        (_file_exists("scripts/search/project_search.py"), 0.3, "统一项目搜索(7源)"),
        (_file_exists("scripts/agent/pitfall_collector.py"), 0.2, "陷阱收集器"),
        (_file_exists("data/agent_memory/pitfalls.json"), 0.2, f"陷阱知识库"),
        (_file_exists("config/exception_patterns.json"), 0.2, "异常模式库"),
        (_file_exists("scripts/agent/exception_handler.py"), 0.2, "异常模式学习"),
        (
            _count_glob("docs/_strategy_sessions", "*.md") > 0,
            0.2,
            f"战略记忆({_count_glob('docs/_strategy_sessions', '*.md')}篇)",
        ),
        (
            _count_glob("docs/_cursor_session", "*.md") > 0,
            0.2,
            f"短记忆({_count_glob('docs/_cursor_session', '*.md')}篇)",
        ),
        (_file_exists("docs/troubleshooting/BUG_POOL.md"), 0.2, "Bug池(结构化教训)"),
        (_file_exists("scripts/agent/evolution_lineage.py"), 0.1, "演化血统追踪"),
        (_file_exists("scripts/search/code_vectorizer.py"), 0.2, "代码语义搜索(向量/文本)"),
        (_file_exists("data/vectors/code_vectors.json"), 0.15, "代码块索引数据"),
        (_file_exists("scripts/database/sql_integrator.py"), 0.15, "SQL集成工具(跨trace查询)"),
        (
            (
                _file_contains("scripts/agent/chain_logger.py", "query_all")
                if _file_exists("scripts/agent/chain_logger.py")
                else False
            ),
            0.1,
            "链路日志跨trace查询",
        ),
        (
            (
                _file_contains("scripts/agent/chain_logger.py", "aggregate_stats")
                if _file_exists("scripts/agent/chain_logger.py")
                else False
            ),
            0.1,
            "链路日志聚合统计",
        ),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "积累",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_governance() -> dict:
    """治理维度：质量标准、合规、健康检查。"""
    score = 0.0
    details = []

    gs = _json_field("data/agent_inbox/system_state.json", "governance_score", default=0)

    checks = [
        (gs >= 70, 0.5, f"governance_score({gs}/100)"),
        (_file_exists("data/governance/711_maturity_scores.json"), 0.3, "711成熟度"),
        (_file_exists("scripts/governance/governance_health_check.py"), 0.4, "治理健康检查(13项)"),
        (_file_exists("scripts/governance/run_governance_pipeline.py"), 0.3, "治理流水线"),
        (_file_exists("scripts/governance/calc_711_maturity.py"), 0.2, "711成熟度计算"),
        (_file_exists("config/governance_policy.json"), 0.3, "治理策略卡"),
        (_file_exists("config/risk_rules.json"), 0.2, "风险规则"),
        (_file_exists("data/governance/ownership.json"), 0.2, "所有权映射"),
        (_file_exists("scripts/agent/agent_router_governance.py"), 0.3, "治理提示自动生成"),
        (_file_exists("scripts/generation/batch_dformat_marker.py"), 0.1, "D-FORMAT批量标记"),
        (_file_exists("api/governance_endpoints.py"), 0.2, "治理API端点"),
        (_file_exists("api/maturity_711_endpoints.py"), 0.2, "711成熟度API"),
        (_file_exists(".cursor/rules/party-building-711.mdc"), 0.2, "711执行纪律规则"),
        (_file_exists(".cursor/rules/code-hygiene.mdc"), 0.1, "代码卫生规则"),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "deep_governance")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.2,
            "断链#7连通:图影响→治理触发",
        ),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "治理",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_efficiency() -> dict:
    """效率维度：优化、压缩、缓存、速度。"""
    score = 0.0
    details = []

    trace_rate = 0
    avg_return = 0
    ch = _json_field("data/governance/cursor_health.json", default={})
    if isinstance(ch, dict) and ch.get("total_returns", 0) > 0:
        trace_rate = ch.get("returns_with_trace", 0) / ch["total_returns"] * 100
        agent_stats = ch.get("agent_stats", {})
        total_d = sum(s.get("total_duration_s", 0) for s in agent_stats.values())
        total_r = sum(s.get("returns", 0) for s in agent_stats.values())
        avg_return = total_d / total_r if total_r > 0 else 0

    checks = [
        (trace_rate > 20, 0.3, f"trace覆盖率({trace_rate:.0f}%)"),
        (avg_return > 0 and avg_return < 120, 0.3, f"平均return时长({avg_return:.0f}s)"),
        (
            (
                _file_contains("scripts/agent/agent_router.py", "compress_session_memory")
                if _file_exists("scripts/agent/agent_router.py")
                else False
            ),
            0.3,
            "上下文压缩",
        ),
        (_file_exists("pipeline/performance_optimizer.py"), 0.4, "性能优化器(4级策略)"),
        (_file_exists("api_gateway/governance/rate_limiter.py"), 0.3, "API限流"),
        (_file_exists("api_gateway/governance/circuit_breaker.py"), 0.3, "API熔断器"),
        (_file_exists("api_gateway/governance/retry.py"), 0.2, "API重试"),
        (_file_exists("api_gateway/gateway.py"), 0.3, "API网关"),
        (_file_exists("api_gateway/config/encryption.py"), 0.2, "配置加密"),
        (_file_exists("data/canvas_perf_baseline.json"), 0.1, "画布性能基线"),
        (_file_exists("scripts/experiments/dformat_token_efficiency.py"), 0.1, "D-FORMAT token效率实验"),
        (_file_exists("scripts/experiments/funnel_memory_efficiency.py"), 0.1, "漏斗记忆效率实验"),
        (_file_exists("scripts/session/context_budget_monitor.py"), 0.3, "上下文预算监控器"),
        (_file_exists("data/governance/context_budget.json"), 0.2, "预算报告数据"),
        (_file_exists("scripts/model/model_gateway.py"), 0.3, "统一模型网关CLI"),
        (
            (
                _file_contains("scripts/model/model_gateway.py", "THINKING_POLICY")
                if _file_exists("scripts/model/model_gateway.py")
                else False
            ),
            0.2,
            "Thinking模式映射",
        ),
        (_file_exists("data/model_usage.jsonl"), 0.2, "模型用量追踪数据"),
        (_file_exists("scripts/agent/model_discovery.py"), 0.2, "模型发现工具"),
        (_file_exists("scripts/search/code_vectorizer.py"), 0.3, "代码向量索引器"),
        (_file_exists("data/vectors/code_vectors.json"), 0.2, "代码向量数据"),
        (_file_exists("scripts/session/context_preprocessor.py"), 0.3, "上下文预处理器"),
        (
            (
                _file_exists("data/context_cache")
                and any(True for _ in (BASE_DIR / "data/context_cache").glob("*.json"))
                if (BASE_DIR / "data/context_cache").exists()
                else False
            ),
            0.1,
            "预处理缓存数据",
        ),
        (_file_exists("scripts/session/session_manager.py"), 0.2, "会话生命周期管理"),
        (_file_exists("scripts/database/sql_integrator.py"), 0.15, "SQL集成(chain_logs→SQL/model_usage→SQL)"),
    ]

    for ok, pts, label in checks:
        if ok:
            score += pts
            details.append(f"{label} ✓")
        else:
            details.append(f"{label} ✗")

    return {
        "dimension": "效率",
        "score": min(round(score, 1), 4.0),
        "stars": _star(min(score, 4.0)),
        "details": details,
    }


def scan_self_programming() -> dict:
    """自编程维度：系统修改自身规则/提示词/治理策略的能力。"""
    score = 0.0
    details = []
    checks = [
        (
            _file_exists("scripts/governance/self_modify_rules.py")
            or _file_exists("scripts/hooks/spot_check_persist.py"),
            0.6,
            "自修改规则脚本",
        ),
        (_file_exists("scripts/hooks/cursor_monitor.py"), 0.4, "Cursor 执行监控钩子"),
        (_file_exists("data/governance/feedback_events.jsonl"), 0.5, "反馈事件日志"),
        (
            (
                _file_contains("scripts/agent/agent_router_hooks.py", "feedback_persist")
                if _file_exists("scripts/agent/agent_router_hooks.py")
                else False
            ),
            0.4,
            "反馈持久化钩子",
        ),
        (_file_exists("scripts/hooks/spot_check_persist.py"), 0.5, "质检结果持久化"),
        (_file_exists(".cursor/rules/persona.mdc"), 0.3, "核心人设规则文件"),
        (
            _count_glob(".cursor/rules", "*.mdc") > 10,
            0.3,
            f".cursor/rules 规则丰富度({_count_glob('.cursor/rules', '*.mdc')} rules)",
        ),
        (_file_exists("config/governance_policy.json"), 0.3, "治理策略配置"),
        (_file_exists("scripts/governance/governance_health_check.py"), 0.3, "治理健康检查"),
        (_file_exists("scripts/agent/agent_router_hooks.py"), 0.4, "Return 钩子框架"),
    ]
    for cond, val, label in checks:
        if cond:
            score += val
            details.append(f"✓ {label}")
        else:
            details.append(f"✗ {label}")
    score = min(4.0, score)
    return {"dimension": "自编程", "score": round(score, 1), "details": details, "stars": _star(score)}


def scan_dual_brain() -> dict:
    """双脑协同维度：多模型协调 Opus+本地+影子学习。"""
    score = 0.0
    details = []
    checks = [
        (_file_exists("services/model_router.py"), 0.8, "模型路由器(model_router)"),
        (_file_exists("services/local_llm_client.py"), 0.5, "本地 LLM 客户端"),
        (_file_exists("services/shadow_learner.py"), 0.5, "影子学习器"),
        (
            (
                _file_contains("services/model_router.py", "log_routing_decision")
                if _file_exists("services/model_router.py")
                else False
            ),
            0.4,
            "路由决策日志",
        ),
        (_file_exists("data/model_usage_unified.jsonl"), 0.4, "统一模型遥测日志"),
        (_file_exists("api_gateway/config.py"), 0.3, "模型网关配置"),
        (_file_exists("daemon/llm.py"), 0.3, "Daemon LLM 调用"),
        (_file_exists("king_console/server_llm.py"), 0.3, "King Console LLM"),
        (
            (
                _file_contains("services/model_router.py", "degradation")
                if _file_exists("services/model_router.py")
                else False
            ),
            0.3,
            "降级策略",
        ),
        (_file_exists("data/shadow_learning_log.jsonl"), 0.2, "影子学习日志"),
    ]
    for cond, val, label in checks:
        if cond:
            score += val
            details.append(f"✓ {label}")
        else:
            details.append(f"✗ {label}")
    score = min(4.0, score)
    return {"dimension": "双脑协同", "score": round(score, 1), "details": details, "stars": _star(score)}


def scan_memory_bus() -> dict:
    """记忆总线维度：跨智能体/跨会话统一上下文。"""
    score = 0.0
    details = []
    checks = [
        (_file_exists("scripts/agent/memory_bus.py"), 0.8, "记忆总线核心模块"),
        (
            (
                _file_contains("scripts/agent/agent_router_commands.py", "memory_bus")
                if _file_exists("scripts/agent/agent_router_commands.py")
                else False
            ),
            0.5,
            "路由器集成 memory_bus",
        ),
        (_file_exists("king_console/prompt_builder.py"), 0.4, "提示词构建器"),
        (
            (
                _file_contains("king_console/prompt_builder.py", "assemble_memory_package")
                if _file_exists("king_console/prompt_builder.py")
                else False
            ),
            0.4,
            "记忆包装填(assemble_memory_package)",
        ),
        (
            (
                _file_contains("king_console/server_llm.py", "_funnel_history")
                if _file_exists("king_console/server_llm.py")
                else False
            ),
            0.3,
            "对话历史摘要截断(_funnel_history)",
        ),
        (
            (
                _file_contains("scripts/agent/agent_router_commands.py", "prior_trace_id")
                if _file_exists("scripts/agent/agent_router_commands.py")
                else False
            ),
            0.4,
            "链式记忆传递(prior_trace_id)",
        ),
        (_file_exists("docs/_cursor_session"), 0.3, "会话记忆存档目录"),
        (
            _count_glob("docs/_cursor_session", "*.md") > 0,
            0.2,
            f"会话记忆文档({_count_glob('docs/_cursor_session', '*.md')} files)",
        ),
        (_file_exists("scripts/session/session_lifecycle.py"), 0.3, "会话生命周期管理"),
        (_file_exists("data/agent_inbox/pending"), 0.2, "智能体收件箱"),
    ]
    for cond, val, label in checks:
        if cond:
            score += val
            details.append(f"✓ {label}")
        else:
            details.append(f"✗ {label}")
    score = min(4.0, score)
    return {"dimension": "记忆总线", "score": round(score, 1), "details": details, "stars": _star(score)}


def _load_skill_tree_dimension_defs() -> dict:
    if not DIMENSIONS_CONFIG.exists():
        return {}
    try:
        data = json.loads(DIMENSIONS_CONFIG.read_text(encoding="utf-8"))
        return data.get("dimensions") or {}
    except Exception:
        return {}


def _manifest_dimension_projection(dim_id: str, dim_meta: dict, manifest: dict) -> dict | None:
    """manifest 中该维度有能力声明时，用已写入的 score.total 投影为一维结果。"""
    block = (manifest.get("dimensions") or {}).get(dim_id) or {}
    caps = block.get("capabilities") or []
    if not caps:
        return None
    name = dim_meta.get("name") or dim_id
    sc = block.get("score") or {}
    try:
        total = float(sc.get("total", 0) or 0)
    except (TypeError, ValueError):
        total = 0.0
    total = min(max(total, 0.0), 4.0)
    details: list[str] = [
        f"source=capability_manifest dimension={dim_id}",
        (f"T1_avg={sc.get('T1_exists', 0)} T2_avg={sc.get('T2_healthy', 0)} " f"T3_avg={sc.get('T3_integrated', 0)}"),
    ]
    for line in block.get("score_detail_lines") or []:
        details.append(str(line))
    return {
        "dimension": name,
        "score": round(total, 1),
        "stars": _star(total),
        "details": details,
        "source": "manifest",
    }


def build_manifest_projection_meta(
    from_manifest: list[str],
    from_legacy: list[str],
    scoring_meta: dict,
) -> dict:
    """Wave 71：技能树输出中显式声明 manifest 机器分投影元数据（唯一母本声明）。"""
    return {
        "truth_source": "config/capability_manifest.json",
        "scoring_module": "scripts.agent.manifest_scoring.apply_manifest_scoring",
        "applied_at": scoring_meta.get("applied_at"),
        "connectivity_rate": scoring_meta.get("connectivity_rate"),
        "connectivity_total": scoring_meta.get("connectivity_total"),
        "dimension_ids_from_manifest": list(from_manifest),
        "dimension_ids_legacy_fallback": list(from_legacy),
    }


_LEGACY_SCANNERS = {
    "perception": scan_perception,
    "decision": scan_decision,
    "planning": scan_planning,
    "execution": scan_execution,
    "verification": scan_verification,
    "recovery": scan_recovery,
    "accumulation": scan_accumulation,
    "governance": scan_governance,
    "efficiency": scan_efficiency,
    "self_programming": scan_self_programming,
    "dual_brain": scan_dual_brain,
    "memory_bus": scan_memory_bus,
}


def _manifest_health_flags(manifest: dict) -> list:
    """能力账本新鲜度体检（2026-09-06 评分体检 ADR-0376）。

    旧行为：manifest 陈旧或条目指向不存在的文件时，评分管道默默接受，
    技能树分数看起来“低”但原因是账本陈旧——下游无法从分数区分。
    现在把陈旧天数与幽灵条目占比作为显式警告写进产物（分数不变，但可归因）。
    """
    flags: list = []
    last_scan = str(manifest.get("last_scan") or "")
    if last_scan:
        try:
            from datetime import datetime as _dt
            from datetime import timezone as _tz

            dt = _dt.fromisoformat(last_scan.replace("Z", "+00:00"))
            _now = _dt.now(_tz.utc)
            if dt.tzinfo is None:
                # 写方给的是无时区本地串：按本地补 tzinfo，避免 aware/naive 相减抛异常
                dt = dt.replace(tzinfo=_now.astimezone().tzinfo)
            age_days = (_now.astimezone(dt.tzinfo) - dt).total_seconds() / 86400
            flags.append(f"manifest_age_days={age_days:.1f}")
            if age_days > 7:
                flags.append(f"WARN manifest 陈旧 {age_days:.0f} 天未重扫（跑 capability_scanner --full）")
        except Exception as _exc:
            # 不把任何异常都归因成「不可解析」：带上异常类名，免得将来自身 bug 伪装成数据脏
            flags.append(f"WARN manifest last_scan 处理失败({type(_exc).__name__}): {last_scan[:32]}")
    else:
        flags.append("WARN manifest 无 last_scan 字段")
    caps = [c for block in (manifest.get("dimensions") or {}).values() for c in (block.get("capabilities") or [])]
    if caps:
        missing = [c for c in caps if not (BASE_DIR / str(c.get("file") or "")).exists()]
        ratio = len(missing) / len(caps)
        flags.append(f"capability_entries={len(caps)} missing_file={len(missing)}")
        if ratio >= 0.2:
            flags.append(
                f"WARN 能力账本 {ratio:.0%} 条目指向仓内不存在的文件（产品仓遗留/未重扫）→ 本分数仅反映本仓声明"
            )
    return flags


def _append_history(result: dict) -> None:
    """技能树分数时序（append-only）：旧版只有单份快照文件，无趋势可查。"""
    try:
        hist = DATA_DIR / "governance" / "skill_tree_history.jsonl"
        hist.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "ts": result.get("scan_time"),
            "total_score": result.get("total_score"),
            "max_score": result.get("max_score"),
            "health_pct": result.get("health_pct"),
            "dimensions": {str(d.get("dimension")): d.get("score") for d in result.get("dimensions") or []},
            "sources": {
                "manifest": (result.get("manifest_projection") or {}).get("dimension_ids_from_manifest"),
                "legacy": (result.get("manifest_projection") or {}).get("dimension_ids_legacy_fallback"),
            },
            "connectivity_rate": (result.get("manifest_projection") or {}).get("connectivity_rate"),
            "warnings": result.get("warnings") or [],
        }
        with hist.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001 - 时序不能阻断主评分
        print(f"  [WARN] skill_tree_history 写入失败: {exc}")


def full_scan() -> dict:
    """执行全量12维度扫描：manifest 优先，缺失维度 legacy 兜底。"""
    from scripts.agent.capability_scanner import MANIFEST_PATH, save_manifest

    manifest: dict = {}
    if MANIFEST_PATH.exists():
        try:
            manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            save_manifest(manifest)
        except Exception:
            manifest = {}
    health_flags = _manifest_health_flags(manifest) if manifest else ["WARN capability_manifest.json 缺失，全维度走 legacy"]

    dim_defs = _load_skill_tree_dimension_defs()
    if not dim_defs:
        dimensions = [
            scan_perception(),
            scan_decision(),
            scan_planning(),
            scan_execution(),
            scan_verification(),
            scan_recovery(),
            scan_accumulation(),
            scan_governance(),
            scan_efficiency(),
            scan_self_programming(),
            scan_dual_brain(),
            scan_memory_bus(),
        ]
        from_manifest: list[str] = []
        from_legacy = ["all_dimensions_no_config"]
    else:
        dimensions = []
        from_manifest: list[str] = []
        from_legacy: list[str] = []
        for dim_id, meta in dim_defs.items():
            proj = _manifest_dimension_projection(dim_id, meta, manifest)
            if proj is not None:
                dimensions.append(proj)
                from_manifest.append(dim_id)
                continue
            fn = _LEGACY_SCANNERS.get(dim_id)
            if fn:
                row = fn()
                row["source"] = "legacy_scan"
                dimensions.append(row)
                from_legacy.append(dim_id)

    total = sum(d["score"] for d in dimensions)
    max_total = 4.0 * len(dimensions)

    scoring_meta = manifest.get("_scoring_meta") or {}

    manifest_projection = build_manifest_projection_meta(from_manifest, from_legacy, scoring_meta)

    result = {
        "scan_time": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "scan_version": "3.0",
        "total_score": round(total, 1),
        "max_score": max_total,
        "health_pct": round(total / max_total * 100, 1) if max_total else 0.0,
        "dimensions": dimensions,
        "manifest_projection": manifest_projection,
        "v3_metadata": {
            "dimension_count": len(dimensions),
            "new_dimensions": ["D10", "D11", "D12"],
            "scoring_tiers": ["T1_exists", "T2_healthy", "T3_integrated"],
            "manifest_source": str(Path("config/capability_manifest.json")),
            "unified_scoring": {
                "mode": "manifest_primary_legacy_fallback",
                "dimensions_from_manifest": from_manifest,
                "dimensions_legacy_fallback": from_legacy,
                "connectivity_rate": scoring_meta.get("connectivity_rate"),
                "manifest_scoring_applied_at": scoring_meta.get("applied_at"),
            },
        },
        "phase": "技能树 v3.0 — manifest 统一评分 + legacy 兜底",
        "warnings": health_flags,
    }

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_history(result)

    return result


def main():
    parser = argparse.ArgumentParser(description="SIQQIS_CORE技能树12维度扫描 v3.0")
    parser.add_argument("--json", action="store_true", help="输出JSON格式")
    parser.add_argument("--daemon", action="store_true", help="静默模式（daemon调用）")
    args = parser.parse_args()

    result = full_scan()

    if args.json or args.daemon:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"\n{'='*60}")
        print(f"  SIQQIS_CORE 技能树扫描 v3.0 | {result['phase']}")
        print(f"  总分: {result['total_score']}/{result['max_score']} ({result['health_pct']}%)")
        print(f"{'='*60}\n")
        for d in result["dimensions"]:
            label = d.get("name", d["dimension"])
            print(f"  {d['stars']:6s} {label:8s} ({d['score']:.1f}/4)")
            for detail in d["details"]:
                sym = "✓" if "✓" in detail else "✗"
                print(f"         {detail}")
            print()


if __name__ == "__main__":
    main()
