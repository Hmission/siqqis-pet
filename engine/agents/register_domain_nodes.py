"""
注册领域节点（视频制作域：集群 + 智能体）

13 个集群：分镜脚本、角色设计、分镜图像、视频片段、配音、配乐、音效、
合成、场景规划、镜头生成、镜头后处理、动画、通用音频。

14 个智能体：角色设计、角色质检、分镜图像生成、分镜图像质检、视频生成、
视频质检、配音生成、配音质检、配乐生成、配乐质检、音效生成、音效质检、
合成、最终视频质检。

修改前置条件:
- 读 docs/workflow_studio/PIN_SSOT_MASTER_PLAN.md 了解引脚规范
- 查 scripts/check_node_fullstack.py 确认前后端一致性

修改约束:
- P12铁律: 节点视觉属性(label/icon/color)只在此处 register_agent() 定义
- 新增/删除节点必须同步修改前端 context_menu_config.js 和 pin_system.js
"""

from agents.agent_registry import (
    register_agent,
    AgentCategory,
    PortDefinition,
    PortType,
    NodeType,
    NodeLevel,
)


# ============================================================
# 13 个集群（主画布可用）
# ============================================================

def _build_standard_cluster_input_ports():
    return [
        PortDefinition("dataIn", PortType.DATA, "数据", required=False),
        PortDefinition("imageIn", PortType.IMAGE, "图像", required=False),
        PortDefinition("audioIn", PortType.AUDIO, "音频", required=False),
        PortDefinition("videoIn", PortType.VIDEO, "视频", required=False),
    ]


def _build_standard_cluster_output_ports():
    return [
        PortDefinition("dataOut", PortType.DATA, "数据", required=False),
        PortDefinition("imageOut", PortType.IMAGE, "图像", required=False),
        PortDefinition("audioOut", PortType.AUDIO, "音频", required=False),
        PortDefinition("videoOut", PortType.VIDEO, "视频", required=False),
    ]

def register_storyboard_cluster():
    register_agent(
        node_type_id="storyboard_cluster",
        name="分镜脚本集群",
        description="从编创中心获取脚本,生成完整的分镜头脚本JSON结构",
        category=AgentCategory.GENERATION,
        icon="📖",
        color="#1890ff",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/pipeline/MAIN_PIPELINE_DESIGN.md",
    )


