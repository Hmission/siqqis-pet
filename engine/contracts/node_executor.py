"""
节点执行器契约

定义节点执行的输入/输出接口。

修改前置条件:
- 读取 services/node_executors 相关 manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field


class NodeExecutionRequest(BaseModel):
    node_id: str
    node_type: str
    inputs: dict = Field(default_factory=dict)
    config: dict = Field(default_factory=dict)
    execution_id: str = ""
    project_id: Optional[str] = None


class NodeExecutionResponse(BaseModel):
    node_id: str
    outputs: dict = Field(default_factory=dict)
    status: str = "completed"
    duration_ms: float = 0
    error: Optional[str] = None
    metadata: dict = Field(default_factory=dict)


@runtime_checkable
class NodeExecutorProtocol(Protocol):
    async def execute(self, request: NodeExecutionRequest) -> NodeExecutionResponse: ...
    def supports_node_type(self, node_type: str) -> bool: ...
