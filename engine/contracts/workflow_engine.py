"""
工作流引擎契约

定义工作流引擎的输入/输出接口。

修改前置条件:
- 读取 services/workflow_engine 相关 manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field
from enum import Enum


class ExecutionMode(str, Enum):
    CANVAS = "canvas"
    DEBUG = "debug"
    PIPELINE = "pipeline"


class ExecutionStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SUCCESS = "success"
    FAILED = "failed"
    PAUSED = "paused"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    PARTIAL = "partial"


class ExecuteWorkflowRequest(BaseModel):
    workflow_id: str
    inputs: dict = Field(default_factory=dict)
    execution_mode: ExecutionMode = ExecutionMode.CANVAS
    breakpoints: list[str] = Field(default_factory=list)
    checkpoint_id: Optional[str] = None


class ExecuteWorkflowResponse(BaseModel):
    execution_id: str
    status: ExecutionStatus
    outputs: dict = Field(default_factory=dict)
    node_results: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)


class NodeExecutionResult(BaseModel):
    node_id: str
    node_type: str
    status: ExecutionStatus
    inputs: dict = Field(default_factory=dict)
    outputs: dict = Field(default_factory=dict)
    duration_ms: float = 0
    error: Optional[str] = None


@runtime_checkable
class WorkflowEngineProtocol(Protocol):
    async def execute(self, request: ExecuteWorkflowRequest) -> ExecuteWorkflowResponse: ...
    async def cancel(self, execution_id: str) -> bool: ...
    async def get_status(self, execution_id: str) -> ExecutionStatus: ...
