"""
事件系统契约

定义事件发布/订阅的标准接口。

修改前置条件:
- 读取 events 相关 manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, AsyncIterator, runtime_checkable
from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum


class EventType(str, Enum):
    NODE_START = "node_start"
    NODE_COMPLETE = "node_complete"
    NODE_ERROR = "node_error"
    WORKFLOW_START = "workflow_start"
    WORKFLOW_COMPLETE = "workflow_complete"
    WORKFLOW_ERROR = "workflow_error"
    COST_RECORD = "cost_record"


class MCPEvent(BaseModel):
    source_module: str
    event_type: EventType
    payload: dict = Field(default_factory=dict)
    trace_id: str = ""
    execution_id: str = ""
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class EventFilter(BaseModel):
    event_types: list[EventType] = Field(default_factory=list)
    execution_id: Optional[str] = None
    source_module: Optional[str] = None


@runtime_checkable
class EventBusProtocol(Protocol):
    async def publish(self, event: MCPEvent) -> None: ...
    async def subscribe(self, filter: EventFilter) -> AsyncIterator[MCPEvent]: ...
