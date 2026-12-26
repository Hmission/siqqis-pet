"""
<!-- D-FORMAT:v1 -->
控制节点注册包：flow_control、qc_nodes、data_nodes

修改前置条件:
- 新增节点须在对应子模块实现后，于 register_all_control_nodes 中调用
- 查 scripts/check_node_fullstack.py 确认前后端一致性检查逻辑

修改约束:
- 对外仅导出 register_all_control_nodes；子模块内部函数不对外暴露
- TaskDispatchExecutor 从 qc_nodes 导出，供外部引用（如 node_registry 路径解析）
"""

from agents.control_nodes.flow_control import (
    register_branch_node,
    register_switch_node,
    register_loop_node,
    register_retry_node,
    register_sequence_node,
    register_merge_node,
    register_delay_node,
)
from agents.control_nodes.qc_nodes import (
    register_loop_counter_node,
    register_qc_output_param_node,
    register_human_qc_node,
    register_task_monitor_node,
    register_qc_condition_node,
    register_split_structure_qc_node,
    register_qc_result_structure_qc_node,
    TaskDispatchExecutor,
)
from agents.control_nodes.data_nodes import (
    register_data_select_node,
    register_task_split_node,
    register_data_output_node,
    register_data_input_node,
    register_project_context_node,
    register_debug_snapshot_select_node,
    register_multimodal_data_pack_node,
    register_role_batch_prepare_node,
    register_batch_fanin_gate_node,
    register_shot_asset_prepare_node,
    register_image_grid_cut_node,
    register_editing_execution_node,
    register_video_compositing_node,
    register_text_input_node,
    register_script_input_node,
    register_text_param_node,
    register_image_param_node,
    register_video_param_node,
    register_video_reference_images_param_node,
    register_audio_param_node,
    register_system_prompt_node,
    register_template_prompt_node,
    register_text_merge_node,
    register_run_mode_switch_node,
    register_import_image_node,
    register_import_video_node,
    register_import_audio_node,
    register_import_node,
)


def register_all_control_nodes():
    """注册所有控制节点"""
    # 流程控制
    register_branch_node()
    register_switch_node()
    register_loop_node()
    register_retry_node()
    register_sequence_node()
    register_merge_node()
    register_delay_node()
    # QC 与任务控制
    register_loop_counter_node()
    register_qc_output_param_node()
    register_human_qc_node()
    register_task_monitor_node()
    register_qc_condition_node()
    register_split_structure_qc_node()
    register_qc_result_structure_qc_node()
    # 数据节点
    register_data_select_node()
    register_task_split_node()
    register_data_output_node()
    register_data_input_node()
    register_project_context_node()
    register_debug_snapshot_select_node()
    register_multimodal_data_pack_node()
    register_role_batch_prepare_node()
    register_batch_fanin_gate_node()
    register_shot_asset_prepare_node()
    register_image_grid_cut_node()
    register_editing_execution_node()
    register_video_compositing_node()
    # IO 节点（前端已有、后端补注册）
    register_text_input_node()
    register_script_input_node()
    register_text_param_node()
    register_image_param_node()
    register_video_param_node()
    register_video_reference_images_param_node()
    register_audio_param_node()
    register_system_prompt_node()
    register_template_prompt_node()
    register_text_merge_node()
    register_run_mode_switch_node()
    register_import_image_node()
    register_import_video_node()
    register_import_audio_node()
    register_import_node()


__all__ = [
    "register_all_control_nodes",
    "TaskDispatchExecutor",
    "register_task_split_node",
    "register_data_output_node",
    "register_data_input_node",
    "register_data_select_node",
    "register_split_structure_qc_node",
    "register_qc_result_structure_qc_node",
]
