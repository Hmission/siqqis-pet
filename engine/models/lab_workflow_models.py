"""
智能体实验室 - 工作流数据模型（增强版）

支持版本管理、执行历史、发布状态等完整的生产级功能。
"""

from pydantic import BaseModel, Field, ConfigDict
from typing import Dict, Any, List, Optional, Union
from datetime import datetime
from enum import Enum
import uuid


class NodeType(str, Enum):
    """节点类型枚举"""
    LLM = "llm"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    QC = "qc"
    AGENT = "agent"  # 来自注册表的智能体节点
    CUSTOM = "custom"


class NodeCategory(str, Enum):
    """节点分类枚举 - 用于区分节点层级"""
    CLUSTER = "cluster"              # 集群节点 - 预封装流程，可双击展开内部工作流
    COMPOSITE_AGENT = "composite_agent"  # 复合智能体 - 可包含原子节点的智能体
    AGENT = "agent"                  # 智能体节点 - 单一功能单元
    ATOMIC = "atomic"                # 原子节点 - 最小执行单元（逻辑组件）


class WorkflowStatus(str, Enum):
    """工作流状态"""
    DRAFT = "draft"           # 草稿
    PUBLISHED = "published"   # 已发布
    ARCHIVED = "archived"     # 已归档
    DEPRECATED = "deprecated" # 已废弃
    LOCKED = "locked"         # 锁定（模板资产·只读·禁止编辑）


try:
    from contracts.workflow_engine import ExecutionStatus  # SSOT: contracts/workflow_engine.py
except (ImportError, ModuleNotFoundError):
    class ExecutionStatus(str, Enum):
        """执行状态（fallback：tests/contracts 路径冲突时使用）"""
        PENDING = "pending"
        RUNNING = "running"
        COMPLETED = "completed"
        SUCCESS = "success"
        FAILED = "failed"
        PAUSED = "paused"
        TIMEOUT = "timeout"
        CANCELLED = "cancelled"
        PARTIAL = "partial"


class NodePosition(BaseModel):
    """节点位置"""
    x: float
    y: float


try:
    from contracts.workflow_context import PortMapping  # SSOT: contracts/workflow_context.py
except (ImportError, ModuleNotFoundError):
    class PortMapping(BaseModel):
        """端口映射（fallback：tests/contracts 路径冲突时使用）"""
        source_node_id: str = ""
        source_port: str
        target_node_id: str = ""
        target_port: str
        transform: Optional[str] = None
        model_config = ConfigDict(extra="allow")


class RecoverableOnRule(BaseModel):
    """恢复路径协议 — 画布节点声明失败后的降级策略 (§ADR-0210 刀二)
    
    画布作者在节点上声明 recoverable_on，引擎读取并执行对应策略，
    替代引擎代码中硬编码的 fallback。
    """
    condition: str = Field(..., description="触发条件: upstream_data_missing | node_timeout | node_error")
    strategy: str = Field(..., description="恢复策略: skip_subtree | retry_with_backoff | continue_with_default")
    default_output: Optional[Dict[str, Any]] = Field(None, description="continue_with_default 策略的默认输出值")
    max_retries: int = Field(3, description="retry_with_backoff 策略的最大重试次数")
    backoff_base: float = Field(2.0, description="retry_with_backoff 策略的退避基数(秒)")
    model_config = ConfigDict(extra="allow")


class NodeData(BaseModel):
    """节点数据"""
    label: str
    type: Optional[str] = None
    nodeTypeId: Optional[str] = None  # 智能体注册表中的节点类型ID
    icon: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    inputPorts: List[Dict[str, Any]] = Field(default_factory=list)
    outputPorts: List[Dict[str, Any]] = Field(default_factory=list)
    configSchema: List[Dict[str, Any]] = Field(default_factory=list)
    
    # 集群内部画布支持
    nodeCategory: Optional[str] = Field(None, description="节点分类: cluster/agent/atomic")
    subWorkflowId: Optional[str] = Field(None, description="子工作流ID（当nodeCategory为cluster时）")
    clusterId: Optional[str] = Field(None, description="所属集群ID")
    
    # 恢复路径协议 (§ADR-0210 刀二)
    recoverable_on: Optional[List[RecoverableOnRule]] = Field(None, description="恢复路径声明列表")
    
    model_config = ConfigDict(extra="allow")


class WorkflowNode(BaseModel):
    """工作流节点"""
    id: str
    type: str = "default"
    position: Optional[NodePosition] = None  # 引擎不需要布局信息，UI 层关注即可
    data: Union[NodeData, Dict[str, Any]]
    style: Optional[Dict[str, Any]] = None
    selected: bool = False
    
    model_config = ConfigDict(extra="allow")


