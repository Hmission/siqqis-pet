"""
API 网关契约

定义外部 API 调用的标准接口。

修改前置条件:
- 读取 api_gateway 相关 manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field


class APIRequest(BaseModel):
    config_id: str
    prompt: str = ""
    system_prompt: str = ""
    images: list[str] = Field(default_factory=list)
    params: dict = Field(default_factory=dict)
    timeout: float = 120.0


class APIResponse(BaseModel):
    success: bool
    content: Any = None
    error: Optional[str] = None
    latency_ms: float = 0
    cost: float = 0
    model_used: str = ""
    metadata: dict = Field(default_factory=dict)


@runtime_checkable
class APIGatewayProtocol(Protocol):
    async def execute(self, request: APIRequest) -> APIResponse: ...
    async def health_check(self, config_id: str) -> bool: ...
