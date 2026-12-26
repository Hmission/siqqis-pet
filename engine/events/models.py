"""
事件数据模型

定义统一的事件格式和相关枚举类型。
所有系统事件都遵循此格式，便于统一收集、存储和查询。
"""

import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Dict, Any, Optional, List
import json


class EventType(str, Enum):
    """
    事件类型枚举
    
    命名规范: {category}.{action}
    - category: api, workflow, node, task, review, config, system, cost
    - action: start, complete, error, create, update, delete, etc.
    """
    
    # === API 相关 ===
    API_CALL_START = "api.call.start"          # API 调用开始
    API_CALL_SUCCESS = "api.call.success"      # API 调用成功
    API_CALL_ERROR = "api.call.error"          # API 调用失败
    API_CALL_TIMEOUT = "api.call.timeout"      # API 调用超时
    API_CALL_RETRY = "api.call.retry"          # API 调用重试
    
    # === 工作流相关 ===
    WORKFLOW_START = "workflow.start"          # 工作流开始
    WORKFLOW_COMPLETE = "workflow.complete"    # 工作流完成
    WORKFLOW_ERROR = "workflow.error"          # 工作流错误
    WORKFLOW_CANCEL = "workflow.cancel"        # 工作流取消
    WORKFLOW_PAUSE = "workflow.pause"          # 工作流暂停
    WORKFLOW_RESUME = "workflow.resume"        # 工作流恢复
    
    # === 节点执行 ===
    NODE_START = "node.start"                  # 节点执行开始
    NODE_COMPLETE = "node.complete"            # 节点执行完成
    NODE_ERROR = "node.error"                  # 节点执行错误
    NODE_RETRY = "node.retry"                  # 节点重试
    NODE_SKIP = "node.skip"                    # 节点跳过
    NODE_PROGRESS = "node.progress"            # 节点进度更新（用于执行可视化）
    
    # === 流水线执行（Phase 7 扩展） ===
    PIPELINE_START = "pipeline.start"          # 流水线开始
    PIPELINE_COMPLETE = "pipeline.complete"    # 流水线完成
    PIPELINE_ERROR = "pipeline.error"          # 流水线错误
    PIPELINE_PAUSED = "pipeline.paused"        # 流水线暂停
    PIPELINE_RESUMED = "pipeline.resumed"      # 流水线恢复
    
    # === 集群执行（Phase 7 扩展） ===
    CLUSTER_START = "cluster.start"            # 集群开始
    CLUSTER_COMPLETE = "cluster.complete"      # 集群完成
    CLUSTER_ERROR = "cluster.error"            # 集群错误
    CLUSTER_SKIP = "cluster.skip"              # 集群跳过
    CLUSTER_RETRY = "cluster.retry"            # 集群重试
    
    # === 智能体执行（Phase 7 扩展） ===
    AGENT_START = "agent.start"                # 智能体开始
    AGENT_COMPLETE = "agent.complete"          # 智能体完成
    AGENT_ERROR = "agent.error"                # 智能体错误
    
    # === 质检相关（Phase 7 扩展） ===
    QC_START = "qc.start"                      # 质检开始
    QC_PASS = "qc.pass"                        # 质检通过
    QC_FAIL = "qc.fail"                        # 质检失败
    QC_ROLLBACK = "qc.rollback"                # 质检打回
    
    # === 任务处理 ===
    TASK_CREATE = "task.create"                # 任务创建
    TASK_ASSIGN = "task.assign"                # 任务分配
    TASK_START = "task.start"                  # 任务开始
    TASK_COMPLETE = "task.complete"            # 任务完成
    TASK_ERROR = "task.error"                  # 任务错误
    TASK_CANCEL = "task.cancel"                # 任务取消
    
    # === 审核相关 ===
    REVIEW_REQUEST = "review.request"          # 提交审核
    REVIEW_START = "review.start"              # 开始审核
    REVIEW_APPROVE = "review.approve"          # 审核通过
    REVIEW_REJECT = "review.reject"            # 审核驳回
    REVIEW_MODIFY = "review.modify"            # 修改后通过
    REVIEW_TIMEOUT = "review.timeout"          # 审核超时
    
    # === 配置相关 ===
    CONFIG_CREATE = "config.create"            # 配置创建
    CONFIG_UPDATE = "config.update"            # 配置更新
    CONFIG_DELETE = "config.delete"            # 配置删除
    CONFIG_TEST = "config.test"                # 配置测试
    CONFIG_TOGGLE = "config.toggle"            # 配置启用/停用
    
    # === 系统相关 ===
    SYSTEM_START = "system.start"              # 系统启动
    SYSTEM_SHUTDOWN = "system.shutdown"        # 系统关闭
    SYSTEM_ERROR = "system.error"              # 系统错误
    SYSTEM_HEALTH = "system.health"            # 健康检查
    SYSTEM_WARN = "system.warn"                # 系统警告
    
    # === 成本相关 ===
    COST_RECORD = "cost.record"                # 成本记录
    COST_ALERT = "cost.alert"                  # 成本告警
    BUDGET_WARNING = "budget.warning"          # 预算警告
    BUDGET_EXCEEDED = "budget.exceeded"        # 预算超支
    
    # === 资产相关 ===
    ASSET_CREATE = "asset.create"              # 资产创建
    ASSET_UPDATE = "asset.update"              # 资产更新
    ASSET_DELETE = "asset.delete"              # 资产删除
    ASSET_PUBLISH = "asset.publish"            # 资产发布
    
    # === 用户操作 ===
    USER_LOGIN = "user.login"                  # 用户登录
    USER_LOGOUT = "user.logout"                # 用户登出
    USER_ACTION = "user.action"                # 用户操作

    # === 调度台（流水线调度台原子化埋点）===
    DISPATCH_TASK_ALLOWED = "dispatch.task.allowed"      # 任务允许进入运行
    DISPATCH_TASK_REJECTED = "dispatch.task.rejected"    # 任务拒绝
    DISPATCH_RULE_SELECTED = "dispatch.rule.selected"    # 调度规则选中
    DISPATCH_EXECUTION_START = "dispatch.execution.start"  # 调度执行开始

    # === 视频生成任务（异步轮询）===
    VIDEO_TASK_SUBMIT = "video.task.submit"              # 视频任务提交
    VIDEO_TASK_POLL = "video.task.poll"                  # 视频任务轮询
    VIDEO_TASK_PROGRESS = "video.task.progress"          # 视频任务进度更新
    VIDEO_TASK_COMPLETE = "video.task.complete"          # 视频任务完成
    VIDEO_TASK_FAIL = "video.task.fail"                  # 视频任务失败
    VIDEO_TASK_TIMEOUT = "video.task.timeout"            # 视频任务超时
    VIDEO_TASK_CANCEL = "video.task.cancel"              # 视频任务取消

    # === 外部触发（Wave 47）===
    SYSTEM_EXTERNAL = "system.external"                  # 外部 Webhook 接收事件


