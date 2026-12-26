"""
预览输出节点注册

用于在画布中预览节点输出的对应数据，不打断数据流逻辑。
包括：文本输出、图像输出、视频输出、音频输出节点。
Phase 4: 新增统一 preview_node（config.media_type 区分），旧节点保留向后兼容。
"""

from agents.agent_registry import (
    get_registry,
    register_agent,
    AgentNodeDefinition,
    AgentCategory,
    PortType,
    PortDefinition,
    ConfigField,
    NodeType,
    NodeLevel,
)

def register_preview_nodes():
    """注册所有预览输出节点"""
    registry = get_registry()
    
    # 文本输出节点
    registry.register(AgentNodeDefinition(
        node_type_id="preview_text_node",
        name="文本输出",
        description="预览文本数据，透传给下游",
        category=AgentCategory.IO,
        cluster_id=None,
        icon="📄",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "文本输入", required=True, semantic_name="textIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "文本输出（透传）", semantic_name="text_preview"),
        ],
        config_schema=[],  # 预览节点无需配置
        design_doc="docs/workflow_studio/PREVIEW_AND_OUTPUT_NODES_DESIGN.md",
    ))
    
    # 图像输出节点
    # 使用 IMAGE 类型输入，接收上游 API 节点的图像输出
    registry.register(AgentNodeDefinition(
        node_type_id="preview_image_node",
        name="图像输出",
        description="预览图像数据（URL或Base64），透传给下游",
        category=AgentCategory.IO,
        cluster_id=None,
        icon="🖼️",
        color="#1890ff",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            # 主输入：IMAGE 类型，接收图像数据
            PortDefinition("imageIn", PortType.IMAGE, "图像输入", required=True),
        ],
        output_ports=[
            PortDefinition("imageOut", PortType.IMAGE, "图像输出（透传）", semantic_name="image_preview"),
            PortDefinition("image_output", PortType.IMAGE, "图像输出", semantic_name="image_output"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/PREVIEW_AND_OUTPUT_NODES_DESIGN.md",
    ))
    
    # 视频输出节点
    registry.register(AgentNodeDefinition(
        node_type_id="preview_video_node",
        name="视频输出",
        description="预览视频数据（URL），透传给下游",
        category=AgentCategory.IO,
        cluster_id=None,
        icon="🎬",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("videoIn", PortType.VIDEO, "视频输入", required=True),
        ],
        output_ports=[
            PortDefinition("videoOut", PortType.VIDEO, "视频输出（透传）", semantic_name="video_preview"),
            PortDefinition("video_output", PortType.VIDEO, "视频输出", semantic_name="video_output"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/PREVIEW_AND_OUTPUT_NODES_DESIGN.md",
    ))
    
    # 音频输出节点
    registry.register(AgentNodeDefinition(
        node_type_id="preview_audio_node",
        name="音频输出",
        description="预览音频数据（URL），透传给下游",
        category=AgentCategory.IO,
        cluster_id=None,
        icon="🎵",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        input_ports=[
            PortDefinition("audioIn", PortType.AUDIO, "音频输入", required=True),
        ],
        output_ports=[
            PortDefinition("audioOut", PortType.AUDIO, "音频输出（透传）", semantic_name="audio_preview"),
            PortDefinition("audio_output", PortType.AUDIO, "音频输出", semantic_name="audio_output"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/PREVIEW_AND_OUTPUT_NODES_DESIGN.md",
    ))

    # Phase 4: 统一预览节点（保留旧节点用于向后兼容）
    register_preview_node()


def register_preview_node():
    """注册统一预览节点（Phase 4: 4→1 合并，config.media_type 区分渲染）"""
    register_agent(
        node_type_id="preview_node",
        name="预览",
        description="预览数据（文本/图像/视频/音频）",
        category=AgentCategory.UTILITY,
        icon="👁️",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "预览数据", required=True),
        ],
        output_ports=[],
        config_schema=[
            ConfigField(name="media_type", field_type="select", label="媒体类型", default="text",
                       options=[
                           {"value": "text", "label": "文本"},
                           {"value": "image", "label": "图像"},
                           {"value": "video", "label": "视频"},
                           {"value": "audio", "label": "音频"},
                       ]),
        ],
        design_doc="docs/workflow_studio/PREVIEW_OUTPUT_NODES_DESIGN.md",
    )


# 自动注册
register_preview_nodes()
