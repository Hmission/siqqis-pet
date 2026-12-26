"""
审校模块契约 (Review Contract)

定义审校/回顾域的标准接口。review_* 域的外部调用者只通过此契约交互，
禁止直接 import review_* 内部实现。

修改前置条件:
- 读取 review_resume_coordinator / review_checkpoint_inspector 等 manifest
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field
from enum import Enum


class ReviewSessionStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    AWAITING_INPUT = "awaiting_input"
    TIMEOUT = "timeout"


class ReviewCheckpointInfo(BaseModel):
    """检查点信息"""
    checkpoint_id: str
    execution_id: str
    node_id: str = ""
    status: ReviewSessionStatus = ReviewSessionStatus.ACTIVE
    snapshot: dict = Field(default_factory=dict)
    created_at: Optional[str] = None


class ResumeRequest(BaseModel):
    """恢复执行请求"""
    execution_id: str
    checkpoint_id: Optional[str] = None
    resume_from_node: Optional[str] = None
    overrides: dict = Field(default_factory=dict)


class ResumeResponse(BaseModel):
    """恢复执行结果"""
    execution_id: str
    status: str = "resumed"
    resumed_from: Optional[str] = None
    error: Optional[str] = None


class ReviewHealthSnapshot(BaseModel):
    """审校域健康快照"""
    active_sessions: int = 0
    paused_sessions: int = 0
    checkpoint_count: int = 0
    details: dict = Field(default_factory=dict)


@runtime_checkable
class ReviewProtocol(Protocol):
    """审校模块协议 — 外部调用者只通过此接口操作审校域"""

    async def resume_execution(self, request: ResumeRequest) -> ResumeResponse: ...

    async def get_checkpoint(
        self, execution_id: str
    ) -> Optional[ReviewCheckpointInfo]: ...

    def get_health_snapshot(self) -> ReviewHealthSnapshot: ...