class EventLevel(str, Enum):
    """
    事件级别枚举
    
    用于日志过滤和告警触发。
    """
    DEBUG = "debug"       # 调试信息，仅开发环境
    INFO = "info"         # 普通信息，正常业务流程
    WARN = "warn"         # 警告，需要关注但不影响运行
    ERROR = "error"       # 错误，影响单个操作
    CRITICAL = "critical" # 严重错误，影响系统运行


class EventCategory(str, Enum):
    """
    事件分类
    
    用于事件分组和过滤。
    """
    API = "api"           # API 调用
    WORKFLOW = "workflow" # 工作流
    NODE = "node"         # 节点执行
    TASK = "task"         # 任务处理
    REVIEW = "review"     # 审核
    CONFIG = "config"     # 配置
    SYSTEM = "system"     # 系统
    COST = "cost"         # 成本
    ASSET = "asset"       # 资产
    USER = "user"         # 用户


@dataclass
class Event:
    """
    统一事件格式
    
    所有系统事件都使用此格式，包含：
    - 事件标识和类型
    - 事件来源
    - 关联上下文（用于链路追踪）
    - 业务上下文
    - 事件数据
    - 性能指标
    - 元数据和标签
    
    Example:
        event = Event(
            event_type=EventType.API_CALL_SUCCESS,
            source="api_gateway",
            message="API 调用成功",
            config_id="volcengine_video",
            data={"latency_ms": 1523, "status_code": 200}
        )
    """
    
    # === 事件标识 ===
    event_type: EventType                      # 事件类型
    message: str                               # 可读消息
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))  # 唯一事件ID
    timestamp: datetime = field(default_factory=datetime.now)         # 事件时间
    
    # === 事件来源 ===
    source: str = "unknown"                    # 来源模块 (api_gateway, workflow_engine, ...)
    source_version: str = "1.0.0"              # 模块版本
    
    # === 关联上下文（用于链路追踪） ===
    correlation_id: Optional[str] = None       # 关联ID (用于追踪同一请求链路)
    session_id: Optional[str] = None           # 会话ID
    user_id: Optional[str] = None              # 用户ID
    center: Optional[str] = None               # 业务中心/分区（如 dispatch、review；与 collector 上下文一致）
    
    # === 业务上下文 ===
    workflow_id: Optional[str] = None          # 工作流ID
    task_id: Optional[str] = None              # 任务ID
    node_id: Optional[str] = None              # 节点ID
    config_id: Optional[str] = None            # 配置ID (API配置)
    project_id: Optional[str] = None           # 项目ID
    
    # === 层级上下文（Phase 7 扩展：执行可视化） ===
    execution_id: Optional[str] = None         # 执行ID
    pipeline_id: Optional[str] = None          # 流水线ID
    cluster_id: Optional[str] = None           # 集群ID
    agent_id: Optional[str] = None             # 智能体ID
    
    # === 进度信息（Phase 7 扩展：执行可视化） ===
    progress: Optional[int] = None             # 进度百分比 (0-100)
    step: Optional[int] = None                 # 执行步骤号
    total_steps: Optional[int] = None          # 总步骤数
    
    # === 事件级别和数据 ===
    level: EventLevel = EventLevel.INFO        # 事件级别
    data: Dict[str, Any] = field(default_factory=dict)  # 事件详细数据
    
    # === 性能指标 ===
    duration_ms: Optional[float] = None        # 耗时（毫秒）
    
    # === 元数据 ===
    tags: List[str] = field(default_factory=list)      # 标签 (用于快速过滤)
    metadata: Dict[str, Any] = field(default_factory=dict)  # 其他元数据
    
    def __post_init__(self):
        """后处理：确保类型正确"""
        if isinstance(self.event_type, str):
            self.event_type = EventType(self.event_type)
        if isinstance(self.level, str):
            self.level = EventLevel(self.level)
        if isinstance(self.timestamp, str):
            self.timestamp = datetime.fromisoformat(self.timestamp)
    
    @property
    def category(self) -> str:
        """获取事件分类"""
        return self.event_type.value.split(".")[0]
    
    @property
    def action(self) -> str:
        """获取事件动作"""
        parts = self.event_type.value.split(".")
        return ".".join(parts[1:]) if len(parts) > 1 else ""
    
    @property
    def is_error(self) -> bool:
        """是否为错误事件"""
        return self.level in [EventLevel.ERROR, EventLevel.CRITICAL]
    
    @property
    def is_success(self) -> bool:
        """是否为成功事件"""
        return "success" in self.event_type.value or "complete" in self.event_type.value
    
    def to_dict(self) -> Dict[str, Any]:
        """
        转换为字典格式
        
        用于 JSON 序列化存储。
        """
        return {
            "event_id": self.event_id,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "source": self.source,
            "source_version": self.source_version,
            "correlation_id": self.correlation_id,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "center": self.center,
            "workflow_id": self.workflow_id,
            "task_id": self.task_id,
            "node_id": self.node_id,
            "config_id": self.config_id,
            "project_id": self.project_id,
            # Phase 7 扩展字段
            "execution_id": self.execution_id,
            "pipeline_id": self.pipeline_id,
            "cluster_id": self.cluster_id,
            "agent_id": self.agent_id,
            "progress": self.progress,
            "step": self.step,
            "total_steps": self.total_steps,
            # 基础字段
            "level": self.level.value,
            "message": self.message,
            "data": self.data,
            "duration_ms": self.duration_ms,
            "tags": self.tags,
            "metadata": self.metadata,
        }
    
    def to_json(self) -> str:
        """转换为 JSON 字符串"""
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Event":
        """从字典创建实例"""
        return cls(
            event_id=data.get("event_id", str(uuid.uuid4())),
            event_type=EventType(data["event_type"]),
            timestamp=datetime.fromisoformat(data["timestamp"]) if data.get("timestamp") else datetime.now(),
            source=data.get("source", "unknown"),
            source_version=data.get("source_version", "1.0.0"),
            correlation_id=data.get("correlation_id"),
            session_id=data.get("session_id"),
            user_id=data.get("user_id"),
            center=data.get("center"),
            workflow_id=data.get("workflow_id"),
            task_id=data.get("task_id"),
            node_id=data.get("node_id"),
            config_id=data.get("config_id"),
            project_id=data.get("project_id"),
            # Phase 7 扩展字段
            execution_id=data.get("execution_id"),
            pipeline_id=data.get("pipeline_id"),
            cluster_id=data.get("cluster_id"),
            agent_id=data.get("agent_id"),
            progress=data.get("progress"),
            step=data.get("step"),
            total_steps=data.get("total_steps"),
            # 基础字段
            level=EventLevel(data.get("level", "info")),
            message=data.get("message", ""),
            data=data.get("data", {}),
            duration_ms=data.get("duration_ms"),
            tags=data.get("tags", []),
            metadata=data.get("metadata", {}),
        )
    
    @classmethod
    def from_json(cls, json_str: str) -> "Event":
        """从 JSON 字符串创建实例"""
        return cls.from_dict(json.loads(json_str))
    
    def to_log_line(self) -> str:
        """
        转换为日志行格式
        
        格式: {timestamp} [{level}] [{source}] [{event_type}] {message} | context | data
        """
        context_parts = []
        if self.workflow_id:
            context_parts.append(f"workflow={self.workflow_id}")
        if self.task_id:
            context_parts.append(f"task={self.task_id}")
        if self.node_id:
            context_parts.append(f"node={self.node_id}")
        if self.config_id:
            context_parts.append(f"config={self.config_id}")
        if self.correlation_id:
            context_parts.append(f"correlation={self.correlation_id}")
        
        context_str = " ".join(context_parts) if context_parts else "-"
        data_str = json.dumps(self.data, ensure_ascii=False) if self.data else "{}"
        
        return (
            f"{self.timestamp.isoformat()} "
            f"[{self.level.value.upper():8}] "
            f"[{self.source}] "
            f"[{self.event_type.value}] "
            f"{self.message} "
            f"| {context_str} "
            f"| {data_str}"
        )


