"""
Return hooks 包。各增强模块在此注册钩子到 agent_router_hooks。
导入本包时自动注册所有可用钩子。
"""

from scripts.agent.agent_router_hooks import register_return_hook

# E1: Checkpoint
try:
    from scripts.hooks.checkpoint import checkpoint_hook

    register_return_hook("checkpoint", checkpoint_hook)
except ImportError:
    pass

# E3: Validation (第二批添加)
try:
    from scripts.hooks.validation import validation_hook

    register_return_hook("validation", validation_hook)
except ImportError:
    pass

# E5: Exception pattern learning (第一批添加)
try:
    from scripts.hooks.exception_learn import exception_learn_hook

    register_return_hook("exception_learn", exception_learn_hook)
except ImportError:
    pass

# E9: Auto test (第三批添加)
try:
    from scripts.hooks.auto_test import auto_test_hook

    register_return_hook("auto_test", auto_test_hook)
except ImportError:
    pass

# E10: Debug duration tracking (第五批添加)
try:
    from scripts.hooks.debug_track import debug_track_hook

    register_return_hook("debug_track", debug_track_hook)
except ImportError:
    pass

# E11: Criteria check / 语义验收 (P3规划链增强)
try:
    from scripts.hooks.criteria_check import criteria_check_hook

    register_return_hook("criteria_check", criteria_check_hook)
except ImportError:
    pass

# L0: Cursor执行环境监测 (感知Spike)
try:
    from scripts.hooks.cursor_monitor import cursor_monitor_hook

    register_return_hook("cursor_monitor", cursor_monitor_hook)
except ImportError:
    pass

# W5b: Session checkpoint (能力耦合 A6)
try:
    from scripts.hooks.session_checkpoint import session_checkpoint_hook

    register_return_hook("session_checkpoint", session_checkpoint_hook)
except ImportError:
    pass

# W6: Model usage audit (能力耦合 A7)
try:
    from scripts.hooks.model_usage_audit import model_usage_audit_hook

    register_return_hook("model_usage_audit", model_usage_audit_hook)
except ImportError:
    pass

# W7: 谛听 · 思维链质检 (7维度审计：D1-D6 + ADR-0384 E5 实装的 D7 声明vs实际)
try:
    from scripts.hooks.thinking_chain_audit import thinking_chain_audit_hook

    register_return_hook("thinking_chain_audit", thinking_chain_audit_hook)
except ImportError:
    pass

# ADR-0384 E6: 獬豸 · 四引领督查（SKILL 与 WAVE-68 早已宣称本 hook 自动触发，实体至本轮才补齐）
# GT07 声明必须有实体；产出写 data/governance/supervision_alerts.jsonl（clean 也留痕）
try:
    from scripts.hooks.four_leadership_inspection import four_leadership_inspection_hook

    register_return_hook("four_leadership_inspection", four_leadership_inspection_hook)
except ImportError:
    pass

# MoE v4: 影子学习触发器（副脑 单模型）
try:
    from scripts.hooks.shadow_trigger_hook import shadow_trigger_hook

    register_return_hook("shadow_trigger", shadow_trigger_hook)
except ImportError:
    pass

# MoE v4: 执行统计（必须在 shadow_trigger 之后注册）
try:
    from scripts.hooks.moe_stats_hook import moe_stats_hook

    register_return_hook("moe_stats", moe_stats_hook)
except ImportError:
    pass

# MoE v4: Session token 估算累加器
try:
    from scripts.hooks.token_estimation import token_estimation_hook

    register_return_hook("token_estimation", token_estimation_hook)
except ImportError:
    pass

# Wave 20: Gov DB 双写（chain_logs + routing_events）
try:
    from scripts.hooks.gov_db_write import gov_db_write_hook

    register_return_hook("gov_db_write", gov_db_write_hook)
except ImportError:
    pass

# Wave 42.5: Return 反馈写入（spot_check/deviation/pitfall → feedback_events）
try:
    from scripts.hooks.feedback_persist import _feedback_persist_hook

    register_return_hook("feedback_persist", _feedback_persist_hook)
except ImportError:
    pass

# D8: Evolution lineage tracking (9D Memory Bus)
try:
    from scripts.hooks.evolution_lineage_hook import evolution_lineage_hook

    register_return_hook("evolution_lineage", evolution_lineage_hook)
except ImportError:
    pass

# Global retro recon: major-task auto collect + readback
try:
    from scripts.hooks.global_retro_collect_hook import global_retro_collect_hook

    register_return_hook("global_retro_collect", global_retro_collect_hook)
except ImportError:
    pass

# Module Knowledge: 模块元信息/链路/依赖/cognitive_map 任一变更 → 后台刷新 SOP
try:
    from scripts.hooks.module_knowledge_hook import module_knowledge_hook

    register_return_hook("module_knowledge_refresh", module_knowledge_hook)
except ImportError:
    pass

# 思考框架星图 · 程序化埋点：扫 return 文本 · 命中 8 节点关键词 → record usage.jsonl
# 锚: docs/platform/SIQQIS_THINKING_FRAMEWORK_ORRERY_DESIGN.md
try:
    from scripts.hooks.framework_usage_hook import framework_usage_hook

    register_return_hook("framework_usage", framework_usage_hook)
except ImportError:
    pass

# reflex_arc 自动 suggest：return 时根据 task_context 调 think_tool suggest --record
# 锚: scripts/hooks/think_suggest_hook.py · reflex_arc_design 节点焊入
try:
    from scripts.hooks.think_suggest_hook import think_suggest_hook

    register_return_hook("think_suggest", think_suggest_hook)
except ImportError:
    pass

# 编剧小组·域内 return 硬闸（2026-10-04 方案 v4）：仅当 agent 属编剧链且变更含剧本域产物时跑 baseline_check。
# 域内双条件命中·非全局（对齐 _BASELINE_S01.md「禁挂全局钩子」纪律：对非编剧域零影响）。
try:
    from scripts.hooks.bianju_chain_gate import bianju_chain_gate_hook

    register_return_hook("bianju_chain_gate", bianju_chain_gate_hook)
except ImportError:
    pass
