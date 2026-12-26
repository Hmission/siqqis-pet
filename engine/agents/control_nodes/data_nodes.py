"""
<!-- D-FORMAT:v1 -->
数据与IO节点：task_split、data_output、data_input、project_context、debug_snapshot_select、
multimodal_data_pack、image_grid_cut、editing_execution、video_compositing；
以及 text_input、script_input、text_param、image_param、video_param、audio_param、
system_prompt、template_prompt、text_merge、run_mode_switch、import_image、import_video、
import_audio、import_node

修改前置条件:
- 读 docs/workflow_studio/PIN_TYPE_SIMPLIFICATION_AND_CONTAINER_ARCHITECTURE_PLANNING.md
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
from services.node_executors import (
    TaskSplitExecutor,
    DataOutputExecutor,
    DataInputExecutor,
    DataSelectExecutor,
    ProjectContextExecutor,
    DebugSnapshotSelectExecutor,
    MultimodalDataPackExecutor,
    RoleBatchPrepareExecutor,
    BatchFanInGateExecutor,
    ShotAssetPrepareExecutor,
    ImageGridCutExecutor,
    EditingExecutionExecutor,
    VideoCompositingExecutor,
)


# ============================================================
# 数据节点
# ============================================================

def register_data_select_node():
    """
    注册数据选择节点（Data Select Node）

    轻量路由节点：
    - 主链 executionIn 进入时，透传 primaryIn
    - 质检打回 qcRetryIn 进入时，透传 revisionIn

    该节点不做任何业务加工，只负责根据执行路径选择一路数据输出。
    """
    register_agent(
        node_type_id="data_select_node",
        name="数据选择",
        description="按执行路径在主链输入与打回替代输入之间选择一路数据透传",
        category=AgentCategory.LOGIC,
        icon="🎚️",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=DataSelectExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "主链输入", required=False, semantic_name="primaryIn"),
            PortDefinition("dataIn", PortType.DATA, "打回替代输入", required=False, semantic_name="revisionIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "选择输出", required=False, semantic_name="dataOut"),
        ],
        config_schema=[
            ConfigField(
                name="on_retry_missing",
                field_type="select",
                label="打回输入缺失时",
                default="strict",
                options=[
                    {"value": "strict", "label": "直接报错"},
                    {"value": "fallback_primary", "label": "回退主链输入"},
                ],
                description="qcRetry 进入但 revisionIn 为空时的处理方式",
            ),
            ConfigField(
                name="prefer_revision_when_present",
                field_type="boolean",
                label="主链优先修订版",
                default=False,
                description="正常执行时若 revisionIn 有值，则优先透传 revisionIn；适合终审/人审后统一汇流"
            ),
        ],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/DATA_SELECT_NODE_DESIGN.md",
    )

def register_task_split_node():
    """
    注册任务分拆节点（Task Split Node）

    支持预设快捷模式（按实际提示词JSON结构）：
    - chapters:      按章节（C1 输出）
    - scenes:        按场次（C4 输出）
    - shotList:      按镜头组（C5 输出）
    - shotNineGrid:  按单镜头（单镜/镜头列表 → 结构化九宫格提示词）
    - characterList: 按角色（C2 输出）
    - sceneList:     按场景（C3 输出）
    - imagesOut:     按图片（九宫格切图输出）
    - task_results:  Gather结果展平（集群扇出→聚合→重新扇出）
    - array_field:   通用模式（手动指定字段名）

    纯规则实现，不调用LLM。

    DO-6：子任务 `tasks[].item_payload` 与批次可选 `source_payload`；仅 `jsonIn` 缺省时由引擎从 `payloadIn` 桥接。
    """
    register_agent(
        node_type_id="task_split_node",
        name="任务分拆",
        description="按预设维度或自定义数组字段拆分任务；子任务带 item_payload（统一载荷形状）",
        category=AgentCategory.DATA,
        icon="✂️",
        color="#722ed1",  # 紫色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=TaskSplitExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "数据", required=True, semantic_name="jsonIn"),
            PortDefinition("dataIn", PortType.DATA, "广播数据", required=False, tooltip="附加到每个子任务，如参考图/角色档案", semantic_name="broadcastIn"),
            PortDefinition("dataIn", PortType.DATA, "父任务上下文", required=False, tooltip="用于ID继承", semantic_name="parentTaskIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "数据", required=False, semantic_name="jsonOut"),
        ],
        config_schema=[
            ConfigField(
                name="split_by",
                field_type="select",
                label="分拆维度",
                default="chapters",
                options=[
                    {"value": "chapters", "label": "按章节 (chapters)"},
                    {"value": "scenes", "label": "按场次 (scenes)"},
                    {"value": "shotList", "label": "按镜头组 (shotList)"},
                    {"value": "shotNineGrid", "label": "按单镜头 (shotNineGrid)"},
                    {"value": "characterList", "label": "按角色 (characterList)"},
                    {"value": "sceneList", "label": "按场景 (sceneList)"},
                    {"value": "imagesOut", "label": "按图片（九宫格切图）"},
                    {"value": "task_results", "label": "Gather结果展平（集群聚合→重新扇出）"},
                    {"value": "array_field", "label": "自定义数组字段"},
                    {"value": "shot", "label": "按镜头（旧版scene_list）"},
                    {"value": "scene", "label": "按场次（旧版scene_list）"},
                    {"value": "character", "label": "按角色（旧版character_list）"},
                ],
                description="预设模式自动匹配提示词JSON结构；自定义模式需手动指定 array_field_name"
            ),
            ConfigField(
                name="array_field_name",
                field_type="text",
                label="数组字段名（仅自定义模式）",
                default="",
                description="split_by=自定义数组字段时必填，指定 JSON 中的数组字段名"
            ),
            ConfigField(
                name="execution_mode",
                field_type="select",
                label="执行模式",
                default="parallel",
                options=[
                    {"value": "parallel", "label": "并行执行"},
                    {"value": "sequential", "label": "顺序执行"},
                ],
                description="子任务的执行方式"
            ),
            ConfigField(
                name="include_fields",
                field_type="textarea",
                label="包含字段",
                default='[]',
                description="从顶层JSON提取额外字段附加到每个子任务（JSON数组）"
            ),
            ConfigField(
                name="item_prompt_template",
                field_type="textarea",
                label="Prompt 模板",
                default="",
                description="为每个子任务渲染 prompt 文本。占位符 {字段名} 引用 item_data 中的字段"
            ),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_data_output_node():
    """
    注册通用数据出参节点（Data Output Node）

    子工作流（智能体、集群）的显式输出声明节点：
    - 对外固定主链仅保留四模态：data/image/audio/video
    - 连入哪路数据就输出哪路（纯直通，不做转换）
    - 纯数据声明节点，无执行引脚（由拓扑排序中数据边决定执行顺序）
    - 引擎在子工作流退出时，优先读取此节点的输出（通过 _is_data_output 标记）

    与 qc_output_param_node 的区别：
    - qc_output_param_node：QC 专用，做质检结果解析、存储、项目信息组装
    - data_output_node：通用出参，纯直通，适用于所有子工作流
    """
    register_agent(
        node_type_id="data_output_node",
        name="数据出参",
        description="子工作流的通用输出声明节点：四模态主链直通",
        category=AgentCategory.IO,
        icon="📤",
        color="#722ed1",  # 紫色，与入参节点（蓝色系）区分
        node_type=NodeType.ATOMIC,
        allowed_levels=[
            NodeLevel.MAIN_CANVAS,     # 流水线画布（流水线总出参）
            NodeLevel.AGENT_CANVAS,    # 智能体内部画布
            NodeLevel.CLUSTER_CANVAS,  # 集群内部画布
        ],
        supports_sub_workflow=False,
        executor_class=DataOutputExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "数据（文本/结构化）", required=False),
            PortDefinition("imageIn", PortType.IMAGE, "图像数据", required=False),
            PortDefinition("audioIn", PortType.AUDIO, "音频数据", required=False),
            PortDefinition("videoIn", PortType.VIDEO, "视频数据", required=False),
        ],
        output_ports=[],
        design_doc="docs/workflow_studio/PIN_TYPE_SIMPLIFICATION_AND_CONTAINER_ARCHITECTURE_PLANNING.md",
    )


def register_data_input_node():
    """
    注册通用数据入参节点（Data Input Node）

    子工作流（智能体、集群）的显式输入声明节点：
    - 对外固定主链仅保留四模态：data/image/audio/video
    - 没有输入引脚 —— 入参节点是子工作流数据流的起点
    - 引擎在子工作流启动时，通过 _is_data_input 标记注入父层数据
    - 注入哪路数据，就从对应输出引脚输出（纯直通，不做转换）
    """
    register_agent(
        node_type_id="data_input_node",
        name="数据入参",
        description="子工作流的通用输入声明节点：四模态主链直通",
        category=AgentCategory.IO,
        icon="📥",
        color="#1890ff",  # 蓝色（入参色系），与出参节点（紫色）区分
        node_type=NodeType.ATOMIC,
        allowed_levels=[
            NodeLevel.AGENT_CANVAS,    # 智能体内部画布
            NodeLevel.CLUSTER_CANVAS,  # 集群内部画布
        ],
        supports_sub_workflow=False,
        executor_class=DataInputExecutor,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "数据（文本/结构化）", required=False),
            PortDefinition("imageOut", PortType.IMAGE, "图像数据", required=False),
            PortDefinition("audioOut", PortType.AUDIO, "音频数据", required=False),
            PortDefinition("videoOut", PortType.VIDEO, "视频数据", required=False),
        ],
        config_schema=[
            ConfigField(
                name="default_text",
                field_type="textarea",
                label="预填文本（已停用）",
                default="",
                description=(
                    "该字段不再参与任何入口的运行时补值；"
                    "需要测试输入时请改用显式 text_input/script_input 或真实上游连线。"
                ),
            ),
        ],
        design_doc="docs/workflow_studio/DATA_INPUT_NODE_RUNTIME_INPUT_POLICY_UPGRADE_PLAN.md",
    )


def register_project_context_node():
    """
    注册项目上下文入参节点（Project Context Node）

    流水线层节点，让用户设置可读的项目名称、ID、描述：
    - 画布/调试模式：用户手动填写，方便识别测试数据
    - 流水线/生产模式：由编创中心或调度台自动填入

    输出 projectOut 包含完整的项目上下文（名称、ID、描述、根任务ID），
    同时注入 __context_project_id__ 和 __context_project_name__，
    下游所有集群和智能体都可自动读取。
    """
    register_agent(
        node_type_id="project_context_node",
        name="项目上下文",
        description="设置项目名称、ID、描述，供下游节点继承",
        category=AgentCategory.IO,
        icon="📋",
        color="#13c2c2",  # 青色——上下文/元数据
        node_type=NodeType.ATOMIC,
        allowed_levels=[
            NodeLevel.MAIN_CANVAS,       # 流水线层（主要使用场景）
            NodeLevel.CLUSTER_CANVAS,    # 集群层也可用（跨集群级联时）
        ],
        supports_sub_workflow=False,
        executor_class=ProjectContextExecutor,
        input_ports=[],   # 无数据输入
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "项目上下文", required=False, semantic_name="projectOut"),
            PortDefinition("dataOut", PortType.DATA, "父任务上下文", required=False, semantic_name="parentTaskIn"),
        ],
        config_schema=[
            ConfigField(
                name="project_name",
                field_type="text",
                label="项目名称",
                default="",
                description="项目的可读名称，如「泰丰集团宣传片」"
            ),
            ConfigField(
                name="project_id",
                field_type="text",
                label="项目 ID",
                default="",
                description="留空则自动生成（格式: TASK-XXXXXXXX）"
            ),
            ConfigField(
                name="project_desc",
                field_type="textarea",
                label="项目描述",
                default="",
                description="可选，简单说明这个项目是什么"
            ),
        ],
        design_doc=".cursor/rules/workspace-anchor.mdc",
    )


def register_debug_snapshot_select_node():
    """
    注册调试快照选择节点（Debug Snapshot Select Node）

    集群层节点，让用户在调试时加载之前保存的快照数据：
    - 解决跨集群调试时"上一个集群的输出丢了"的问题
    - 在节点配置中选择要加载的集群和节点快照
    - 生产模式下此节点自动跳过（数据由调度台直接传递）
    """
    register_agent(
        node_type_id="debug_snapshot_select_node",
        name="调试快照",
        description="加载之前保存的调试快照数据，解决跨集群调试断头路",
        category=AgentCategory.IO,
        icon="📸",
        color="#eb2f96",  # 粉色——调试/开发工具
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=DebugSnapshotSelectExecutor,
        input_ports=[],  # 无数据输入——从快照存储加载
        output_ports=[
            PortDefinition("snapshotOut", PortType.DATA, "快照数据"),
        ],
        config_schema=[
            ConfigField(
                name="session_id",
                field_type="text",
                label="调试会话 ID",
                default="default",
                description="调试会话标识（同一次调试的多个集群共用）"
            ),
            ConfigField(
                name="cluster_id",
                field_type="text",
                label="源集群类型",
                default="",
                description="要加载哪个集群的快照，如 scene_planning_cluster"
            ),
            ConfigField(
                name="node_id",
                field_type="text",
                label="源节点 ID（可选）",
                default="",
                description="指定加载某个节点的快照，留空则取该集群最新的快照"
            ),
        ],
        design_doc="docs/platform/DEBUG_SNAPSHOT_IMPORT_PLANNING.md",
    )


def register_multimodal_data_pack_node():
    """
    注册多模数据封装节点（Multimodal Data Pack Node）— 通用扇入节点

    将多路异构输入按合并模式封装为单路输出，支持全部三层画布。
    合并模式：
      - text:  拼接多路文本为单一文本
      - image: 汇聚多路图像URL为结构化数据
      - video: 汇聚多路视频引用为结构化数据
      - json:  按模板封装为结构化 JSON（向后兼容 character_ref/scene_ref）
    """
    register_agent(
        node_type_id="multimodal_data_pack_node",
        name="多模数据封装",
        description="通用扇入节点：将多路输入合并为单路输出（支持文本/图像/视频/JSON模式）",
        category=AgentCategory.DATA,
        icon="📦",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[
            NodeLevel.MAIN_CANVAS,
            NodeLevel.CLUSTER_CANVAS,
            NodeLevel.AGENT_CANVAS,
        ],
        supports_sub_workflow=False,
        executor_class=MultimodalDataPackExecutor,
        input_ports=[
            PortDefinition("input_1", PortType.DATA, "数据源1", required=True),
            PortDefinition("input_2", PortType.DATA, "数据源2", required=False),
            PortDefinition("input_3", PortType.DATA, "数据源3", required=False),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "合并后的数据输出"),
        ],
        config_schema=[
            ConfigField(
                name="merge_mode",
                field_type="select",
                label="合并模式",
                default="json",
                options=[
                    {"value": "text", "label": "文本合并"},
                    {"value": "image", "label": "图像合并"},
                    {"value": "video", "label": "视频合并"},
                    {"value": "json", "label": "JSON结构化封装"},
                ],
                description="选择数据合并策略：文本拼接 / 图像汇聚 / 视频汇聚 / JSON模板封装"
            ),
            ConfigField(
                name="output_type",
                field_type="select",
                label="JSON封装类型",
                default="character_ref",
                options=[
                    {"value": "character_ref", "label": "角色参考数据"},
                    {"value": "scene_ref", "label": "场景参考数据"},
                    {"value": "custom", "label": "自定义模板"},
                ],
                description="合并模式为「JSON结构化封装」时的预设模板"
            ),
            ConfigField(
                name="text_separator",
                field_type="string",
                label="文本分隔符",
                default="\n\n",
                description="合并模式为「文本合并」时，多路文本之间的分隔符"
            ),
            ConfigField(
                name="label_field",
                field_type="string",
                label="简介字段名",
                default="brief",
                description="JSON模式：从数据源1中提取的简介字段名"
            ),
            ConfigField(
                name="name_field",
                field_type="string",
                label="名称字段名",
                default="name",
                description="JSON模式：从数据源1中提取的名称字段名"
            ),
            ConfigField(
                name="pack_template",
                field_type="textarea",
                label="自定义模板（JSON）",
                default='{"type": "custom", "name": "{name}", "brief": "{brief}", "image_url": "{image_url}"}',
                description="JSON封装类型为「自定义模板」时使用。支持占位符：{name} {brief} {image_url} {input_1} {input_2} {input_3}"
            ),
        ],
        design_doc="docs/workflow_studio/DATA_VARIABLE_NODES_DESIGN.md",
    )


def register_role_batch_prepare_node():
    """注册角色参考批次整备节点。"""
    register_agent(
        node_type_id="role_batch_prepare_node",
        name="角色批次整备",
        description="按角色标签整理角色元数据与参考图，产出可扇入的角色绑定批次",
        category=AgentCategory.DATA,
        icon="🧩",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        supports_sub_workflow=False,
        executor_class=RoleBatchPrepareExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "角色元数据", required=False, semantic_name="dataIn"),
            PortDefinition("imageIn", PortType.IMAGE, "角色参考图", required=False, semantic_name="imageIn"),
            PortDefinition("dataIn", PortType.DATA, "父任务上下文", required=False, semantic_name="parentTaskIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "角色批次", required=False, semantic_name="dataOut"),
            PortDefinition("imageOut", PortType.IMAGE, "主参考图", required=False, semantic_name="imageOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/PLANA_V2_C4_C9_TOPOLOGY_CONTRACT.md",
    )


def register_batch_fanin_gate_node():
    """注册批次扇入守门节点。"""
    register_agent(
        node_type_id="batch_fanin_gate_node",
        name="批次扇入守门",
        description="按当前分镜任务装配角色绑定批次，输出 Gemini 友好的扇入载荷",
        category=AgentCategory.DATA,
        icon="🚪",
        color="#08979c",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=True,
        executor_class=BatchFanInGateExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "当前任务数据", required=False, semantic_name="dataIn"),
            PortDefinition("dataIn", PortType.DATA, "角色批次", required=False, semantic_name="roleBatchIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "扇入后数据", required=False, semantic_name="dataOut"),
            PortDefinition("imageOut", PortType.IMAGE, "主参考图", required=False, semantic_name="imageOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/PLANA_V2_C4_C9_TOPOLOGY_CONTRACT.md",
    )


def register_shot_asset_prepare_node():
    """注册镜头资产整备节点。"""
    register_agent(
        node_type_id="shot_asset_prepare_node",
        name="镜头资产整备",
        description="按稳定子任务语义配对切图与镜头提示词，输出给下游视频生成",
        category=AgentCategory.DATA,
        icon="🪢",
        color="#531dab",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        supports_sub_workflow=False,
        executor_class=ShotAssetPrepareExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "图片批次", required=False, semantic_name="imageBatchIn"),
            PortDefinition("dataIn", PortType.DATA, "提示词批次", required=False, semantic_name="promptBatchIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "镜头数据批次", required=False, semantic_name="dataOut"),
            PortDefinition("imageOut", PortType.IMAGE, "镜头图片批次", required=False, semantic_name="imageOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/PLANA_V2_C4_C9_TOPOLOGY_CONTRACT.md",
    )


def register_image_grid_cut_node():
    """
    注册九宫格切图节点（Image Grid Cut Node）

    将九宫格大图切割为独立小图。纯工具节点，不调用LLM。
    """
    register_agent(
        node_type_id="image_grid_cut_node",
        name="九宫格切图",
        description="将九宫格大图切割为独立小图（默认3×3=9张），保存到资产目录并返回URL列表",
        category=AgentCategory.UTILITY,
        icon="🔲",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        supports_sub_workflow=False,
        executor_class=ImageGridCutExecutor,
        input_ports=[
            PortDefinition("imageIn", PortType.IMAGE, "九宫格图像", required=True),
            PortDefinition("dataIn", PortType.DATA, "切割配置（{rows, cols}，默认3×3）", required=False, semantic_name="configIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "切割图片列表（[{index, url, row, col}]）", semantic_name="imagesOut"),
        ],
        config_schema=[
            ConfigField(
                name="rows",
                field_type="number",
                label="行数",
                default=3,
                description="切割行数（默认3行）"
            ),
            ConfigField(
                name="cols",
                field_type="number",
                label="列数",
                default=3,
                description="切割列数（默认3列）"
            ),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_editing_execution_node():
    """
    注册剪辑执行节点（Editing Execution Node）

    将 OneTakeEditingInstruction 提交到剪辑台 API。
    支持双路径：auto（自动执行）/ editing_station（加载到剪辑台）。
    """
    register_agent(
        node_type_id="editing_execution_node",
        name="剪辑执行",
        description="将剪辑指令提交到审校中心剪辑台执行，支持自动合成和人工编辑双路径",
        category=AgentCategory.UTILITY,
        icon="🎬",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS, NodeLevel.AGENT_CANVAS],
        supports_sub_workflow=False,
        executor_class=EditingExecutionExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "剪辑指令（OneTakeEditingInstruction）", required=True, semantic_name="instructionIn"),
            PortDefinition("dataIn", PortType.DATA, "执行配置（{mode, resource_level}）", required=False, semantic_name="configIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "执行结果", semantic_name="resultOut"),
            PortDefinition("dataOut", PortType.DATA, "执行状态", semantic_name="statusOut"),
        ],
        config_schema=[
            ConfigField(
                name="mode",
                field_type="select",
                label="执行模式",
                default="auto",
                options=[
                    {"value": "auto", "label": "自动执行"},
                    {"value": "editing_station", "label": "剪辑台编辑"},
                ],
                description="自动执行直接合成视频；剪辑台编辑加载到剪辑台供人工微调"
            ),
            ConfigField(
                name="resource_level",
                field_type="select",
                label="资源等级",
                default="low",
                options=[
                    {"value": "low", "label": "低（基础合成）"},
                    {"value": "medium", "label": "中（标准后期）"},
                    {"value": "high", "label": "高（完整后期）"},
                ],
                description="资源等级影响可用的后期处理特效"
            ),
        ],
        design_doc="docs/workflow_studio/PREVIEW_AND_OUTPUT_NODES_DESIGN.md",
    )


def register_video_compositing_node():
    """
    注册视频剪辑合成节点（Video Compositing Node）

    纯功能原子节点：素材本地化 → 时间码组装 → 双路径分发。
    不含 LLM，放主画布和集群画布。
    """
    register_agent(
        node_type_id="video_compositing_node",
        name="视频剪辑合成",
        description="素材本地化 + 时间码组装 + 双路径分发（自动合成 / 推送剪辑台）",
        category=AgentCategory.UTILITY,
        icon="🎞️",
        color="#eb2f96",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=VideoCompositingExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "视频片段数组", required=True, semantic_name="jsonIn"),
            PortDefinition("audioIn", PortType.AUDIO, "配音音频", required=False, semantic_name="voiceoverIn"),
            PortDefinition("audioIn", PortType.AUDIO, "背景音乐", required=False, semantic_name="bgmIn"),
            PortDefinition("audioIn", PortType.AUDIO, "音效", required=False, semantic_name="sfxIn"),
            PortDefinition("dataIn", PortType.DATA, "字幕文本", required=False, semantic_name="textIn"),
            PortDefinition("dataIn", PortType.DATA, "任务批次", required=False, semantic_name="taskBatchIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "剪辑指令", semantic_name="instructionOut"),
            PortDefinition("videoOut", PortType.VIDEO, "成片视频"),
            PortDefinition("dataOut", PortType.DATA, "执行状态", semantic_name="statusOut"),
            PortDefinition("dataOut", PortType.DATA, "任务批次", semantic_name="taskBatchOut"),
        ],
        config_schema=[
            ConfigField(
                name="mode",
                field_type="select",
                label="执行模式",
                default="auto",
                options=[
                    {"value": "auto", "label": "自动合成（FFmpeg）"},
                    {"value": "editing_station", "label": "推送剪辑台"},
                ],
                description="自动合成使用 FFmpeg concat demuxer 直出；推送剪辑台供人工微调"
            ),
            ConfigField(
                name="bgm_volume",
                field_type="number",
                label="背景音乐音量",
                default="0.3",
                description="0-1 之间，0=静音 1=原始音量"
            ),
            ConfigField(
                name="output_resolution",
                field_type="select",
                label="输出分辨率",
                default="1080p",
                options=[
                    {"value": "720p", "label": "720p"},
                    {"value": "1080p", "label": "1080p"},
                    {"value": "4k", "label": "4K"},
                ],
            ),
            ConfigField(
                name="transition_type",
                field_type="select",
                label="转场效果",
                default="none",
                options=[
                    {"value": "none", "label": "无（直切）"},
                    {"value": "crossfade", "label": "交叉淡化"},
                    {"value": "fade_black", "label": "黑场过渡"},
                ],
                description="无转场时用 FFmpeg concat（秒级），有转场时降级到 MoviePy（分钟级）"
            ),
        ],
        design_doc="docs/workflow_studio/VIDEO_COMPOSITING_NODE_DESIGN.md",
    )


# ============================================================
# IO 节点（前端已有、后端补注册）
# ============================================================

def register_text_input_node():
    register_agent(
        node_type_id="text_input_node",
        name="文本输入",
        description="文本输入节点，提供系统提示词、提示词和文本三个输出",
        category=AgentCategory.IO,
        icon="📝",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "系统提示词", semantic_name="system_prompt"),
            PortDefinition("dataOut", PortType.DATA, "提示词", semantic_name="prompt"),
            PortDefinition("dataOut", PortType.DATA, "文本", semantic_name="text"),
        ],
        config_schema=[
            ConfigField(name="system_prompt", field_type="textarea", label="系统提示词", default=""),
            ConfigField(name="prompt", field_type="textarea", label="提示词", default=""),
            ConfigField(name="text", field_type="textarea", label="文本", default=""),
        ],
        design_doc="docs/workflow_studio/TEXT_INPUT_AND_SCRIPT_INPUT_NODES_DESIGN.md",
    )


def register_script_input_node():
    register_agent(
        node_type_id="script_input_node",
        name="脚本输入",
        description="脚本文本输入节点，支持多行文本编辑",
        category=AgentCategory.IO,
        icon="📜",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=True,
        has_execution_out=True,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "脚本文本", semantic_name="script_text"),
        ],
        config_schema=[
            ConfigField(name="script_text", field_type="textarea", label="脚本文本", default=""),
        ],
        design_doc="docs/workflow_studio/TEXT_INPUT_AND_SCRIPT_INPUT_NODES_DESIGN.md",
    )


def register_text_param_node():
    register_agent(
        node_type_id="text_param_node",
        name="文本入参",
        description="智能体画布内部文本参数节点",
        category=AgentCategory.IO,
        icon="📄",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "文本输入", required=False, semantic_name="textIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "文本输出", semantic_name="textOut"),
        ],
        config_schema=[
            ConfigField(name="text", field_type="textarea", label="文本", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_image_param_node():
    register_agent(
        node_type_id="image_param_node",
        name="图像入参",
        description="智能体画布内部图像参数节点",
        category=AgentCategory.IO,
        icon="🖼️",
        color="#1890ff",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("imageIn", PortType.IMAGE, "图像输入", required=False),
        ],
        output_ports=[
            PortDefinition("imageOut", PortType.IMAGE, "图像输出"),
        ],
        config_schema=[
            ConfigField(name="image_url", field_type="text", label="图像URL", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_video_param_node():
    register_agent(
        node_type_id="video_param_node",
        name="视频入参",
        description="智能体画布内部视频参数节点",
        category=AgentCategory.IO,
        icon="🎬",
        color="#eb2f96",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("videoIn", PortType.VIDEO, "视频输入", required=False),
        ],
        output_ports=[
            PortDefinition("videoOut", PortType.VIDEO, "视频输出"),
        ],
        config_schema=[
            ConfigField(name="video_url", field_type="text", label="视频URL", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_video_reference_images_param_node():
    register_agent(
        node_type_id="video_reference_images_param_node",
        name="视频参考图组",
        description="智能体画布内部更多参考图参数节点，输出 reference_images",
        category=AgentCategory.IO,
        icon="🖼️",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("imageIn", PortType.IMAGE, "参考图列表输入", required=False),
        ],
        output_ports=[
            PortDefinition("imageOut", PortType.IMAGE, "参考图列表输出", semantic_name="reference_images"),
        ],
        config_schema=[
            ConfigField(name="reference_images", field_type="textarea", label="参考图 URL 列表", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_audio_param_node():
    register_agent(
        node_type_id="audio_param_node",
        name="音频入参",
        description="智能体画布内部音频参数节点",
        category=AgentCategory.IO,
        icon="🎵",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("audioIn", PortType.AUDIO, "音频输入", required=False),
        ],
        output_ports=[
            PortDefinition("audioOut", PortType.AUDIO, "音频输出"),
        ],
        config_schema=[
            ConfigField(name="audio_url", field_type="text", label="音频URL", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_system_prompt_node():
    register_agent(
        node_type_id="system_prompt_node",
        name="系统提示词",
        description="系统提示词输入节点",
        category=AgentCategory.IO,
        icon="⚙️",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "系统提示词输入", required=False, semantic_name="textIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "系统提示词输出", semantic_name="textOut"),
        ],
        config_schema=[
            ConfigField(name="system_prompt", field_type="textarea", label="系统提示词", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_template_prompt_node():
    register_agent(
        node_type_id="template_prompt_node",
        name="模板提示词",
        description="模板提示词输入节点，支持变量模板",
        category=AgentCategory.IO,
        icon="📋",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "模板提示词输入", required=False, semantic_name="textIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "模板提示词输出", semantic_name="textOut"),
        ],
        config_schema=[
            ConfigField(name="template_prompt", field_type="textarea", label="模板提示词", default=""),
            ConfigField(name="prompt_template", field_type="textarea", label="提示词模板", default=""),
        ],
        design_doc="docs/dashboard/DAZHI_TEMPLATE_PROMPTS_BY_SKILL.md",
    )


def register_text_merge_node():
    register_agent(
        node_type_id="text_merge_node",
        name="文本合并",
        description="将全文与待检 JSON 合并为单路质检输入文本",
        category=AgentCategory.LOGIC,
        icon="🔗",
        color="#52c41a",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "全文", required=False, semantic_name="script_full"),
            PortDefinition("dataIn", PortType.DATA, "待检JSON", required=False, semantic_name="model_output"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "合并文本", semantic_name="textOut"),
        ],
        config_schema=[
            ConfigField(
                name="merge_mode",
                field_type="select",
                label="合并模式",
                default="template",
                options=[
                    {"value": "template", "label": "模板合并（推荐）"},
                    {"value": "simple", "label": "简单拼接"},
                    {"value": "concat", "label": "简单拼接（兼容）"},
                ],
            ),
            ConfigField(
                name="template",
                field_type="textarea",
                label="模板",
                default=(
                    "#TASK: 章节拆分_质检\n"
                    "#IN: 全文 {{script_full}}\n"
                    "#IN: 待检JSON {{model_output}}\n"
                    "#OUT: 仅输出一个合法 JSON 对象（UTF-8），禁止 markdown 围栏与任何前后缀说明。\n"
                    "#OUT_KEYS（键名与类型必须正确）:\n"
                    "#  is_valid, passed, qc_passed: 布尔，三者必须相同（与下述硬性 RULE 一致）\n"
                    "#  total_score, score: 0–100 整数，必须相等\n"
                    "#  scores: 对象，八个分项各为 0–100 整数：parse_structure, chapter_sequence, "
                    "boundary_numeric, cover_continuity, rawtext_fidelity, wordcount_policy, "
                    "meta_brevity, segmentation_rationale\n"
                    "#  summary: 2–4 句中文总评（结论、优劣、是否建议打回上游）\n"
                    "#  message: 与 summary 完全相同的字符串（供 QC 条件节点与人审摘要读取）\n"
                    "#  issues: 字符串数组，一条一事；无问题写 []\n"
                    "#SCORE（先评八个分项，再算总分）:\n"
                    "#  parse_structure: JSON 合法且含 scriptName、chapters 非空；否则 0\n"
                    "#  chapter_sequence: chapNum 自 1 起连续递增；否则 0\n"
                    "#  boundary_numeric: start/end 为整数且 0≤start<end≤len(全文)；否则 0\n"
                    "#  cover_continuity: 首章 start=0、末章 end=全文长、相邻章 end 与后章 start 相等；否则 0\n"
                    "#  rawtext_fidelity: 每章 rawText 与全文 [start,end) 截取逐字一致；否则 0\n"
                    "#  wordcount_policy: 每章 500–800 字；全文≤800 时须仅一章且 rawText=全文；严重违规 0，轻微越界可 60–80 并写入 issues\n"
                    "#  meta_brevity: 章内 title≤4 字；章内概要字段 summary≤20 字；章内 context≤10 字；明显超长 0–60\n"
                    "#  segmentation_rationale: 章界是否贴合起承转合/场景更替/时空与事件段落；明显不合理 0–40\n"
                    "#  total_score = round(八个分项算术平均值)；score = total_score\n"
                    "#  若无法解析 JSON（非法）→ 八项可全 0，issues 写明解析失败原因\n"
                    "#RULE（硬性校验，触发须 is_valid=false 且记入 issues）:\n"
                    "# 解析: JSON须合法，含scriptName及非空chapters\n"
                    "# 章节序: chapNum从1始连续递增\n"
                    "# 界标: startPos/endPos整数，0≤start<end≤全文长\n"
                    "# 首尾: 首章start=0，末章end=全文长\n"
                    "# 衔接: 前章end==后章start\n"
                    "# 原文: rawText与全文截取[start,end)逐字一致\n"
                    "# 字数: 500≤每章≤800。全文≤800则必须单章(严禁拆分)，rawText=全文，chapters长度=1\n"
                    "# 标题: 章内 title≤4 字；章内概要字段 summary≤20 字；章内 context≤10 字(承前/启后/转折/高潮等)\n"
                    "# 合理性: 章界应符起承转合/场景更替/时间跳跃/事件段落\n"
                    "# 以上任一硬性不符 → is_valid=passed=qc_passed=false，对应分项按 SCORE 记 0 或低分\n"
                    "# 禁止自相矛盾：若任一为 false，则 total_score 与 score 均不得≥60，且 issues 须非空；输出前自检，矛盾则重算八项与总分。\n"
                ),
            ),
            ConfigField(name="separator", field_type="text", label="分隔符", default="\n"),
            ConfigField(
                name="max_input_chars",
                field_type="number",
                label="单路最大输入字符数",
                default=12000,
                min_value=0,
                max_value=200000,
                description="0 表示不截断；超过阈值时自动截断并记录告警",
            ),
        ],
        design_doc="docs/workflow_studio/TEXT_MERGE_NODE_QC_DESIGN.md",
    )


def register_run_mode_switch_node():
    register_agent(
        node_type_id="run_mode_switch_node",
        name="运行模式切换",
        description="根据运行模式选择调试或运行输入",
        category=AgentCategory.LOGIC,
        icon="🔀",
        color="#fa8c16",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "调试文本", required=False, semantic_name="textIn_0"),
            PortDefinition("dataIn", PortType.DATA, "运行文本", required=False, semantic_name="textIn_1"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "输出文本", semantic_name="textOut"),
        ],
        config_schema=[],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_import_image_node():
    register_agent(
        node_type_id="import_image_node",
        name="导入图像",
        description="导入图像文件",
        category=AgentCategory.IO,
        icon="🖼️",
        color="#1890ff",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("imageOut", PortType.IMAGE, "图像"),
        ],
        config_schema=[
            ConfigField(name="file_url", field_type="text", label="文件URL", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_import_video_node():
    register_agent(
        node_type_id="import_video_node",
        name="导入视频",
        description="导入视频文件",
        category=AgentCategory.IO,
        icon="🎬",
        color="#eb2f96",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("videoOut", PortType.VIDEO, "视频"),
        ],
        config_schema=[
            ConfigField(name="file_url", field_type="text", label="文件URL", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_import_audio_node():
    register_agent(
        node_type_id="import_audio_node",
        name="导入音频",
        description="导入音频文件",
        category=AgentCategory.IO,
        icon="🎵",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("audioOut", PortType.AUDIO, "音频"),
        ],
        config_schema=[
            ConfigField(name="file_url", field_type="text", label="文件URL", default=""),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_import_node():
    """注册统一导入节点（Phase 4: 5→1 合并，config.media_type 区分类型）"""
    register_agent(
        node_type_id="import_node",
        name="导入",
        description="导入文件（文本/图像/视频/音频/JSON）",
        category=AgentCategory.IO,
        icon="📥",
        color="#13c2c2",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.AGENT_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        has_execution_in=False,
        has_execution_out=False,
        input_ports=[],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "导入数据"),
        ],
        config_schema=[
            ConfigField(name="media_type", field_type="select", label="媒体类型", default="text",
                       options=[
                           {"value": "text", "label": "文本"},
                           {"value": "image", "label": "图像"},
                           {"value": "video", "label": "视频"},
                           {"value": "audio", "label": "音频"},
                           {"value": "json", "label": "JSON"},
                       ]),
            ConfigField(name="file_url", field_type="text", label="文件URL", default=""),
        ],
        design_doc="docs/platform/DEBUG_SNAPSHOT_IMPORT_PLANNING.md",
    )
