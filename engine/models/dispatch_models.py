"""
调度中心数据模型
Dispatch Center Data Models
"""

from pydantic import BaseModel, Field, ConfigDict
from typing import Dict, List, Optional, Any, Literal
from datetime import datetime
from enum import Enum

from services.qc_business_thresholds import DEFAULT_AI_QC_RELEASE_RATIO


class TaskStatus(str, Enum):
    """任务状态"""
    PENDING = "pending"
    QUEUED = "queued"
    DISPATCHING = "dispatching"
    RUNNING = "running"
    PAUSED = "paused"
    RETRY = "retry"  # 画布/执行层在人工重试等场景会落盘，与 TERMINAL_STATUSES_CANVAS_STREAM 对齐
    COMPLETED = "completed"
    PARTIAL = "partial"  # fanout 部分完成（部分节点失败，部分成功）
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskPriority(int, Enum):
    """任务优先级"""
    URGENT = 0      # 紧急（人工干预后的重试）
    HIGH = 1        # 高优先级
    NORMAL = 2      # 正常
    LOW = 3         # 低优先级（批量任务）


class RecordStatus(str, Enum):
    """记录状态"""
    ACTIVE = "active"
    DELETED = "deleted"


class DispatchLane(str, Enum):
    """调度 lane"""
    STANDARD = "standard_lane"
    DIRECT_BACKGROUND = "direct_background_lane"
    EDITING_STATION = "editing_station_lane"


class SourceChannel(str, Enum):
    """任务来源通道"""
    EDITING_BOARD = "editing_board"
    REVIEW_CENTER = "review_center"
    AUTO_EXPORT = "auto_export"
    EXECUTE_INSTRUCTION = "execute_instruction"
    CREATIVE_CENTER = "creative_center"
    SYSTEM = "system"


class QCStatus(str, Enum):
    """质检状态"""
    PENDING_QC = "pending_qc"
    AI_PASSED = "ai_passed"
    AI_REJECTED = "ai_rejected"
    AWAITING_HUMAN_REVIEW = "awaiting_human_review"
    HUMAN_PASSED = "human_passed"
    HUMAN_REJECTED = "human_rejected"


class ClusterStatus(BaseModel):
    """集群状态"""
    total: int = 0
    completed: int = 0
    running: int = 0
    queued: int = 0
    failed: int = 0
    pending: int = 0


class QualityCheckStatus(BaseModel):
    """质检状态统计"""
    pending_qc: int = 0
    ai_passed: int = 0
    ai_rejected: int = 0
    awaiting_human_review: int = 0
    human_passed: int = 0
    human_rejected: int = 0


class QCResult(BaseModel):
    """质检结果"""
    ai_score: Optional[float] = None
    ai_passed: Optional[bool] = None
    human_reviewed: bool = False
    human_result: Optional[str] = None
    human_reviewer: Optional[str] = None
    human_reviewed_at: Optional[str] = None


class SubTask(BaseModel):
    """子任务模型"""
    sub_task_id: str
    parent_task_id: str
    project_name: Optional[str] = None
    cluster_type: str
    cluster_label: Optional[str] = None
    cluster_index: int = 0
    agent_preset_id: Optional[str] = None
    agent_preset_name: Optional[str] = None
    source_channel: Optional[SourceChannel] = None
    dispatch_lane: Optional[DispatchLane] = None
    lane_reason: Optional[str] = None
    linked_unified_task_id: Optional[str] = None
    linked_execution_id: Optional[str] = None
    resume_step_id: Optional[str] = None
    worker_id: Optional[str] = None
    
    # N 层继承字段（v2 新增，向后兼容）
    root_task_id: Optional[str] = None        # 根任务 ID（永远是 Level 0 的 TASK-XXXXXXXX）
    level: Optional[str] = None               # 当前层级（video/scene/shot/character）
    depth: int = 0                            # 深度（0=根, 1=第一层拆分...）
    children_ids: List[str] = Field(default_factory=list)   # 子任务 ID 列表
    children_count: int = 0                   # 子任务总数
    children_completed: int = 0               # 已完成子任务数
    
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.NORMAL
    retry_count: int = 0
    max_retries: int = 3
    
    created_at: Optional[str] = None
    queued_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    elapsed_seconds: float = 0
    
    input_snapshot: Optional[Dict[str, Any]] = None
    output_data: Optional[Dict[str, Any]] = None
    
    qc_status: Optional[QCStatus] = None
    qc_result: Optional[QCResult] = None
    
    error_message: Optional[str] = None
    error_stack: Optional[str] = None
    
    temporal_activity_id: Optional[str] = None
    
    model_config = ConfigDict(use_enum_values=True)