def register_character_cluster():
    register_agent(
        node_type_id="character_cluster",
        name="角色设计集群",
        description="根据分镜脚本和角色描述,生成角色设计图像",
        category=AgentCategory.GENERATION,
        icon="👤",
        color="#722ed1",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_scene_image_cluster():
    register_agent(
        node_type_id="scene_image_cluster",
        name="分镜图像集群",
        description="根据分镜脚本生成分镜画面图像",
        category=AgentCategory.GENERATION,
        icon="🖼️",
        color="#13c2c2",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_video_segment_cluster():
    register_agent(
        node_type_id="video_segment_cluster",
        name="视频片段集群",
        description="将分镜画面合成为视频片段",
        category=AgentCategory.GENERATION,
        icon="🎬",
        color="#eb2f96",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_voiceover_cluster():
    register_agent(
        node_type_id="voiceover_cluster",
        name="配音集群",
        description="根据分镜脚本生成配音",
        category=AgentCategory.GENERATION,
        icon="🎙️",
        color="#9254de",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_bgm_cluster():
    register_agent(
        node_type_id="bgm_cluster",
        name="配乐集群",
        description="根据分镜脚本生成配乐",
        category=AgentCategory.GENERATION,
        icon="🎵",
        color="#b37feb",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_sfx_cluster():
    register_agent(
        node_type_id="sfx_cluster",
        name="音效集群",
        description="根据分镜脚本生成音效",
        category=AgentCategory.GENERATION,
        icon="🔊",
        color="#d3adf7",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_compositing_cluster():
    register_agent(
        node_type_id="compositing_cluster",
        name="视频合成集群",
        description="将视频片段、配音/配乐/音效和画面合成为最终视频",
        category=AgentCategory.GENERATION,
        icon="🎞️",
        color="#fa8c16",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_scene_planning_cluster():
    register_agent(
        node_type_id="scene_planning_cluster",
        name="场景规划集群",
        description="分析剧本内容，规划场景结构和镜头组",
        category=AgentCategory.GENERATION,
        icon="📋",
        color="#52c41a",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_shot_generation_cluster():
    register_agent(
        node_type_id="shot_generation_cluster",
        name="镜头生成集群",
        description="根据场景规划拆解镜头组，生成9宫格镜头并切分命名",
        category=AgentCategory.GENERATION,
        icon="🔲",
        color="#1890ff",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_shot_postprocess_cluster():
    register_agent(
        node_type_id="shot_postprocess_cluster",
        name="镜头后处理集群",
        description="对生成的镜头进行度量识别和分镜头修复",
        category=AgentCategory.GENERATION,
        icon="🔧",
        color="#13c2c2",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_animation_cluster():
    register_agent(
        node_type_id="animation_cluster",
        name="动画集群",
        description="根据镜头图像进行动画规划和生成",
        category=AgentCategory.GENERATION,
        icon="🎞️",
        color="#eb2f96",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DOMAIN_CLUSTER_NODES_DESIGN.md",
    )


def register_audio_cluster():
    register_agent(
        node_type_id="audio_cluster",
        name="通用音频集群",
        description="通用音频处理集群",
        category=AgentCategory.GENERATION,
        icon="🎧",
        color="#722ed1",
        node_type=NodeType.CLUSTER,
        allowed_levels=[NodeLevel.MAIN_CANVAS],
        supports_sub_workflow=True,
        input_ports=_build_standard_cluster_input_ports(),
        output_ports=_build_standard_cluster_output_ports(),
        config_schema=[],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/AUDIO_CLUSTER_THREE_SLOTS_UPGRADE_PLANNING.md",
    )


# ============================================================
# 14 个智能体（集群内部画布可用）
# ============================================================

def register_character_design_agent():
    register_agent(
        node_type_id="character_design_agent",
        name="角色设计",
        description="角色设计",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="character_cluster",
        icon="👤",
        color="#722ed1",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "角色描述", semantic_name="textOut"),
            PortDefinition("imageOut", PortType.IMAGE, "角色设计图"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_character_design_qc_agent():
    register_agent(
        node_type_id="character_design_qc_agent",
        name="角色设计质检",
        description="角色设计质检",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="character_cluster",
        icon="✅",
        color="#52c41a",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "角色描述", required=True, semantic_name="textIn"),
            PortDefinition("imageIn", PortType.IMAGE, "角色设计图", required=True),
        ],
        output_ports=[],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_scene_image_gen_agent():
    register_agent(
        node_type_id="scene_image_gen_agent",
        name="分镜图像生成",
        description="分镜图像生成",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="scene_image_cluster",
        icon="🖼️",
        color="#13c2c2",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "分镜描述", semantic_name="textOut"),
            PortDefinition("imageOut", PortType.IMAGE, "分镜画面"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_scene_image_qc_agent():
    register_agent(
        node_type_id="scene_image_qc_agent",
        name="分镜图像质检",
        description="分镜图像质检",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="scene_image_cluster",
        icon="✅",
        color="#52c41a",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "分镜描述", required=True, semantic_name="textIn"),
            PortDefinition("imageIn", PortType.IMAGE, "分镜画面", required=True),
        ],
        output_ports=[],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_video_gen_agent():
    register_agent(
        node_type_id="video_gen_agent",
        name="视频片段生成",
        description="视频片段生成",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="video_segment_cluster",
        icon="🎬",
        color="#eb2f96",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "片段元数据", semantic_name="textOut"),
            PortDefinition("videoOut", PortType.VIDEO, "视频片段"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_video_gen_qc_agent():
    register_agent(
        node_type_id="video_gen_qc_agent",
        name="视频片段质检",
        description="视频片段质检",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="video_segment_cluster",
        icon="✅",
        color="#52c41a",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "片段元数据", required=True, semantic_name="textIn"),
            PortDefinition("videoIn", PortType.VIDEO, "视频片段", required=True),
        ],
        output_ports=[],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_voiceover_gen_agent():
    register_agent(
        node_type_id="voiceover_gen_agent",
        name="配音生成",
        description="配音生成",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="voiceover_cluster",
        icon="🎙️",
        color="#9254de",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[],
        output_ports=[
            PortDefinition("audioOut", PortType.AUDIO, "配音", semantic_name="voiceoverOut"),
            PortDefinition("audioOut", PortType.AUDIO, "配乐", semantic_name="bgmOut"),
            PortDefinition("audioOut", PortType.AUDIO, "音效", semantic_name="sfxOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_voiceover_qc_agent():
    register_agent(
        node_type_id="voiceover_qc_agent",
        name="配音质检",
        description="配音质检",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="voiceover_cluster",
        icon="✅",
        color="#52c41a",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("audioIn", PortType.AUDIO, "配音", required=True, semantic_name="voiceoverIn"),
            PortDefinition("audioIn", PortType.AUDIO, "配乐", required=False, semantic_name="bgmIn"),
            PortDefinition("audioIn", PortType.AUDIO, "音效", required=False, semantic_name="sfxIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "质检结果", semantic_name="jsonOut"),
            PortDefinition("audioOut", PortType.AUDIO, "通过后的配音", semantic_name="voiceoverOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_bgm_gen_agent():
    register_agent(
        node_type_id="bgm_gen_agent",
        name="配乐生成",
        description="配乐生成",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="bgm_cluster",
        icon="🎵",
        color="#b37feb",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[],
        output_ports=[
            PortDefinition("audioOut", PortType.AUDIO, "配乐", semantic_name="bgmOut"),
            PortDefinition("audioOut", PortType.AUDIO, "配音", semantic_name="voiceoverOut"),
            PortDefinition("audioOut", PortType.AUDIO, "音效", semantic_name="sfxOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_bgm_qc_agent():
    register_agent(
        node_type_id="bgm_qc_agent",
        name="配乐质检",
        description="配乐质检",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="bgm_cluster",
        icon="✅",
        color="#52c41a",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("audioIn", PortType.AUDIO, "配乐", required=True, semantic_name="bgmIn"),
            PortDefinition("audioIn", PortType.AUDIO, "配音", required=False, semantic_name="voiceoverIn"),
            PortDefinition("audioIn", PortType.AUDIO, "音效", required=False, semantic_name="sfxIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "质检结果", semantic_name="jsonOut"),
            PortDefinition("audioOut", PortType.AUDIO, "通过后的配乐", semantic_name="bgmOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_sfx_gen_agent():
    register_agent(
        node_type_id="sfx_gen_agent",
        name="音效生成",
        description="音效生成",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="sfx_cluster",
        icon="🔊",
        color="#d3adf7",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[],
        output_ports=[
            PortDefinition("audioOut", PortType.AUDIO, "音效", semantic_name="sfxOut"),
            PortDefinition("audioOut", PortType.AUDIO, "配音", semantic_name="voiceoverOut"),
            PortDefinition("audioOut", PortType.AUDIO, "配乐", semantic_name="bgmOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_sfx_qc_agent():
    register_agent(
        node_type_id="sfx_qc_agent",
        name="音效质检",
        description="音效质检",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="sfx_cluster",
        icon="✅",
        color="#52c41a",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("audioIn", PortType.AUDIO, "音效", required=True, semantic_name="sfxIn"),
            PortDefinition("audioIn", PortType.AUDIO, "配音", required=False, semantic_name="voiceoverIn"),
            PortDefinition("audioIn", PortType.AUDIO, "配乐", required=False, semantic_name="bgmIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "质检结果", semantic_name="jsonOut"),
            PortDefinition("audioOut", PortType.AUDIO, "通过后的音效", semantic_name="sfxOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_compositing_agent():
    register_agent(
        node_type_id="compositing_agent",
        name="视频合成",
        description="视频合成",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="compositing_cluster",
        icon="🎞️",
        color="#fa8c16",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[],
        output_ports=[
            PortDefinition("videoOut", PortType.VIDEO, "成片视频"),
            PortDefinition("audioOut", PortType.AUDIO, "配音", semantic_name="voiceoverOut"),
            PortDefinition("audioOut", PortType.AUDIO, "配乐", semantic_name="bgmOut"),
            PortDefinition("audioOut", PortType.AUDIO, "音效", semantic_name="sfxOut"),
            PortDefinition("imageOut", PortType.IMAGE, "画面"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


def register_final_video_qc_agent():
    register_agent(
        node_type_id="final_video_qc_agent",
        name="最终视频质检",
        description="最终视频质检",
        category=AgentCategory.COMPOSITE_AGENT,
        cluster_id="compositing_cluster",
        icon="✅",
        color="#52c41a",
        node_type=NodeType.COMPOSITE_AGENT,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=True,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "质检说明", required=False, semantic_name="textIn"),
            PortDefinition("imageIn", PortType.IMAGE, "画面", required=False),
            PortDefinition("audioIn", PortType.AUDIO, "配音", required=False, semantic_name="voiceoverIn"),
            PortDefinition("audioIn", PortType.AUDIO, "配乐", required=False, semantic_name="bgmIn"),
            PortDefinition("audioIn", PortType.AUDIO, "音效", required=False, semantic_name="sfxIn"),
            PortDefinition("videoIn", PortType.VIDEO, "成片视频", required=True),
        ],
        output_ports=[],
        config_schema=[],
        design_doc="docs/workflow_studio/DOMAIN_AGENT_NODES_DESIGN.md",
    )


# ============================================================
# 主入口
# ============================================================

def register_all_domain_nodes():
    """注册所有领域节点（13 集群 + 14 智能体）"""
    # 13 集群
    register_storyboard_cluster()
    register_character_cluster()
    register_scene_image_cluster()
    register_video_segment_cluster()
    register_voiceover_cluster()
    register_bgm_cluster()
    register_sfx_cluster()
    register_compositing_cluster()
    register_scene_planning_cluster()
    register_shot_generation_cluster()
    register_shot_postprocess_cluster()
    register_animation_cluster()
    register_audio_cluster()
    # 14 智能体
    register_character_design_agent()
    register_character_design_qc_agent()
    register_scene_image_gen_agent()
    register_scene_image_qc_agent()
    register_video_gen_agent()
    register_video_gen_qc_agent()
    register_voiceover_gen_agent()
    register_voiceover_qc_agent()
    register_bgm_gen_agent()
    register_bgm_qc_agent()
    register_sfx_gen_agent()
    register_sfx_qc_agent()
    register_compositing_agent()
    register_final_video_qc_agent()