@dataclass
class EventFilter:
    """
    事件过滤器
    
    用于查询事件时的条件过滤。
    """
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    event_types: Optional[List[EventType]] = None
    levels: Optional[List[EventLevel]] = None
    sources: Optional[List[str]] = None
    workflow_id: Optional[str] = None
    execution_id: Optional[str] = None
    task_id: Optional[str] = None
    node_id: Optional[str] = None
    config_id: Optional[str] = None
    project_id: Optional[str] = None
    user_id: Optional[str] = None
    center: Optional[str] = None
    correlation_id: Optional[str] = None
    tags: Optional[List[str]] = None
    is_error: Optional[bool] = None
    
    def matches(self, event: Event) -> bool:
        """检查事件是否匹配过滤条件"""
        if self.start_time and event.timestamp < self.start_time:
            return False
        if self.end_time and event.timestamp > self.end_time:
            return False
        if self.event_types and event.event_type not in self.event_types:
            return False
        if self.levels and event.level not in self.levels:
            return False
        if self.sources and event.source not in self.sources:
            return False
        if self.workflow_id and event.workflow_id != self.workflow_id:
            return False
        if self.execution_id and event.execution_id != self.execution_id:
            return False
        if self.task_id and event.task_id != self.task_id:
            return False
        if self.node_id and event.node_id != self.node_id:
            return False
        if self.config_id and event.config_id != self.config_id:
            return False
        if self.project_id and event.project_id != self.project_id:
            return False
        if self.user_id and event.user_id != self.user_id:
            return False
        if self.center:
            ev_center = event.center or (event.metadata or {}).get("center") or (event.data or {}).get("center")
            if ev_center != self.center:
                return False
        if self.correlation_id and event.correlation_id != self.correlation_id:
            return False
        if self.tags:
            if not any(tag in event.tags for tag in self.tags):
                return False
        if self.is_error is not None and event.is_error != self.is_error:
            return False
        return True