class Project(BaseModel):
    """项目任务模型"""
    task_id: str
    project_name: str
    workflow_id: str
    workflow_name: Optional[str] = None
    project_type: Optional[str] = None
    creative_mode: Optional[str] = None
    creative_task_type: Optional[str] = None
    creative_task_type_label: Optional[str] = None
    entry_mode: Optional[str] = None
    runtime_mapping_profile: Dict[str, Any] = Field(default_factory=dict)
    episode_count: int = 1
    intent_summary: Optional[str] = None
    source_channel: Optional[SourceChannel] = None
    dispatch_lane: Optional[DispatchLane] = None
    lane_reason: Optional[str] = None
    linked_unified_task_id: Optional[str] = None
    linked_execution_id: Optional[str] = None
    resume_step_id: Optional[str] = None
    origin_task_id: Optional[str] = None
    creative_parent_task_id: Optional[str] = None
    creative_episode_id: Optional[str] = None
    creative_episode_no: Optional[int] = None
    requested_by: Optional[str] = None
    owner_user_id: Optional[str] = None
    actor_user_id: Optional[str] = None
    session_id: Optional[str] = None
    requested_deadline: Optional[str] = None
    worker_id: Optional[str] = None
    heartbeat_at: Optional[str] = None
    lease_expires_at: Optional[str] = None
    queue_policy: Optional[str] = None
    queue_rank: Optional[int] = None
    active_attempt_id: Optional[str] = None
    last_attempt_id: Optional[str] = None
    control_plane: Dict[str, Any] = Field(default_factory=dict)
    attempt_history: List[Dict[str, Any]] = Field(default_factory=list)
    status_history: List[Dict[str, Any]] = Field(default_factory=list)
    lineage_root_task_id: Optional[str] = None
    lineage_path: List[str] = Field(default_factory=list)
    
    status: TaskStatus = TaskStatus.PENDING
    priority: TaskPriority = TaskPriority.NORMAL
    record_status: RecordStatus = RecordStatus.ACTIVE
    is_pinned: bool = False
    display_order: Optional[float] = None
    
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    updated_at: Optional[str] = None
    deleted_at: Optional[str] = None
    
    pipeline_chain: List[str] = Field(default_factory=list)
    sub_task_counts: Dict[str, int] = Field(default_factory=dict)
    cluster_status: Dict[str, ClusterStatus] = Field(default_factory=dict)
    
    overall_progress: float = 0.0
    estimated_remaining_seconds: int = 0
    
    quality_check_status: Optional[QualityCheckStatus] = None
    
    temporal_workflow_id: Optional[str] = None
    temporal_run_id: Optional[str] = None
    
    # 工作流健康状态（lazy computed by DispatchStateManager.list_projects）
    workflow_health: Dict[str, Any] = Field(default_factory=dict)
    needs_repair: bool = False
    
    model_config = ConfigDict(use_enum_values=True)


# ============================================================
# API 请求/响应模型
# ============================================================

class ProjectListResponse(BaseModel):
    """项目列表响应"""
    items: List[Project]
    total: int
    page: int = 1
    page_size: int = 50


class SubTaskListResponse(BaseModel):
    """子任务列表响应"""
    items: List[SubTask]
    total: int
    cluster_filter: Optional[str] = None
    status_filter: Optional[str] = None


class OverviewStats(BaseModel):
    """总览统计"""
    running: int = 0
    queued: int = 0
    completed_today: int = 0
    failed: int = 0


class QueueStatus(BaseModel):
    """队列状态"""
    cluster_queues: Dict[str, int] = Field(default_factory=dict)
    total_queued: int = 0
    total_running: int = 0


class ControlRequest(BaseModel):
    """控制请求"""
    action: str  # pause | resume | cancel | retry
    target: str  # project | sub_task
    id: str
    force: bool = False


