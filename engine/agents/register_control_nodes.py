"""
<!-- D-FORMAT:v1 -->
注册控制节点（薄壳）— 委托 agents.control_nodes 实现

控制节点用于执行逻辑编排，详见各子模块：
- flow_control: branch、switch、loop、retry、sequence、merge、delay
- qc_nodes: loop_counter、qc_output_param、human_qc、task_monitor、qc_condition、
  split_structure_qc_node、qc_result_structure_qc_node
- data_nodes: task_split、data_output、data_input、project_context、debug_snapshot_select、
  multimodal_data_pack、image_grid_cut、editing_execution、video_compositing；
  text_input、script_input、text_param、image_param、video_param、audio_param、
  system_prompt、template_prompt、text_merge、run_mode_switch、import_image、import_video、
  import_audio、import_node

修改前置条件:
- 读 docs/workflow_studio/CANVAS_RENOVATION_SPEC.md 了解节点注册规范
- 查 scripts/check_node_fullstack.py 确认前后端一致性检查逻辑
- 查对端: human_review/web_ui/src/features/canvas-menus/ + human_review/web_ui/src/features/pins/

修改约束:
- 本文件为薄壳，实际实现在 agents/control_nodes/ 子模块
- 新增节点须在 control_nodes 对应子模块实现，并于此调用 register_all_control_nodes 时已包含
- P12铁律: 节点视觉属性(label/icon/color)只在子模块 register_agent() 定义，前端不硬编码
- 完成后跑 python scripts/check_node_fullstack.py 验证前后端一致
"""

from agents.control_nodes import (
    register_all_control_nodes,
    TaskDispatchExecutor,
    register_task_split_node,
    register_data_select_node,
    register_data_output_node,
    register_data_input_node,
    register_human_qc_node,
    register_split_structure_qc_node,
    register_qc_result_structure_qc_node,
)

REGISTERED_QC_CONTROL_NODE_TYPES = [
    "human_qc_node",
    "split_structure_qc_node",
    "qc_result_structure_qc_node",
]

REGISTERED_CONTROL_NODE_TYPES = [
    "data_select_node",
]

# 向后兼容：外部可继续 from agents.register_control_nodes import register_all_control_nodes
# 单节点注册函数供测试等场景使用
__all__ = [
    "register_all_control_nodes",
    "TaskDispatchExecutor",
    "register_task_split_node",
    "register_data_select_node",
    "register_data_output_node",
    "register_data_input_node",
    "register_human_qc_node",
    "register_split_structure_qc_node",
    "register_qc_result_structure_qc_node",
    "REGISTERED_QC_CONTROL_NODE_TYPES",
    "REGISTERED_CONTROL_NODE_TYPES",
]
