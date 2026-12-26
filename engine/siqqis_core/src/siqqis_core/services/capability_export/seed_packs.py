"""
Seed capability packs for OneTake business agents.

修改前置条件:
- 必读 `docs/platform/SIQQIS_SIQQIS_ONE_WAY_ENABLEMENT_ARCHITECTURE.md`
- 必读 `docs/platform/SIQQIS_SIQQIS_CAPABILITY_PACK_AND_SYNC_SPEC.md`

修改约束:
- 这里只生成首批业务能力包，不生成系统主权能力包
- 管道工能力包不得包含代码功能修改动作
"""

from __future__ import annotations

from siqqis_core.services.capability_compiler import CapabilityCompiler, CapabilityPack


def build_seed_packs() -> list[CapabilityPack]:
    compiler = CapabilityCompiler()
    return [
        compiler.compile_pack(
            capability_id="dazhi.summary_pack.v1",
            name="大致摘要能力包",
            target_agent_ids=["dazhi"],
            category="summary",
            risk_level="L0",
            actions=[{"action": "summarize_status", "allowed": True}],
            prompts={"system_summary": "面向业务侧做摘要、解释、转发。"},
            examples=[],
            contract={
                "inputs": {"required": ["conversation_context"]},
                "outputs": {"required": ["summary"]},
            },
        ),
        compiler.compile_pack(
            capability_id="dispatch.queue_strategy_pack.v1",
            name="塔台调度策略能力包",
            target_agent_ids=["dispatch"],
            category="dispatch",
            risk_level="L1",
            actions=[{"action": "apply_queue_strategy", "allowed": True}],
            prompts={"system_summary": "面向业务侧做调度优先级与重试策略建议。"},
            examples=[],
            contract={
                "inputs": {"required": ["queue_snapshot", "task_context"]},
                "outputs": {"required": ["strategy"]},
            },
        ),
        compiler.compile_pack(
            capability_id="director.single_flow_execution.v1",
            name="导演单链执行能力包",
            target_agent_ids=["director"],
            category="execution",
            risk_level="L1",
            actions=[{"action": "control_single_flow", "allowed": True}],
            prompts={"system_summary": "面向业务侧做单链执行控制、步骤级重试与总结。"},
            examples=[],
            contract={
                "inputs": {"required": ["flow_snapshot", "task_context"]},
                "outputs": {"required": ["execution_plan"]},
            },
        ),
        compiler.compile_pack(
            capability_id="plumber.wiring_diagnosis.v1",
            name="管道工连线排障能力包",
            target_agent_ids=["plumber"],
            category="diagnosis",
            risk_level="L1",
            actions=[
                {"action": "analyze_wiring", "allowed": True},
                {"action": "fix_wiring_mapping", "allowed": True},
                {"action": "modify_code_logic", "allowed": False},
            ],
            prompts={"system_summary": "只负责流水线连线、数据流、链路排障与上报。"},
            examples=[],
            contract={
                "inputs": {"required": ["workflow_snapshot", "error_context"]},
                "outputs": {"required": ["summary", "diagnosis", "recommended_actions"]},
            },
        ),
        compiler.compile_pack(
            capability_id="creative.task_structuring.v1",
            name="创编助手任务成形能力包",
            target_agent_ids=["creative_assistant"],
            category="creative",
            risk_level="L0",
            actions=[{"action": "structure_task", "allowed": True}],
            prompts={"system_summary": "负责需求澄清、任务结构化、素材整理。"},
            examples=[],
            contract={
                "inputs": {"required": ["user_idea"]},
                "outputs": {"required": ["task_brief"]},
            },
        ),
    ]
