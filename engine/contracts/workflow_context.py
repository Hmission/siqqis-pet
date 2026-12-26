"""
工作流上下文契约

定义上下文管理的接口 - 节点间数据传递的标准。

修改前置条件:
- 读取 services/workflow_context 相关 manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field, ConfigDict


class PortMapping(BaseModel):
    """统一端口映射。

    运行时上下文(ContextSnapshot)总是填充 node_id 字段；
    画布边级(WorkflowEdge.portMappings)可省略 node_id（默认空串），
    因为 node 信息已在 edge.source/edge.target 上。
    """
    source_node_id: str = ""
    source_port: str
    target_node_id: str = ""
    target_port: str
    transform: Optional[str] = None

    model_config = ConfigDict(extra="allow")


class ContextSnapshot(BaseModel):
    execution_id: str
    node_outputs: dict[str, dict] = Field(default_factory=dict)
    global_data: dict[str, Any] = Field(default_factory=dict)
    port_mappings: list[PortMapping] = Field(default_factory=list)


@runtime_checkable
class WorkflowContextProtocol(Protocol):
    def set_node_output(self, node_id: str, output: dict) -> None: ...
    def get_node_input(self, node_id: str) -> dict: ...
    def get_snapshot(self) -> ContextSnapshot: ...
    def restore_from_snapshot(self, snapshot: ContextSnapshot) -> None: ...
