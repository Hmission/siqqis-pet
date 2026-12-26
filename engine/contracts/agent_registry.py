"""
智能体注册中心契约

定义节点注册和发现的接口。

修改前置条件:
- 读取 agent_registry 相关 manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, runtime_checkable
from pydantic import BaseModel, Field
from enum import Enum


class PortType(str, Enum):
    DATA = "data"
    TEXT = "text"       # [向下兼容] 等价于 DATA
    JSON = "json"       # [向下兼容] 等价于 DATA
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


class PortDefinition(BaseModel):
    name: str
    port_type: PortType = PortType.DATA
    description: str = ""
    required: bool = True


class NodeDefinition(BaseModel):
    node_type: str
    display_name: str
    category: str = ""
    input_ports: list[PortDefinition] = Field(default_factory=list)
    output_ports: list[PortDefinition] = Field(default_factory=list)
    config_schema: dict = Field(default_factory=dict)
    allowed_levels: list[str] = Field(default_factory=lambda: ["main"])
    design_doc: Optional[str] = None


@runtime_checkable
class AgentRegistryProtocol(Protocol):
    def register(self, definition: NodeDefinition) -> None: ...
    def get(self, node_type: str) -> Optional[NodeDefinition]: ...
    def get_all(self) -> list[NodeDefinition]: ...
    def get_by_category(self, category: str) -> list[NodeDefinition]: ...