class ControlResponse(BaseModel):
    """控制响应"""
    success: bool
    message: str
    task_id: Optional[str] = None
    new_status: Optional[str] = None


class BatchRetryRequest(BaseModel):
    """批量重试请求"""
    sub_task_ids: List[str]


class DispatchProjectQueryFilters(BaseModel):
    """调度项目列表/批量操作共享筛选契约（GET 查询与 POST batch 复用同一字段语义）。"""
    workflow_id: Optional[str] = None
    status: Optional[str] = None
    statuses: Optional[List[str]] = None
    search: Optional[str] = None
    project_type: Optional[str] = None
    dispatch_lane: Optional[str] = None
    source_channel: Optional[str] = None
    linked_execution_id: Optional[str] = None
    linked_unified_task_id: Optional[str] = None
    # 记录态：active=仅活动 | archived=仅历史 | both=两者；可与排除开关组合
    record_scope: Literal["active", "archived", "both"] = "active"
    exclude_archived: bool = False
    exclude_active: bool = False


class BatchProjectActionRequest(BaseModel):
    """批量项目操作请求"""
    selection_mode: Literal["ids", "filtered_query"] = "filtered_query"
    task_ids: List[str] = Field(default_factory=list)
    filters: Optional[DispatchProjectQueryFilters] = None
    # 兼容旧前端：未传 filters 时由服务端从下列字段推导
    record_filter: Literal["all", "active", "deleted"] = "all"
    status: Optional[str] = None
    search: Optional[str] = None


class BatchProjectActionResponse(BaseModel):
    """批量项目操作响应"""
    success: bool
    total: int
    processed: int
    failed: int
    errors: List[str] = Field(default_factory=list)
    matched_total: Optional[int] = None


class BatchRetryResponse(BaseModel):
    """批量重试响应"""
    success: bool
    total: int
    retried: int
    failed: int
    errors: List[str] = Field(default_factory=list)


# ============================================================
# WebSocket 消息模型
# ============================================================

class WSSubscribeMessage(BaseModel):
    """WebSocket 订阅消息"""
    type: str = "subscribe"
    project_id: Optional[str] = None
    pipeline_id: Optional[str] = None


class WSControlMessage(BaseModel):
    """WebSocket 控制消息"""
    type: str = "control"
    action: str
    target: str
    id: str


class WSProjectStatusMessage(BaseModel):
    """WebSocket 项目状态消息"""
    type: str = "project_status"
    data: Project


class WSSubTaskStatusMessage(BaseModel):
    """WebSocket 子任务状态消息"""
    type: str = "sub_task_status"
    data: SubTask


class WSQueueStatusMessage(BaseModel):
    """WebSocket 队列状态消息"""
    type: str = "queue_status"
    data: QueueStatus


class WSHeartbeatMessage(BaseModel):
    """WebSocket 心跳消息"""
    type: str = "heartbeat"
    timestamp: str


# ============================================================
# 集群配置与预设模型
# ============================================================

class ClusterQCConfig(BaseModel):
    """集群QC配置"""
    human_qc_enabled: bool = True  # 人工QC开关
    max_retry_loops: int = 3  # 最大循环次数
    ai_qc_threshold: float = DEFAULT_AI_QC_RELEASE_RATIO  # AI质检放行线（0-1），SSOT


class ClusterConfig(BaseModel):
    """集群配置模型"""
    cluster_id: str
    cluster_type: str
    cluster_name: str
    
    # QC配置
    qc_config: ClusterQCConfig = Field(default_factory=ClusterQCConfig)
    
    # 预设ID（如果使用预设）
    preset_id: Optional[str] = None
    preset_name: Optional[str] = None
    
    # 其他配置
    timeout_seconds: int = 300
    max_concurrent: int = 10
    priority_boost: int = 0


class ClusterPreset(BaseModel):
    """集群预设模型"""
    preset_id: str
    preset_name: str
    cluster_type: str
    description: str = ""
    
    # QC配置
    qc_config: ClusterQCConfig = Field(default_factory=ClusterQCConfig)
    
    # 超时配置
    timeout_seconds: int = 300
    max_concurrent: int = 10
    
    # 元数据
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    created_by: Optional[str] = None
    
    # 是否为默认预设
    is_default: bool = False