class WorkflowEdge(BaseModel):
    """工作流连接线"""
    id: str
    source: str
    target: str
    sourceHandle: Optional[str] = None
    targetHandle: Optional[str] = None
    style: Optional[Dict[str, Any]] = None
    animated: bool = False
    # 端口映射配置
    portMappings: List[PortMapping] = Field(default_factory=list)
    # S2+EDGE: 中继点 waypoints、editable-path 等；完整写出与读入以支持 waypoints 持久化
    data: Optional[Dict[str, Any]] = None
    # S2: 边类型，如 'editable-path' | 'bezier'，保证持久化与加载时保留，EditablePathEdge 渲染
    type: Optional[str] = None

    model_config = ConfigDict(extra="allow")


class WorkflowPermissions(BaseModel):
    """工作流权限信息"""
    owner: Optional[str] = Field(None, description="所有者用户ID")
    shared_with: List[str] = Field(default_factory=list, description="共享给的用户ID列表")
    public: bool = Field(False, description="是否公开（所有用户可访问，只读）")
    read_only: List[str] = Field(default_factory=list, description="只读用户ID列表")


class WorkflowMetadata(BaseModel):
    """工作流元数据"""
    tags: List[str] = Field(default_factory=list)
    category: Optional[str] = None
    thumbnail: Optional[str] = None
    estimated_duration: Optional[int] = None  # 预估执行时间（秒）
    input_schema: Dict[str, Any] = Field(default_factory=dict)  # 工作流输入Schema
    output_schema: Dict[str, Any] = Field(default_factory=dict) # 工作流输出Schema


class WorkflowVersion(BaseModel):
    """工作流版本信息"""
    version: str
    version_number: int
    created_at: str
    created_by: Optional[str] = None
    change_log: Optional[str] = None
    snapshot_id: str  # 版本快照文件ID


