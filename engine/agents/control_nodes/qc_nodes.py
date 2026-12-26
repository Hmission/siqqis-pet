"""
<!-- D-FORMAT:v1 -->
质检与任务控制节点：loop_counter、qc_output_param、human_qc、task_monitor、qc_condition

修改前置条件:
- 读 docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md 了解QC节点设计
- 查 scripts/check_node_fullstack.py 确认前后端一致性检查逻辑

修改约束:
- TaskDispatchExecutor 定义于此，供 task_dispatch_node 注册使用
- v1.1: executor_class 参数保留用于自描述，运行时执行统一走 NODE_TYPE_HANDLERS
- qc_retry_in/qc_retry_out 等 QC 专用标记仅用于集群画布节点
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
    LoopCounterExecutor,
    QCOutputParamExecutor,
    HumanQCExecutor,
    QCConditionExecutor,
    SplitStructureQCExecutor,
    QCResultStructureQCExecutor,
)


class TaskDispatchExecutor:
    """
    任务可视化节点执行器

    双模运行：
    - debug 模式：独立运行，存调试快照，不注册调度台
    - pipeline 模式：注册到调度台，由调度台管理后续调度

    输入引脚：
    - jsonIn: 任务批次（来自 task_split_node 的 jsonOut）；缺省时由 `apply_task_dispatch_payload_bridge` 从 payloadIn 注入

    输出引脚：
    - jsonOut / payloadOut: 同构批次（含 tasks、source_payload、子任务 task_preview/task_modality）

    DO-7：透传 source_payload；保留子任务 item_payload；从 item_payload 抽 task_preview / task_modality 供可视化。
    """

    async def execute(self, input_data: dict) -> dict:
        import logging
        logger = logging.getLogger(__name__)

        config = input_data.get('config', {})
        run_mode = input_data.get('run_mode', 'debug')
        dispatch_mode = config.get('dispatch_mode', 'debug')

        logger.warning(f"[TaskDispatchExecutor] 收到输入 keys: {list(input_data.keys())}, run_mode={run_mode}, dispatch_mode={dispatch_mode}")

        # ============================================================
        # 1. 读取任务列表（语义名 jsonIn；引擎可从 payloadIn 桥接）
        # ============================================================
        raw_tasks = input_data.get("jsonIn")
        if raw_tasks is None:
            logger.error(
                f"[TaskDispatchExecutor] ⛔ jsonIn 未收到数据（上游数据流断裂）, inputs keys: {list(input_data.keys())}"
            )
            return {
                'status': 'error',
                'message': f'jsonIn 未收到数据，上游数据流断裂。inputs keys: {list(input_data.keys())}',
                'tasks': [],
                'stats': {'total': 0, 'completed': 0, 'running': 0, 'failed': 0, 'pending': 0},
            }

        # 若上游 task_split 返回了 error，直接向上返回
        if isinstance(raw_tasks, dict) and raw_tasks.get('error'):
            hint = raw_tasks.get('hint') or raw_tasks.get('error')
            logger.warning(f"[TaskDispatchExecutor] 上游 task_split 报错: {hint}")
            return {
                'status': 'error',
                'message': hint,
                'tasks': raw_tasks.get('tasks', []),
                'stats': {'total': 0, 'completed': 0, 'running': 0, 'failed': 0, 'pending': 0},
            }

        # 提取任务列表
        tasks = None
        task_meta = {}  # 拆分元信息
        if raw_tasks:
            if isinstance(raw_tasks, dict):
                tasks = raw_tasks.get('tasks') or raw_tasks.get('jsonOut')
                task_meta = {
                    'project_id': raw_tasks.get('project_id', raw_tasks.get('root_task_id', '')),
                    'project_name': raw_tasks.get('project_name', ''),
                    'parent_task_id': raw_tasks.get('parent_task_id', ''),
                    'root_task_id': raw_tasks.get('root_task_id', ''),
                    'split_by': raw_tasks.get('split_by', ''),
                    'child_level': raw_tasks.get('child_level', ''),
                    'children_ids': raw_tasks.get('children_ids', []),
                    'split_display_name': raw_tasks.get('split_display_name', ''),
                    'display_columns': raw_tasks.get('display_columns', {}),
                    'source_payload': raw_tasks.get('source_payload') or {},
                }
            elif isinstance(raw_tasks, list):
                tasks = raw_tasks

        # ============================================================
        # 2. 父任务上下文（已从 jsonIn 内嵌数据获取，无独立 parentTaskIn 引脚）
        # ============================================================

        # 从 __context_* 补充
        if not task_meta.get('project_name'):
            task_meta['project_name'] = input_data.get('__context_project_name__', '')
        if not task_meta.get('project_id'):
            task_meta['project_id'] = input_data.get('__context_project_id__', '')

        project_name = task_meta.get('project_name', '(未命名)')
        project_id = task_meta.get('project_id', '')
        root_task_id = task_meta.get('root_task_id', project_id)

        # ============================================================
        # 3. 处理任务列表格式（透传+标准化策略）
        # ============================================================
        processed_tasks = []
        if isinstance(tasks, list):
            for i, task in enumerate(tasks):
                if isinstance(task, dict):
                    pt = dict(task)
                    pt['id'] = task.get('sub_task_id', task.get('id', f'task_{i+1}'))
                    pt['parent_task_id'] = task.get('parent_task_id', '')
                    pt['root_task_id'] = task.get('root_task_id', root_task_id)
                    pt['level'] = task.get('level', task_meta.get('child_level', ''))
                    pt['level_index'] = task.get('level_index', i + 1)
                    pt['scene'] = str(task.get('scene', task.get('scene_num', '')))
                    pt['shot'] = str(task.get('shot', task.get('shot_num', '')))
                    pt['task_type'] = task.get('task_type', '')
                    pt['status'] = task.get('status', 'pending')
                    pt['progress'] = task.get('progress', 0)
                    pt['checked'] = task.get('checked', False)
                    pt['note'] = task.get('note', '')
                    pt['display_label'] = task.get('display_label', pt['id'])
                    pt['group_key'] = task.get('group_key', pt['scene'] or f'任务组 {i+1}')
                    pt['display_id'] = task.get('display_id', f'T{i+1:03d}')
                    if task.get("item_payload") is not None:
                        pt["item_payload"] = task["item_payload"]
                    _ip = task.get("item_payload")
                    if isinstance(_ip, dict):
                        if _ip.get("preview") is not None:
                            pt["task_preview"] = _ip["preview"]
                        if _ip.get("modality") is not None:
                            pt["task_modality"] = _ip["modality"]
                    processed_tasks.append(pt)
                else:
                    processed_tasks.append({
                        'id': f'task_{i+1}',
                        'scene': str(task),
                        'shot': '',
                        'level': '',
                        'status': 'pending',
                        'progress': 0,
                        'checked': False,
                        'display_label': str(task),
                        'group_key': str(task),
                        'display_id': f'T{i+1:03d}',
                    })

        # ============================================================
        # 4. 双模派发逻辑
        # ============================================================
        if dispatch_mode == 'auto' and run_mode in ('pipeline', 'production'):
            try:
                from services.dispatch_client import DispatchClient
                client = DispatchClient()
                await client.register_with_mode(
                    tasks=processed_tasks,
                    run_mode=run_mode,
                    project_id=project_id,
                    root_task_id=root_task_id,
                )
                logger.info(f"[TaskDispatchExecutor] 已注册到调度台: {len(processed_tasks)} 个任务")
            except ImportError:
                logger.warning("[TaskDispatchExecutor] dispatch_client 未安装，跳过调度台注册")
            except Exception as e:
                logger.error(f"[TaskDispatchExecutor] 调度台注册失败: {e}")
        else:
            try:
                from services.debug_snapshot_manager import DebugSnapshotManager
                session_id = input_data.get('__debug_session_id__', 'default')
                cluster_id = input_data.get('__context_cluster_type__', 'unknown')
                snapshot_mgr = DebugSnapshotManager()
                await snapshot_mgr.save_snapshot(
                    session_id=session_id,
                    cluster_id=cluster_id,
                    node_id=input_data.get('_node_id', 'task_dispatch'),
                    data={
                        'tasks': processed_tasks,
                        'meta': task_meta,
                    }
                )
                logger.info(f"[TaskDispatchExecutor] 调试快照已保存: session={session_id}, cluster={cluster_id}")
            except ImportError:
                logger.info("[TaskDispatchExecutor] debug_snapshot_manager 未创建，跳过快照保存")
            except Exception as e:
                logger.warning(f"[TaskDispatchExecutor] 快照保存失败（不影响执行）: {e}")

        logger.info(f"[TaskDispatchExecutor] 处理完成: {len(processed_tasks)} 个任务, mode={dispatch_mode}")

        # ============================================================
        # 5. 构建输出
        # ============================================================
        stats = {
            'total': len(processed_tasks),
            'completed': sum(1 for t in processed_tasks if t.get('status') == 'completed'),
            'running': sum(1 for t in processed_tasks if t.get('status') == 'running'),
            'failed': sum(1 for t in processed_tasks if t.get('status') == 'failed'),
            'pending': sum(1 for t in processed_tasks if t.get('status') == 'pending'),
        }

        output_data = {
            'tasks': processed_tasks,
            'project_name': project_name,
            'project_id': project_id,
            'root_task_id': root_task_id,
            'parent_task_id': task_meta.get('parent_task_id', ''),
            'split_by': task_meta.get('split_by', ''),
            'child_level': task_meta.get('child_level', ''),
            'split_display_name': task_meta.get('split_display_name', ''),
            'display_columns': task_meta.get('display_columns', {}),
            'dispatch_mode': dispatch_mode,
            'run_mode': run_mode,
        }
        _sp = task_meta.get("source_payload")
        if isinstance(_sp, dict) and _sp:
            output_data["source_payload"] = _sp

        return {
            'status': 'success',
            'project_name': project_name,
            'project_id': project_id,
            'root_task_id': root_task_id,
            'tasks': processed_tasks,
            'stats': stats,
            'dispatch_mode': dispatch_mode,
            'json': output_data,
            'jsonOut': output_data,
            'payloadOut': output_data,
            'data-out-jsonOut': output_data,
            'data-out-0': output_data,
            '__is_task_batch__': True,
        }


def register_loop_counter_node():
    """
    注册循环控制节点（Loop Counter Node）

    用于QC打回重试计数：
    - 接收 qc-retry 执行流时计数+1
    - 超过最大循环次数时触发超限执行分支（转人工质检或强制通过）
    - 正常数据流直接透传
    """
    register_agent(
        node_type_id="loop_counter_node",
        name="循环控制",
        description="QC打回重试计数器，超限时转人工质检或强制通过",
        category=AgentCategory.LOGIC,
        icon="🔄",
        color="#fa541c",  # 橙红色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],  # 仅在集群内部画布可用
        supports_sub_workflow=False,
        executor_class=LoopCounterExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "数据输入", required=False),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "数据输出（透传）"),
        ],
        config_schema=[
            ConfigField(
                name="max_loops",
                field_type="number",
                label="最大循环次数",
                default=3,
                min_value=1,
                max_value=10,
                description="QC打回重试的最大次数"
            ),
            ConfigField(
                name="on_exceed_action",
                field_type="select",
                label="超限动作",
                default="to_human_qc",
                options=[
                    {"value": "to_human_qc", "label": "转人工质检"},
                    {"value": "force_pass", "label": "强制通过"},
                ],
                description="超过最大循环次数后的处理方式"
            ),
            ConfigField(
                name="retry_target_node_id",
                field_type="string",
                label="重试目标节点ID",
                default="",
                description="建议与 retry_node 配套：指定重跑目标节点（如 C1 提取节点）"
            ),
        ],
        qc_retry_in=True,
        qc_retry_out=True,
        execution_out_labels=["顺序", "超限处理"],
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )


def register_qc_output_param_node():
    """
    注册QC出参节点（QC Output Param Node）

    用于质检数据输出埋点：
    - 组装项目信息、质检结果、原始数据
    - 输出结构化JSON供人工质检使用
    - 存储到 data/review/qc_outputs/
    """
    register_agent(
        node_type_id="qc_output_param_node",
        name="质检出参节点",
        description="质检数据输出埋点，供人工质检使用（与通用出参节点 data_output_node 不同）",
        category=AgentCategory.IO,
        icon="📤",
        color="#13c2c2",  # 青色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],  # 仅在集群内部画布可用
        supports_sub_workflow=False,
        executor_class=QCOutputParamExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "结构化输入", required=True, semantic_name="structuredIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "结构化输出", semantic_name="structuredOut"),
        ],
        config_schema=[
            ConfigField(
                name="cluster_type",
                field_type="string",
                label="集群类型",
                default="",
                description="集群类型标识（如storyboard、character等）"
            ),
            ConfigField(
                name="project_id",
                field_type="string",
                label="项目ID",
                default="",
                description="项目ID（从上下文自动获取）"
            ),
            ConfigField(
                name="project_name",
                field_type="string",
                label="项目名称",
                default="",
                description="项目名称（从上下文自动获取）"
            ),
        ],
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )


def register_human_qc_node():
    """
    注册人工质检节点（Human QC Node）

    功能：
    - 接收结构化数据，发送到人工质检系统
    - 阻塞等待审核结果（WebSocket订阅）
    - 审核通过触发"通过"输出，打回触发"打回"输出

    人工质检开关（集群级）：
    - human_qc_enabled=true (默认): 正常走人工质检流程
    - human_qc_enabled=false: 跳过人工质检，数据直接通过
    """
    register_agent(
        node_type_id="human_qc_node",
        name="人工质检",
        description="发送数据到人工质检系统，阻塞等待审核结果。可通过「启用人工质检」开关控制是否真正走人工审核。",
        category=AgentCategory.LOGIC,
        icon="🧑‍⚖️",
        color="#eb2f96",  # 品红色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=HumanQCExecutor,
        input_ports=[
            PortDefinition(
                "qcResultIn",
                PortType.DATA,
                "AI质检结果",
                required=False,
                tooltip="供人工参考",
                semantic_name="qcResultIn",
            ),
            PortDefinition(
                "reviewBasisIn",
                PortType.TEXT,
                "审核依据文本",
                required=False,
                tooltip="建议接入本轮实际生成依据，如完整提示词、导演要求、脚本摘要",
                semantic_name="reviewBasisIn",
            ),
            PortDefinition(
                "dataIn",
                PortType.DATA,
                "业务待审数据",
                required=True,
                semantic_name="dataIn",
            ),
        ],
        output_ports=[
            PortDefinition(
                "resultOut",
                PortType.DATA,
                "审核结果",
                tooltip="passed/reason/review_type 等",
                semantic_name="resultOut",
            ),
            PortDefinition(
                "revisionOut",
                PortType.TEXT,
                "修改意见",
                tooltip="打回时的文字说明，可直连模板提示词节点",
                semantic_name="revisionOut",
            ),
            PortDefinition("dataOut", PortType.DATA, "审核通过数据透传", semantic_name="dataOut"),
        ],
        config_schema=[
            ConfigField(
                name="human_qc_enabled",
                field_type="boolean",
                label="启用人工质检（已锁定）",
                default=True,
                description="⚠️ 已锁定为 True。人审守门节点必须经过人审，不可通过配置绕过。此字段保留仅为兼容旧画布，刷新节点定义后可移除。"
            ),
            ConfigField(
                name="auto_pass",
                field_type="boolean",
                label="调试自动通过",
                default=False,
                description="调试模式：跳过人工审核直接通过（与上面的开关效果相同，保留兼容）"
            ),
            ConfigField(
                name="timeout_minutes",
                field_type="number",
                label="超时时间(分钟)",
                default=0,
                description="超时时间（0=无限等待）"
            ),
            ConfigField(
                name="qc_type",
                field_type="select",
                label="质检类型",
                default="content",
                options=[
                    {"value": "content", "label": "内容质检"},
                    {"value": "format", "label": "格式质检"},
                    {"value": "final", "label": "终审"},
                ],
                description="人工质检的类型"
            ),
        ],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )


def register_task_monitor_node():
    """
    注册任务可视化节点（task_dispatch_node）

    功能：
    - 接收 JSON 数据（来自 task_split 等上游节点）
    - 可视化展示任务列表（带层级面包屑和继承 ID）
    - 双模派发：debug 存快照 / pipeline 注册调度台
    - 通过 JSON 通道输出数据，供下游节点消费

    DO-7：透传 source_payload / item_payload；jsonOut 与 payloadOut 同引用；仅 jsonIn 缺省时由引擎从 payloadIn 桥接。
    """
    register_agent(
        node_type_id="task_dispatch_node",
        name="任务可视化",
        description="接收任务批次 JSON、可视化；透传 item_payload 与 source_payload（DO-7）",
        category=AgentCategory.DATA,
        icon="📊",
        color="#1890ff",  # 蓝色
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.MAIN_CANVAS, NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=TaskDispatchExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "数据", required=True, semantic_name="jsonIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "数据", required=False, semantic_name="jsonOut"),
            PortDefinition(
                "payloadOut",
                PortType.DATA,
                "统一批次输出（与 jsonOut 同值，DO-7）",
            ),
        ],
        config_schema=[
            ConfigField(
                name="dispatch_mode",
                field_type="select",
                label="派发模式",
                default="debug",
                options=[
                    {"value": "debug", "label": "调试模式（不派发）"},
                    {"value": "auto", "label": "自动派发（注册调度台）"},
                ],
                description="调试模式存快照不派发；自动模式注册到调度台"
            ),
            ConfigField(
                name="wait_mode",
                field_type="select",
                label="等待模式",
                default="all",
                options=[
                    {"value": "all", "label": "全部完成后继续"},
                    {"value": "each", "label": "逐个完成触发"},
                ],
                description="子任务完成后的处理方式"
            ),
            ConfigField(
                name="auto_retry",
                field_type="boolean",
                label="自动重试",
                default=True,
                description="失败的子任务是否自动重试"
            ),
            ConfigField(
                name="max_retry",
                field_type="number",
                label="最大重试次数",
                default=3,
                description="单个子任务的最大重试次数"
            ),
        ],
        design_doc="docs/lab/AGENT_DEBUG_CONSOLE_STORYBOARD_DOUBAO_UPGRADE_PLANNING.md",
    )


def register_qc_condition_node():
    """
    注册 QC 条件判断节点（QC Condition Node）

    功能：
    - 解析 AI 质检智能体的 LLM 输出
    - 判断 passed/failed（支持 JSON、嵌入 JSON、文本关键词）
    - 根据结果激活不同的执行输出分支
    """
    register_agent(
        node_type_id="qc_condition_node",
        name="质检条件判断",
        description="解析AI质检结果，判断通过/不通过并分流",
        category=AgentCategory.LOGIC,
        icon="⚖️",
        color="#faad14",  # 金色 — 判断/决策
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=QCConditionExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "质检数据", required=True, semantic_name="qcDataIn"),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "通过数据", semantic_name="passedOut"),
            PortDefinition("dataOut", PortType.DATA, "不通过数据", semantic_name="failedOut"),
            PortDefinition("dataOut", PortType.DATA, "修改意见", tooltip="不通过时的纯文本摘要，可直连模板提示词", semantic_name="revisionOut"),
        ],
        config_schema=[
            ConfigField(
                name="threshold",
                field_type="number",
                label="质检阈值",
                default=70,
                description="质检分数阈值（0-100），低于此分数视为不通过"
            ),
            ConfigField(
                name="parse_mode",
                field_type="select",
                label="解析模式",
                default="auto",
                options=[
                    {"value": "auto", "label": "自动检测"},
                    {"value": "json_field", "label": "JSON passed字段"},
                    {"value": "score_only", "label": "仅看分数"},
                ],
                description="如何解析质检智能体的输出"
            ),
        ],
        design_doc="docs/workflow_studio/IO_AND_UTILITY_NODES_DESIGN.md",
    )


def register_split_structure_qc_node():
    """注册分拆质检节点（task_split 孪生的结构校验节点）"""
    register_agent(
        node_type_id="split_structure_qc_node",
        name="分拆质检",
        description="程序化校验任务分拆输入结构，失败强阻断并打回重试",
        category=AgentCategory.LOGIC,
        icon="🧪",
        color="#cf1322",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=SplitStructureQCExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "待校验分拆输入", required=True),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "结构通过数据", semantic_name="passedOut"),
        ],
        config_schema=[
            ConfigField(
                name="validation_mode",
                field_type="select",
                label="结构校验模式",
                default="chapters",
                options=[
                    {"value": "chapters", "label": "章节"},
                    {"value": "scenes", "label": "场次"},
                    {"value": "shotList", "label": "镜头组"},
                    {"value": "shotNineGrid", "label": "单镜头"},
                    {"value": "characterList", "label": "角色"},
                    {"value": "sceneList", "label": "场景"},
                    {"value": "imagesOut", "label": "图片"},
                    {"value": "task_results", "label": "任务结果"},
                    {"value": "array_field", "label": "自定义数组字段"},
                ],
                description="新合同字段：结构族校验模式（优先于 split_by）"
            ),
            ConfigField(
                name="split_by",
                field_type="select",
                label="目标分拆类型",
                default="chapters",
                options=[
                    {"value": "chapters", "label": "章节"},
                    {"value": "scenes", "label": "场次"},
                    {"value": "shotList", "label": "镜头组"},
                    {"value": "shotNineGrid", "label": "单镜头"},
                    {"value": "characterList", "label": "角色"},
                    {"value": "sceneList", "label": "场景"},
                    {"value": "imagesOut", "label": "图片"},
                    {"value": "task_results", "label": "任务结果"},
                    {"value": "array_field", "label": "自定义数组字段"},
                ],
                description="先支持核心类型，后续按白名单扩展"
            ),
            ConfigField(
                name="array_field_name",
                field_type="string",
                label="自定义数组字段名",
                default="",
                description="当 split_by=array_field 时生效"
            ),
            ConfigField(
                name="item_required_fields",
                field_type="string",
                label="元素必需字段",
                default="",
                description="逗号分隔字段名，校验数组元素最小字段存在性（可选）"
            ),
            ConfigField(
                name="strict_non_empty",
                field_type="boolean",
                label="数组必须非空",
                default=True,
                description="开启后空数组视为结构不合规"
            ),
            ConfigField(
                name="schema_version",
                field_type="string",
                label="结构版本",
                default="1.0",
                description="用于结构契约演进追踪"
            ),
        ],
        qc_retry_in=True,
        qc_retry_out=True,
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )


def register_qc_result_structure_qc_node():
    """注册 C1 质检结果结构审计节点"""
    register_agent(
        node_type_id="qc_result_structure_qc_node",
        name="质检结果结构审计",
        description="程序化校验 AI 质检评分/评价结构，确保人工质检可消费",
        category=AgentCategory.LOGIC,
        icon="🧬",
        color="#722ed1",
        node_type=NodeType.ATOMIC,
        allowed_levels=[NodeLevel.CLUSTER_CANVAS],
        supports_sub_workflow=False,
        executor_class=QCResultStructureQCExecutor,
        input_ports=[
            PortDefinition("dataIn", PortType.DATA, "AI质检结果", required=True, semantic_name="qcResultIn"),
            PortDefinition("dataIn", PortType.DATA, "业务数据透传", required=False),
        ],
        output_ports=[
            PortDefinition("dataOut", PortType.DATA, "结构化质检结果", semantic_name="qcResultOut"),
            PortDefinition("dataOut", PortType.DATA, "业务数据透传"),
        ],
        config_schema=[
            ConfigField(
                name="audit_mode",
                field_type="select",
                label="审计模式",
                default="score_card",
                options=[
                    {"value": "score_card", "label": "评分卡结构"},
                    {"value": "legacy_valid_issues", "label": "旧版 is_valid/issues"},
                    {"value": "split_qc_result", "label": "分拆质检结果结构"},
                    {"value": "custom_fields", "label": "自定义字段"},
                ],
                description="新合同字段：QC结果结构模式"
            ),
            ConfigField(
                name="required_fields",
                field_type="string",
                label="必需字段",
                default="passed,score,message",
                description="逗号分隔字段列表，先支持核心字段后续扩展"
            ),
            ConfigField(
                name="normalize_legacy",
                field_type="boolean",
                label="兼容旧版结构",
                default=True,
                description="开启后将 is_valid/issues 归一化为 passed/score/message"
            ),
            ConfigField(
                name="enforce_rules",
                field_type="boolean",
                label="严格执行 passed 规则（已锁定）",
                default=True,
                description="⚠️ 已锁定为 True。QC 门禁节点必须执行规则，不可配置关闭。此字段保留仅为兼容旧画布，刷新节点定义后可移除。"
            ),
            ConfigField(
                name="schema_version",
                field_type="string",
                label="结构版本",
                default="1.0",
                description="用于结构契约演进追踪"
            ),
        ],
        qc_retry_out=True,
        design_doc="docs/workflow_studio/CONTROL_FLOW_NODES_DESIGN.md",
    )