class ClusterPresetListResponse(BaseModel):
    """预设列表响应"""
    items: List[ClusterPreset]
    total: int


class CreateClusterPresetRequest(BaseModel):
    """创建预设请求"""
    preset_name: str
    cluster_type: str
    description: str = ""
    qc_config: ClusterQCConfig = Field(default_factory=ClusterQCConfig)
    timeout_seconds: int = 300
    max_concurrent: int = 10
    is_default: bool = False


class UpdateClusterPresetRequest(BaseModel):
    """更新预设请求"""
    preset_name: Optional[str] = None
    description: Optional[str] = None
    qc_config: Optional[ClusterQCConfig] = None
    timeout_seconds: Optional[int] = None
    max_concurrent: Optional[int] = None
    is_default: Optional[bool] = None


# ============================================================
# 调度规则配置模型
# ============================================================

class ClusterDependency(BaseModel):
    """集群依赖配置"""
    depends_on: List[str] = Field(default_factory=list)
    can_parallel_with: List[str] = Field(default_factory=list)


class ClusterSchedulerSettings(BaseModel):
    """集群调度设置"""
    max_concurrent: int = 10
    timeout_seconds: int = 300
    default_human_qc_enabled: bool = False
    priority_boost: int = 0


class GlobalSchedulerSettings(BaseModel):
    """全局调度设置"""
    max_concurrent_projects: int = 100
    default_max_retries: int = 3
    default_ai_qc_threshold: float = DEFAULT_AI_QC_RELEASE_RATIO
    retry_delay_seconds: List[int] = Field(default_factory=lambda: [5, 30, 120])
    # 本机动态派发：最大并发子任务数；超限则入队不派发
    max_concurrency: int = 10
    # 负载阈值：CPU/内存高于此百分比则暂停派发
    load_threshold_pause: float = 85.0
    # 负载恢复：低于此百分比则恢复派发
    load_threshold_resume: float = 60.0


class QueuePolicy(BaseModel):
    """队列策略（FIFO/优先级/按集群轮询）"""
    policy: str = "fifo"  # fifo | priority | round_robin_by_cluster
    round_robin_by_cluster_enabled: bool = False  # 按集群轮询当前可暂不启用


class SchedulerRules(BaseModel):
    """调度规则配置"""
    version: str = "1.0.0"
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    
    cluster_dependencies: Dict[str, ClusterDependency] = Field(default_factory=dict)
    global_settings: GlobalSchedulerSettings = Field(default_factory=GlobalSchedulerSettings)
    cluster_settings: Dict[str, ClusterSchedulerSettings] = Field(default_factory=dict)
    # 集群扩展预留：多节点时填写 node_id、capacity 等；当前单机可为空
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    queue_policy: QueuePolicy = Field(default_factory=QueuePolicy)


# ============================================================
# 人工质检相关模型
# ============================================================

class HumanQCRequest(BaseModel):
    """人工质检请求"""
    sub_task_id: str
    project_id: str
    cluster_type: str
    qc_output_id: str
    qc_data: Dict[str, Any] = Field(default_factory=dict)


class HumanQCResult(BaseModel):
    """人工质检结果"""
    approved: bool
    reviewer_id: str
    reviewer_name: Optional[str] = None
    feedback: str = ""
    reviewed_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    score_override: Optional[float] = None


class HumanQCSubmitRequest(BaseModel):
    """提交人工质检结果请求"""
    sub_task_id: str
    project_id: str
    approved: bool
    feedback: str = ""
    score_override: Optional[float] = None


class HumanQCQueueItem(BaseModel):
    """人工质检队列项"""
    queue_item_id: str
    sub_task_id: str
    project_id: str
    project_name: str
    cluster_type: str
    cluster_name: str
    qc_output_id: str
    qc_data: Dict[str, Any] = Field(default_factory=dict)
    created_at: str
    status: str = "pending"  # pending | reviewing | completed


class HumanQCQueueResponse(BaseModel):
    """人工质检队列响应"""
    items: List[HumanQCQueueItem]
    total: int
    pending_count: int
    reviewing_count: int
