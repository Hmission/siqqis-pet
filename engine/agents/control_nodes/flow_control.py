"""
<!-- D-FORMAT:v1 -->
流程控制节点：branch、switch、loop、retry、sequence、merge、delay

修改前置条件:
- 读 docs/workflow_studio/CANVAS_RENOVATION_SPEC.md 了解节点注册规范
- 查 scripts/check_node_fullstack.py 确认前后端一致性检查逻辑

修改约束:
- P12铁律: 节点视觉属性(label/icon/color)只在此处 register_agent() 定义，前端不硬编码
- v1.1: executor_class 参数保留用于自描述，运行时执行统一走 NODE_TYPE_HANDLERS
- 新增/删除节点必须同步修改前端 context_menu_config.js 和 pin_system.js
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
from agents.control_nodes.retry_node_executor import RetryNodeExecutor


def register_branch_node():
    """注册条件分支节点（Branch Node）"""
    register_agent(
        node_type_id="branch_node",
        name="条件分支",
        description="根据布尔条件选择执行路径（True/False）",
        category=AgentCategory.LOGIC,
        icon="🔀",
        color="#1890ff",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[
            PortDefinition("condition", PortType.DATA, "条件值", required=True),
        ],
        output_ports=[],  # 无数据输出，只有执行输出
        config_schema=[
            ConfigField(
                name="condition_expression",
                field_type="textarea",
                label="条件表达式",
                default="",
                description="JavaScript表达式，返回true/false"
            ),
        ],
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )


def register_switch_node():
    """注册开关节点（Switch Node）"""
    register_agent(
        node_type_id="switch_node",
        name="开关节点",
        description="根据数据值选择执行路径（多分支）",
        category=AgentCategory.LOGIC,
        icon="🔁",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "输入值", required=True, semantic_name="value"),
        ],
        output_ports=[],  # 无数据输出，只有执行输出
        config_schema=[
            ConfigField(
                name="switch_type",
                field_type="select",
                label="开关类型",
                default="string",
                options=[
                    {"value": "string", "label": "字符串"},
                    {"value": "number", "label": "数字"},
                    {"value": "enum", "label": "枚举"},
                ]
            ),
            ConfigField(
                name="cases",
                field_type="textarea",
                label="分支选项（JSON）",
                default='["选项1", "选项2", "选项3"]',
                description='分支选项列表，例如：["通过", "失败", "重试"]'
            ),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_loop_node():
    """注册循环节点（Loop Node）"""
    register_agent(
        node_type_id="loop_node",
        name="循环节点",
        description="循环执行某些步骤，直到条件满足",
        category=AgentCategory.LOGIC,
        icon="🔁",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[
            PortDefinition("loop_condition", PortType.DATA, "循环条件", required=True),
        ],
        output_ports=[],  # 无数据输出，只有执行输出
        config_schema=[
            ConfigField(
                name="max_iterations",
                field_type="number",
                label="最大循环次数",
                default=10,
                min_value=1,
                max_value=100,
                description="防止无限循环"
            ),
            ConfigField(
                name="loop_condition_expression",
                field_type="textarea",
                label="循环条件表达式",
                default="true",
                description="JavaScript表达式，返回true继续循环，false退出循环"
            ),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_retry_node():
    """注册回退节点（Retry Node）"""
    register_agent(
        node_type_id="retry_node",
        name="回退节点",
        description="回退到前面的节点重新执行",
        category=AgentCategory.LOGIC,
        icon="↩️",
        color="#ff4d4f",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[],  # 无数据输入
        output_ports=[],  # 无数据输出，只有执行输出
        config_schema=[
            ConfigField(
                name="retry_steps",
                field_type="number",
                label="回退步数",
                default=1,
                min_value=1,
                max_value=10,
                description="回退到前面第几个节点"
            ),
            ConfigField(
                name="target_node_id",
                field_type="string",
                label="目标节点ID",
                default="",
                description="直接指定回退目标节点ID（可选）"
            ),
            ConfigField(
                name="max_retries",
                field_type="number",
                label="最大重试次数",
                default=3,
                min_value=1,
                max_value=10,
                description="防止无限回退"
            ),
        ],
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
        executor_class=RetryNodeExecutor,
    )


def register_sequence_node():
    """注册序列节点（Sequence Node）"""
    register_agent(
        node_type_id="sequence_node",
        name="序列节点",
        description="按顺序执行多个输出（并行启动）",
        category=AgentCategory.LOGIC,
        icon="📋",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[],  # 无数据输入
        output_ports=[],  # 无数据输出，只有执行输出
        config_schema=[
            ConfigField(
                name="output_count",
                field_type="number",
                label="输出数量",
                default=3,
                min_value=2,
                max_value=10,
                description="并行输出的数量"
            ),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_merge_node():
    """注册合并节点（Merge Node）"""
    register_agent(
        node_type_id="merge_node",
        name="合并节点",
        description="等待多个输入后继续执行",
        category=AgentCategory.LOGIC,
        icon="🔗",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[],  # 无数据输入（只有执行输入）
        output_ports=[],  # 无数据输出，只有执行输出
        config_schema=[
            ConfigField(
                name="input_count",
                field_type="number",
                label="输入数量",
                default=3,
                min_value=2,
                max_value=10,
                description="需要等待的输入数量"
            ),
            ConfigField(
                name="wait_all",
                field_type="boolean",
                label="等待所有输入",
                default=True,
                description="是否等待所有输入都到达后才继续"
            ),
        ],
        design_doc="docs/workflow_studio/TEXT_MERGE_NODE_DESIGN.md",
    )


def register_delay_node():
    """注册延迟节点（Delay Node）"""
    register_agent(
        node_type_id="delay_node",
        name="延迟节点",
        description="延迟执行指定时间",
        category=AgentCategory.LOGIC,
        icon="⏱️",
        color="#8c8c8c",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.ALL],
        supports_sub_workflow=False,
        input_ports=[],  # 无数据输入
        output_ports=[],  # 无数据输出，只有执行输出
        config_schema=[
            ConfigField(
                name="delay_seconds",
                field_type="number",
                label="延迟时间（秒）",
                default=1.0,
                min_value=0.1,
                max_value=3600,
                description="延迟执行的秒数"
            ),
        ],
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )
