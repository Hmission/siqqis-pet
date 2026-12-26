"""
工具/选择节点注册

注册视频时长、宽高比、分辨率等选择节点到 AgentRegistry。
这些节点作为参数选择器，输出值连接到 API 节点的对应引脚。
"""

from agents.agent_registry import (
    get_registry,
    AgentNodeDefinition,
    AgentCategory,
    PortType,
    PortDefinition,
    ConfigField,
    NodeType,
    NodeLevel,
)
from agents.image_size_options import IMAGE_SIZE_OPTIONS, IMAGE_RESOLUTION_OPTIONS
import json
from pathlib import Path

import logging
logger = logging.getLogger(__name__)


def _load_volc_tts_voice_options():
    """与 data/workflow_studio/volcengine_tts_voice_presets.json 同源。"""
    path = Path(__file__).resolve().parents[1] / "data" / "workflow_studio" / "volcengine_tts_voice_presets.json"
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        voices = data.get("voices") or []
        options = []
        for voice in voices:
            voice_id = str(voice.get("id") or "").strip()
            if not voice_id:
                continue
            label = str(voice.get("label") or voice_id).strip()
            options.append({"value": voice_id, "label": label})
        return options or [{"value": "zh_female_cancan_mars_bigtts", "label": "灿灿 · 女声（通用）"}]
    except Exception:
        return [{"value": "zh_female_cancan_mars_bigtts", "label": "灿灿 · 女声（通用）"}]


VOLC_TTS_VOICE_OPTIONS = _load_volc_tts_voice_options()


def register_utility_nodes():
    """注册所有工具/选择节点"""
    registry = get_registry()
    
    # ============================================================
    # 文本输入节点（基础输入节点 - Phase 1）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="basic_text_input_node",
        name="文本输入",
        description="输入文本内容，可用于提示词、标签、参数等",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📝",
        color="#1890ff",  # 蓝色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],  # 无输入，纯输入节点
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "文本", semantic_name="text_value"),
        ],
        config_schema=[
            ConfigField(
                "text_value", 
                "textarea",  # 多行文本框
                "文本内容", 
                required=True,
                default="",
                description="输入文本内容（支持多行）"
            ),
            ConfigField(
                "placeholder", 
                "string", 
                "占位提示", 
                required=False,
                default="请输入文本...",
                description="输入框占位提示文字"
            ),
        ],
        design_doc="docs/workflow_studio/TEXT_INPUT_AND_SCRIPT_INPUT_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 数字输入节点（基础输入节点 - Phase 1）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="number_input_node",
        name="数字输入",
        description="输入数字值，可用于轮询间隔、超时时间、循环次数等配置",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🔢",
        color="#13c2c2",  # 青色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],  # 无输入，纯输入节点
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "数值", semantic_name="number_value"),  # 输出为文本类型（数值转字符串）
        ],
        config_schema=[
            ConfigField(
                "number_value", 
                "number", 
                "数值", 
                required=True,
                default=0,
                description="输入数值"
            ),
            ConfigField(
                "min_value", 
                "number", 
                "最小值", 
                required=False,
                default=None,
                description="最小允许值（留空不限制）"
            ),
            ConfigField(
                "max_value", 
                "number", 
                "最大值", 
                required=False,
                default=None,
                description="最大允许值（留空不限制）"
            ),
            ConfigField(
                "unit", 
                "string", 
                "单位", 
                required=False,
                default="",
                description="数值单位（如：秒、分钟、次等）"
            ),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    ))

    # ============================================================
    # TTS 文本输入节点
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="tts_text_input_node",
        name="TTS 文本内容",
        description="输入需要朗读的文本内容",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📝",
        color="#1890ff",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "文本内容", semantic_name="text"),
        ],
        config_schema=[
            ConfigField(
                "text",
                "textarea",
                "文本内容",
                required=True,
                default="",
                description="输入需要 TTS 朗读的文本内容"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    # ============================================================
    # TTS 音色选择节点
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="tts_voice_select_node",
        name="TTS 音色选择",
        description="选择 TTS 合成使用的音色",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎤",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "音色", semantic_name="voice"),
        ],
        config_schema=[
            ConfigField(
                "voice",
                "select",
                "音色",
                required=True,
                default=(VOLC_TTS_VOICE_OPTIONS[0]["value"] if VOLC_TTS_VOICE_OPTIONS else "zh_female_cancan_mars_bigtts"),
                options=VOLC_TTS_VOICE_OPTIONS,
                description="选择朗读音色（与 volcengine_tts_voice_presets.json 同源）"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    # ============================================================
    # TTS 语速节点
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="tts_speed_select_node",
        name="TTS 语速",
        description="设置 TTS 合成语速",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="⏩",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "语速", semantic_name="speed"),
        ],
        config_schema=[
            ConfigField(
                "speed",
                "number",
                "语速",
                required=True,
                default=1.0,
                description="设置朗读语速，1.0 为默认速度",
                min_value=0.2,
                max_value=3.0,
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    # ============================================================
    # TTS 音调节点
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="tts_pitch_select_node",
        name="TTS 音调",
        description="设置 TTS 合成音调",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎵",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "音调", semantic_name="pitch"),
        ],
        config_schema=[
            ConfigField(
                "pitch",
                "number",
                "音调",
                required=True,
                default=0.0,
                description="设置朗读音调，0 为默认音调",
                min_value=-12.0,
                max_value=12.0,
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    # ============================================================
    # TTS 音量节点
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="tts_volume_select_node",
        name="TTS 音量",
        description="设置 TTS 合成音量（volume_ratio）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🔊",
        color="#9254de",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "音量", semantic_name="volume"),
        ],
        config_schema=[
            ConfigField(
                "volume",
                "number",
                "音量",
                required=True,
                default=1.0,
                description="设置朗读音量，1.0 为默认；对应模板 {{volume}}",
                min_value=0.5,
                max_value=2.0,
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    # ============================================================
    # 音视频字幕生成（subtitle / 火山 VC）参数节点 — 与 SUBTITLE_TEMPLATE param_key 对齐
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="subtitle_language_select_node",
        name="字幕语言",
        description="音视频字幕生成：字幕语言（与网关模板 {{language}} 对齐）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🌐",
        color="#2f54eb",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "语言", semantic_name="language"),
        ],
        config_schema=[
            ConfigField(
                "language",
                "select",
                "语言",
                required=True,
                default="zh-CN",
                options=[
                    {"value": "zh-CN", "label": "中文普通话"},
                    {"value": "en-US", "label": "英语"},
                    {"value": "ja-JP", "label": "日语"},
                    {"value": "ko-KR", "label": "韩语"},
                    {"value": "fr-FR", "label": "法语"},
                    {"value": "ru-RU", "label": "俄语"},
                    {"value": "es-MX", "label": "西班牙语"},
                ],
                description="与 service_type_templates.SUBTITLE_TEMPLATE 一致",
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    registry.register(AgentNodeDefinition(
        node_type_id="subtitle_words_per_line_select_node",
        name="字幕每行字数",
        description="音视频字幕生成：每行最多展示字数（与 {{words_per_line}} 对齐）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📏",
        color="#597ef7",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "每行字数", semantic_name="words_per_line"),
        ],
        config_schema=[
            ConfigField(
                "words_per_line",
                "select",
                "每行字数",
                required=True,
                default="15",
                options=[
                    {"value": "10", "label": "10 字"},
                    {"value": "12", "label": "12 字"},
                    {"value": "15", "label": "15 字（默认）"},
                    {"value": "18", "label": "18 字"},
                    {"value": "20", "label": "20 字"},
                    {"value": "24", "label": "24 字"},
                ],
                description="对应模板 param_key words_per_line",
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    registry.register(AgentNodeDefinition(
        node_type_id="subtitle_caption_type_select_node",
        name="字幕识别类型",
        description="音视频字幕生成：语音/歌词/自动（与 {{caption_type}} 对齐）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎙️",
        color="#9254de",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "识别类型", semantic_name="caption_type"),
        ],
        config_schema=[
            ConfigField(
                "caption_type",
                "select",
                "识别类型",
                required=True,
                default="auto",
                options=[
                    {"value": "auto", "label": "自动（说话+唱歌）"},
                    {"value": "speech", "label": "仅语音"},
                    {"value": "singing", "label": "仅歌词"},
                ],
                description="对应模板 param_key caption_type",
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 视频时长选择节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_duration_select_node",
        name="视频时长选择",
        description="选择生成视频的时长（Seedance 2.0: 4-15秒 或 -1智能；Seedance 1.5 Pro: 4-12秒）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="⏱️",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],  # 无输入，纯选择器
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "时长（秒）", semantic_name="duration"),
        ],
        config_schema=[
            ConfigField(
                "duration", 
                "text", 
                "视频时长", 
                required=True,
                description="不再维护独立枚举；请填写并以下游 API 配置合同校验为准。"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 视频宽高比选择节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_aspect_ratio_select_node",
        name="视频宽高比选择",
        description="选择生成视频的宽高比（可选 16:9/9:16/1:1/4:3/3:4/21:9/adaptive）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📐",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "宽高比", semantic_name="aspect_ratio"),
        ],
        config_schema=[
            ConfigField(
                "aspect_ratio", 
                "text", 
                "宽高比", 
                required=True,
                description="不再维护独立枚举；请填写并以下游 API 配置合同校验为准。"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 视频分辨率选择节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_resolution_select_node",
        name="视频分辨率选择",
        description="选择生成视频的分辨率（Seedance 2.0: 480p/720p/1080p/4k；Seedance 1.5: 480p/720p）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎞️",
        color="#eb2f96",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "分辨率", semantic_name="resolution"),
        ],
        config_schema=[
            ConfigField(
                "resolution", 
                "text", 
                "分辨率", 
                required=True,
                description="不再维护独立枚举；请填写并以下游 API 配置合同校验为准。"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    # ============================================================
    # 视频帧率选择节点
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="video_fps_select_node",
        name="视频帧率选择",
        description="选择 Seedance 2.x 视频生成的帧率",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎚️",
        color="#2f54eb",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "帧率", semantic_name="fps"),
        ],
        config_schema=[
            ConfigField(
                "fps",
                "text",
                "帧率",
                required=True,
                description="不再维护独立枚举；请填写并以下游 API 配置合同校验为准。"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))

    # ============================================================
    # 视频水印开关节点
    # ============================================================

    registry.register(AgentNodeDefinition(
        node_type_id="video_watermark_toggle_node",
        name="视频水印开关",
        description="选择是否在生成视频上保留平台水印",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="💧",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "是否保留水印", semantic_name="watermark"),
        ],
        config_schema=[
            ConfigField(
                "watermark",
                "select",
                "保留水印",
                required=True,
                default="false",
                options=[
                    {"value": "false", "label": "否（默认，无水印）"},
                    {"value": "true", "label": "是（保留平台水印）"},
                ],
                description="当前新视频 API 的水印开关"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 视频随机种子选择节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_seed_select_node",
        name="视频随机种子",
        description="选择视频生成的随机种子，相同种子可复现相似结果",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎲",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "随机种子", semantic_name="seed"),
        ],
        config_schema=[
            ConfigField(
                "seed_mode",
                "select",
                "种子模式",
                required=True,
                default="random",
                options=[
                    {"value": "random", "label": "随机（每次生成不同）"},
                    {"value": "fixed", "label": "固定种子（可复现结果）"},
                ],
                description="选择是否使用固定种子"
            ),
            ConfigField(
                "seed_value",
                "number",
                "种子值",
                required=False,
                default=42,
                description="固定种子的值（仅在固定种子模式下生效）"
            ),
        ],
        design_doc="docs/workflow_studio/IMAGE_SEED_SELECT_NODE_DESIGN.md",
    ))

    # ============================================================
    # 视频音频开关节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_audio_toggle_node",
        name="视频音频开关",
        description="选择是否为视频生成配套音频（Seedance 1.5 Pro 独有）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🔊",
        color="#faad14",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "是否生成音频", semantic_name="audio"),
        ],
        config_schema=[
            ConfigField(
                "audio", 
                "select", 
                "生成音频", 
                required=True,
                default="false",
                options=[
                    {"value": "false", "label": "否（默认）"},
                    {"value": "true", "label": "是（生成配套音频）"},
                ],
                description="是否为视频生成 AI 配套音频（1.5 Pro 独有功能）"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 固定摄像头开关节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_camerafixed_toggle_node",
        name="固定摄像头开关",
        description="选择是否固定摄像头位置（Seedance 1.5 Pro）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📷",
        color="#1890ff",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "是否固定摄像头", semantic_name="camerafixed"),
        ],
        config_schema=[
            ConfigField(
                "camerafixed", 
                "select", 
                "固定摄像头", 
                required=True,
                default="false",
                options=[
                    {"value": "false", "label": "否（默认，允许镜头移动）"},
                    {"value": "true", "label": "是（固定镜头位置）"},
                ],
                description="是否固定摄像头位置，适用于需要稳定画面的场景"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 图像宽高比选择节点（Gemini 3 Pro Image 官方支持）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="image_size_select_node",
        name="图像宽高比选择",
        description="选择生成图像的宽高比（Gemini 3 Pro Image 官方支持）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📐",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "图像宽高比", semantic_name="size"),
        ],
        config_schema=[
            ConfigField(
                "size",
                "select",
                "图像宽高比",
                required=True,
                default="1:1",
                options=IMAGE_SIZE_OPTIONS,
                description="Gemini 3 Pro Image 官方支持: 1:1, 16:9, 9:16, 3:2, 2:3, 4:3, 3:4, 4:5, 5:4, 21:9"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 图像分辨率选择节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="image_resolution_select_node",
        name="图像分辨率选择",
        description="选择生成图像的分辨率（1k 标清 / 2k 高清 / 4k 超清），对齐 API 配置中心",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🖼️",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "分辨率", semantic_name="resolution"),
        ],
        config_schema=[
            ConfigField(
                "resolution", 
                "select", 
                "分辨率", 
                required=True,
                default="2k",
                options=IMAGE_RESOLUTION_OPTIONS,
                description="图像输出分辨率，对齐 API 配置中心 Seedream 模型 pin_config.size.options (1k/2k/4k)。Gemini 模型仅用宽高比，不连此节点"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 图像水印开关节点（通用）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="image_watermark_toggle_node",
        name="图像水印开关",
        description="选择是否在生成图像上保留水印",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="💧",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "是否保留水印", semantic_name="watermark"),
        ],
        config_schema=[
            ConfigField(
                "watermark", 
                "select", 
                "保留水印", 
                required=True,
                default="true",
                options=[
                    {"value": "true", "label": "是（保留水印，默认）"},
                    {"value": "false", "label": "否（移除水印）"},
                ],
                description="是否在生成图像上保留 AI 生成水印"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 随机种子选择节点（通用）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="image_seed_select_node",
        name="随机种子选择",
        description="选择图像生成的随机种子，相同种子可复现相似结果",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎲",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "随机种子", semantic_name="seed"),
        ],
        config_schema=[
            ConfigField(
                "seed_mode", 
                "select", 
                "种子模式", 
                required=True,
                default="random",
                options=[
                    {"value": "random", "label": "随机（每次生成不同）"},
                    {"value": "fixed", "label": "固定种子（可复现结果）"},
                ],
                description="选择是否使用固定种子"
            ),
            ConfigField(
                "seed_value", 
                "number", 
                "种子值", 
                required=False,
                default=42,
                description="固定种子的值（仅在「固定种子」模式下生效）"
            ),
        ],
        design_doc="docs/workflow_studio/IMAGE_SEED_SELECT_NODE_DESIGN.md",
    ))
    
    # ============================================================
    # 图像数量选择节点（通用）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="image_count_select_node",
        name="图像数量选择",
        description="选择一次生成的图像数量",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🔢",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "生成数量", semantic_name="count"),
        ],
        config_schema=[
            ConfigField(
                "count", 
                "select", 
                "生成数量", 
                required=True,
                default="1",
                options=[
                    {"value": "1", "label": "1 张（默认）"},
                    {"value": "2", "label": "2 张"},
                    {"value": "3", "label": "3 张"},
                    {"value": "4", "label": "4 张（最多）"},
                ],
                description="单次生成 1-4 张图像"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 图像请求次数选择节点（批量生成）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="image_request_count_node",
        name="图像请求次数",
        description="设置发送多少次图像生成请求（每次请求生成1张图，总共生成N张）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🔄",
        color="#eb2f96",  # 粉红色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "请求次数", semantic_name="request_count"),
        ],
        config_schema=[
            ConfigField(
                "request_count", 
                "select", 
                "请求次数", 
                required=True,
                default="1",
                options=[
                    {"value": "1", "label": "1 次（默认）"},
                    {"value": "2", "label": "2 次"},
                    {"value": "3", "label": "3 次"},
                    {"value": "4", "label": "4 次"},
                    {"value": "5", "label": "5 次"},
                    {"value": "6", "label": "6 次"},
                    {"value": "7", "label": "7 次"},
                    {"value": "8", "label": "8 次（最多）"},
                ],
                description="发送多次独立请求，每次生成1张图像，适用于需要多张不同风格的场景"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 视频请求次数选择节点（批量生成）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_request_count_node",
        name="视频请求次数",
        description="设置发送多少次视频生成请求（每次请求生成1个视频，总共生成N个）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🔄",
        color="#13c2c2",  # 青色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "请求次数", semantic_name="request_count"),
        ],
        config_schema=[
            ConfigField(
                "request_count", 
                "select", 
                "请求次数", 
                required=True,
                default="1",
                options=[
                    {"value": "1", "label": "1 次（默认）"},
                    {"value": "2", "label": "2 次"},
                    {"value": "3", "label": "3 次"},
                    {"value": "4", "label": "4 次（最多）"},
                ],
                description="发送多次独立请求，每次生成1个视频，适用于需要多个不同版本的场景"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # LLM 深度思考开关节点（通用）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="llm_reasoning_select_node",
        name="深度思考模式",
        description="选择 LLM 深度思考强度",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🧠",
        color="#722ed1",  # 紫色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "深度思考配置", semantic_name="reasoning_effort"),
        ],
        config_schema=[
            ConfigField(
                "reasoning_effort", 
                "select", 
                "思考强度", 
                required=True,
                default="off",
                options=[
                    {"value": "off", "label": "关闭（默认，快速响应）"},
                    {"value": "low", "label": "低（轻度思考）"},
                    {"value": "medium", "label": "中（平衡模式）"},
                    {"value": "high", "label": "高（深度思考，推荐脚本生成）"},
                ],
                description="深度思考强度：高强度适合复杂创作任务"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # LLM 最大输出长度节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="llm_max_tokens_select_node",
        name="最大输出长度",
        description="选择 LLM 最大输出 token 数",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📏",
        color="#1890ff",  # 蓝色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "最大输出长度", semantic_name="max_tokens"),
        ],
        config_schema=[
            ConfigField(
                "max_tokens_mode", 
                "select", 
                "长度模式", 
                required=True,
                default="unlimited",
                options=[
                    {"value": "unlimited", "label": "不限制（推荐脚本生成）"},
                    {"value": "1024", "label": "1024 tokens（短回复）"},
                    {"value": "2048", "label": "2048 tokens"},
                    {"value": "4096", "label": "4096 tokens"},
                    {"value": "8192", "label": "8192 tokens"},
                    {"value": "16384", "label": "16384 tokens"},
                    {"value": "32768", "label": "32768 tokens（最大）"},
                    {"value": "custom", "label": "自定义"},
                ],
                description="限制输出长度，不限制时使用模型默认最大值"
            ),
            ConfigField(
                "custom_max_tokens", 
                "number", 
                "自定义长度", 
                required=False,
                default=4096,
                description="自定义 max_output_tokens 值（仅「自定义」模式生效）"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # LLM 温度参数节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="llm_temperature_select_node",
        name="温度参数",
        description="控制 LLM 输出的随机性（0=确定性，2=高创意）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎲",
        color="#fa8c16",  # 橙色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "温度值", semantic_name="temperature"),
        ],
        config_schema=[
            ConfigField(
                "temperature", 
                "select", 
                "温度", 
                required=True,
                default="0.7",
                options=[
                    {"value": "0.0", "label": "0.0（确定性，适合分析）"},
                    {"value": "0.3", "label": "0.3（低随机）"},
                    {"value": "0.5", "label": "0.5（稍低）"},
                    {"value": "0.7", "label": "0.7（推荐，平衡创意与稳定）"},
                    {"value": "1.0", "label": "1.0（默认）"},
                    {"value": "1.3", "label": "1.3（高创意）"},
                    {"value": "1.5", "label": "1.5（很高创意）"},
                    {"value": "2.0", "label": "2.0（最大随机）"},
                ],
                description="温度越高，输出越随机多样；越低越确定一致"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # LLM Top-P 参数节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="llm_top_p_select_node",
        name="Top-P 采样",
        description="控制 LLM 核采样（保留累积概率 P 的词汇）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🎯",
        color="#13c2c2",  # 青色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "Top-P 值", semantic_name="top_p"),
        ],
        config_schema=[
            ConfigField(
                "top_p", 
                "select", 
                "Top-P", 
                required=True,
                default="0.9",
                options=[
                    {"value": "0.5", "label": "0.5（保守，确定性高）"},
                    {"value": "0.7", "label": "0.7（较保守）"},
                    {"value": "0.8", "label": "0.8（稍保守）"},
                    {"value": "0.9", "label": "0.9（推荐，保持多样性）"},
                    {"value": "0.95", "label": "0.95（高多样性）"},
                    {"value": "1.0", "label": "1.0（不过滤）"},
                ],
                description="Top-P 越小，输出越保守；越大越多样"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # LLM 对话模式节点（单轮/多轮）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="llm_conversation_mode_node",
        name="对话模式",
        description="选择单轮或多轮对话模式（Responses API）",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="🔄",
        color="#52c41a",  # 绿色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "对话模式配置", semantic_name="conversation_mode"),
        ],
        config_schema=[
            ConfigField(
                "conversation_mode", 
                "select", 
                "对话模式", 
                required=True,
                default="single",
                options=[
                    {"value": "single", "label": "单轮对话（默认，每次独立）"},
                    {"value": "multi", "label": "多轮对话（保持上下文）"},
                ],
                description="多轮对话会自动传递 previous_response_id"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # LLM 流式输出开关节点
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="llm_stream_toggle_node",
        name="流式输出开关",
        description="选择是否启用流式输出",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📡",
        color="#eb2f96",  # 粉色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "是否流式输出", semantic_name="stream"),
        ],
        config_schema=[
            ConfigField(
                "stream", 
                "select", 
                "流式输出", 
                required=True,
                default="false",
                options=[
                    {"value": "false", "label": "关闭（默认，等待完整响应）"},
                    {"value": "true", "label": "开启（逐字流式返回）"},
                ],
                description="流式输出可提升用户体验，但需要前端支持"
            ),
        ],
        design_doc="docs/workflow_studio/PARAMETER_SELECTOR_NODES_DESIGN.md",
    ))
    
    # ============================================================
    # 轮询列表节点（Phase 6）
    # ============================================================
    
    registry.register(AgentNodeDefinition(
        node_type_id="video_polling_list_node",
        name="轮询列表",
        description="展示多个异步视频任务的轮询状态列表，支持批量任务监控",
        category=AgentCategory.UTILITY,
        cluster_id=None,
        icon="📋",
        color="#722ed1",  # 紫色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        pin_version=2,
        has_execution_in=True,
        has_execution_out=True,
        execution_out_labels=["执行输出", "超时打回输出"],
        input_ports=[
            # 任务ID输入（支持多个连接）
            PortDefinition("dataIn", PortType.DATA, "任务ID", semantic_name="task_id"),
            PortDefinition("dataIn", PortType.DATA, "轮询间隔（秒）", semantic_name="poll_interval"),
            PortDefinition("dataIn", PortType.DATA, "超时时间（秒）", semantic_name="timeout"),
        ],
        output_ports=[
            # 数据输出
            PortDefinition("videoOut", PortType.VIDEO, "选中的视频", semantic_name="selected_video"),  # 用户在列表中选择的任务的视频URL
            PortDefinition("dataOut", PortType.DATA, "完成的视频URL列表", semantic_name="completed_videos"),
            PortDefinition("dataOut", PortType.DATA, "任务状态", semantic_name="task_status"),
            PortDefinition("dataOut", PortType.DATA, "完成数量", semantic_name="completed_count"),
            PortDefinition("dataOut", PortType.DATA, "执行结果", semantic_name="execution_result"),
            PortDefinition("dataOut", PortType.DATA, "失败任务详情", semantic_name="failed_task_detail"),
        ],
        config_schema=[
            ConfigField(
                "poll_interval", 
                "number", 
                "轮询间隔（秒）", 
                required=False,
                default=10,
                description="检查任务状态的间隔，默认 10 秒"
            ),
            ConfigField(
                "timeout", 
                "number", 
                "最大等待时间（秒）", 
                required=False,
                default=1800,
                description="等待所有视频任务完成的最大时间，默认 1800 秒（30分钟）"
            ),
            ConfigField(
                "max_display", 
                "number", 
                "最大显示数量", 
                required=False,
                default=10,
                description="列表最多显示的任务数量"
            ),
        ],
        design_doc="docs/workflow_studio/VIDEO_POLLING_LIST_NODE_DESIGN.md",
    ))
    
    logger.debug("Registered utility/selector nodes (video: duration/aspect_ratio/resolution/audio/camerafixed, image: size/watermark/seed/count, llm: reasoning/max_tokens/temperature/top_p/conversation/stream, polling list)")


# 自动注册
register_utility_nodes()
