"""
调度中心契约 (Dispatch Contract)

定义调度中心的标准接口。dispatch_* 域的外部调用者只通过此契约交互，
禁止直接 import dispatch_* 内部实现。

修改前置条件:
- 读取 dispatch_state_manager / dispatch_worker_finalize 等 manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field
from enum import Enum


class DispatchTaskStatus(str, Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DEAD_LETTER = "dead_letter"


class DispatchTaskRequest(BaseModel):
    """提交调度任务请求"""
    project_id: str
    node_id: str = ""
    inputs: dict = Field(default_factory=dict)
    priority: int = 0
    metadata: dict = Field(default_factory=dict)


class DispatchTaskResponse(BaseModel):
    """调度任务结果"""
    task_id: str
    project_id: str
    status: DispatchTaskStatus = DispatchTaskStatus.PENDING
    error: Optional[str] = None
    metadata: dict = Field(default_factory=dict)


class DispatchStatusQuery(BaseModel):
    """状态查询"""
    task_id: Optional[str] = None
    project_id: Optional[str] = None


class DispatchStatusResult(BaseModel):
    """状态查询结果"""
    task_id: str
    project_id: str
    status: DispatchTaskStatus
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    execution_id: Optional[str] = None
    error: Optional[str] = None


@runtime_checkable
class DispatchProtocol(Protocol):
    """调度中心协议 — 外部调用者只通过此接口操作调度域"""

    async def submit(self, request: DispatchTaskRequest) -> DispatchTaskResponse: ...

    async def cancel(self, task_id: str) -> bool: ...

    async def get_status(self, query: DispatchStatusQuery) -> DispatchStatusResult: ...

    def finalize(self, task_id: str, status: DispatchTaskStatus) -> bool: ...