class WorkflowDefinition(BaseModel):
    """工作流定义 - 完整版"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), description="工作流唯一标识符")
    name: str = Field(..., description="工作流名称")
    description: Optional[str] = Field(None, description="工作流描述")
    timeout: Optional[int] = Field(300, description="全局超时时间（秒）")
    
    # 画布数据
    nodes: List[WorkflowNode] = Field(default_factory=list, description="节点列表")
    edges: List[WorkflowEdge] = Field(default_factory=list, description="连接线列表")
    
    # 版本信息
    version: str = Field("1.0.0", description="当前版本号")
    version_number: int = Field(1, description="版本序号（用于排序）")
    
    # 时间戳
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(), description="创建时间")
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat(), description="更新时间")
    
    # 归属信息
    created_by: Optional[str] = Field(None, description="创建者")
    updated_by: Optional[str] = Field(None, description="最后更新者")
    
    # 状态
    status: WorkflowStatus = Field(WorkflowStatus.DRAFT, description="工作流状态")
    
    # 元数据
    metadata: WorkflowMetadata = Field(default_factory=WorkflowMetadata)
    
    # 权限信息
    permissions: Optional[WorkflowPermissions] = Field(None, description="工作流权限信息")
    
    # 发布信息（如果已发布为集群）
    published_cluster_id: Optional[str] = Field(None, description="发布后的集群ID")
    published_at: Optional[str] = Field(None, description="发布时间")
    
    # 子工作流支持（用于集群内部画布）
    is_sub_workflow: bool = Field(False, description="是否为子工作流")
    parent_workflow_id: Optional[str] = Field(None, description="父工作流ID")
    parent_node_id: Optional[str] = Field(None, description="父工作流中对应的节点ID")
    
    model_config = ConfigDict(use_enum_values=True, extra="allow")


class WorkflowListItem(BaseModel):
    """工作流列表项（简化版）"""
    id: str
    name: str
    description: Optional[str] = None
    version: str = "1.0.0"
    version_number: int = 1
    status: str = "draft"
    updated_at: str
    created_by: Optional[str] = None
    node_count: int = 0
    edge_count: int = 0
    tags: List[str] = Field(default_factory=list)
    published_cluster_id: Optional[str] = None


class WorkflowVersionInfo(BaseModel):
    """工作流版本信息（用于版本列表）"""
    version: str
    version_number: int
    created_at: str
    created_by: Optional[str] = None
    change_log: Optional[str] = None
    node_count: int = 0
    edge_count: int = 0
    snapshot_id: Optional[str] = None


class WorkflowVersionDiff(BaseModel):
    """工作流版本对比结果"""
    base_version: str
    compare_version: str
    nodes_added: List[str] = Field(default_factory=list)
    nodes_removed: List[str] = Field(default_factory=list)
    nodes_modified: List[str] = Field(default_factory=list)
    edges_added: List[str] = Field(default_factory=list)
    edges_removed: List[str] = Field(default_factory=list)
    config_changes: Dict[str, Any] = Field(default_factory=dict)


# ============================================================
# 执行相关模型
# ============================================================

class NodeExecutionState(BaseModel):
    """节点执行状态"""
    node_id: str
    node_label: str
    status: ExecutionStatus = ExecutionStatus.PENDING
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_ms: float = 0.0
    input_snapshot: Dict[str, Any] = Field(default_factory=dict)
    output_snapshot: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    retry_count: int = 0


class WorkflowExecutionResult(BaseModel):
    """工作流执行结果"""
    workflow_id: str
    execution_id: str
    status: str  # success, partial, paused, error, timeout
    result: Optional[Dict[str, Any]] = None
    execution_log: List[Dict[str, Any]] = Field(default_factory=list)
    node_states: List[NodeExecutionState] = Field(default_factory=list)
    execution_time: float = 0.0
    started_at: str
    completed_at: Optional[str] = None
    error: Optional[str] = None
    # 与 utils.execution_client_error.execution_error_detail 同形，供画布/塔台结构化展示
    client_error: Optional[Dict[str, Any]] = None
    # 统一 execution authority 投影，供页面/控制台/调度台共享
    projection: Dict[str, Any] = Field(default_factory=dict)

    # 执行上下文快照
    context_snapshot: Dict[str, Any] = Field(default_factory=dict)


class WorkflowExecutionRecord(BaseModel):
    """工作流执行历史记录"""
    execution_id: str
    workflow_id: str
    workflow_version: str
    status: str
    started_at: str
    completed_at: Optional[str] = None
    duration_ms: float = 0.0
    triggered_by: Optional[str] = None  # 触发者（用户/系统/调度）
    input_data: Dict[str, Any] = Field(default_factory=dict)
    output_data: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None


# ============================================================
# 发布相关模型
# ============================================================

class PublishWorkflowRequest(BaseModel):
    """发布工作流为集群的请求"""
    workflow_id: str
    cluster_name: str
    cluster_description: Optional[str] = None
    cluster_category: str = "custom"  # custom, storyboard, character等
    tags: List[str] = Field(default_factory=list)


class PublishedCluster(BaseModel):
    """已发布的集群信息"""
    cluster_id: str
    cluster_name: str
    description: Optional[str] = None
    category: str
    source_workflow_id: str
    source_workflow_version: str
    published_at: str
    published_by: Optional[str] = None
    status: str = "active"  # active, deprecated, disabled
    execution_count: int = 0
    last_executed_at: Optional[str] = None
    # 集群配置
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    default_config: Dict[str, Any] = Field(default_factory=dict)


# ============================================================
# 请求/响应模型
# ============================================================

class CreateWorkflowRequest(BaseModel):
    """创建工作流请求"""
    name: str
    description: Optional[str] = None
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[Dict[str, Any]] = Field(default_factory=list)
    timeout: int = 300
    tags: List[str] = Field(default_factory=list)


class UpdateWorkflowRequest(BaseModel):
    """更新工作流请求"""
    name: Optional[str] = None
    description: Optional[str] = None
    nodes: Optional[List[Dict[str, Any]]] = None
    edges: Optional[List[Dict[str, Any]]] = None
    timeout: Optional[int] = None
    tags: Optional[List[str]] = None


class SaveAsNewVersionRequest(BaseModel):
    """另存为新版本请求"""
    change_log: Optional[str] = None
    nodes: Optional[List[Dict[str, Any]]] = None
    edges: Optional[List[Dict[str, Any]]] = None


class RollbackVersionRequest(BaseModel):
    """回滚到指定版本请求"""
    target_version: Optional[str] = None
    target_snapshot_id: Optional[str] = None


# ============================================================
# 子工作流（集群内部画布）相关模型
# ============================================================

class SubWorkflowDefinition(BaseModel):
    """子工作流定义 - 用于集群内部画布"""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    description: Optional[str] = None
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[Dict[str, Any]] = Field(default_factory=list)
    parent_workflow_id: str
    parent_node_id: str
    cluster_type: str  # storyboard, character, scene_image, video_segment, audio, compositing
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())


class CreateSubWorkflowRequest(BaseModel):
    """创建子工作流请求"""
    parent_workflow_id: str
    parent_node_id: str
    cluster_type: str
    name: Optional[str] = None
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[Dict[str, Any]] = Field(default_factory=list)


class UpdateSubWorkflowRequest(BaseModel):
    """更新子工作流请求"""
    nodes: List[Dict[str, Any]]
    edges: List[Dict[str, Any]]


class SubWorkflowTemplate(BaseModel):
    """子工作流模板 - 为不同类型集群定义默认的内部流程"""
    cluster_type: str
    name: str
    description: str
    default_nodes: List[Dict[str, Any]]
    default_edges: List[Dict[str, Any]]
