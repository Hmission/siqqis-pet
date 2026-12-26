"""
注册事件节点（事件开始、事件结束）

事件节点用于控制工作流的执行入口和出口：
- Event Start Node: 事件开始节点（执行入口）
- Event End Node: 事件结束节点（执行终点）

注意：原 output_node（画布输出）已废弃并删除（2026-02-10），
通用出参功能由 data_output_node（数据出参）统一承载，见 register_control_nodes.py。
"""

from agents.agent_registry import (
    register_agent,
    AgentCategory,
    PortDefinition,
    PortType,
    ConfigField,
    NodeType,
    NodeLevel,
)


def register_all_event_nodes():
    """注册所有事件节点"""
    register_event_start_node()
    register_event_end_node()


# ============================================================
# 事件开始节点
# ============================================================

def register_event_start_node():
    """注册事件开始节点（Event Start Node）"""
    register_agent(
        node_type_id="event_start_node",
        name="事件开始",
        description="工作流执行入口，只有连接到它的节点才会执行",
        category=AgentCategory.LOGIC,
        icon="⚡",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[],   # 无数据输入
        output_ports=[],  # 无数据输出
        config_schema=[],
        has_execution_in=False,
        has_execution_out=True,
        design_doc="docs/workflow_studio/EVENT_START_END_AND_OUTPUT_NODES_PLANNING.md",
    )


# ============================================================
# 事件结束节点
# ============================================================

def register_event_end_node():
    """注册事件结束节点（Event End Node）"""
    register_agent(
        node_type_id="event_end_node",
        name="事件结束",
        description="工作流执行终点，执行到此结束",
        category=AgentCategory.LOGIC,
        icon="⛔",
        color="#ff4d4f",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[],   # 无数据输入
        output_ports=[],  # 无数据输出
        config_schema=[],
        has_execution_in=True,    # 终点：有执行输入
        has_execution_out=False,  # 终点：无执行输出
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )
