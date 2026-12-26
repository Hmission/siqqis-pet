"""
创意模块契约 (Creative Contract)

定义创意域的标准接口。creative_* 域的外部调用者只通过此契约交互，
禁止直接 import creative_* 内部实现。

修改前置条件:
- 读取 creative_quality_gate / creative_task_status_facade 等 manifest
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field
from enum import Enum


class CreativeTaskStatus(str, Enum):
    DRAFT = "draft"
    IN_PROGRESS = "in_progress"
    QUALITY_CHECK = "quality_check"
    SUBMITTED = "submitted"
    COMPLETED = "completed"
    FAILED = "failed"


class CreativeQualityGateResult(BaseModel):
    """质量门结果"""
    passed: bool
    gate_id: str = ""
    score: float = 0.0
    details: dict = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)


class CreativeTaskInfo(BaseModel):
    """创意任务信息"""
    task_id: str
    project_id: str = ""
    status: CreativeTaskStatus = CreativeTaskStatus.DRAFT
    title: str = ""
    metadata: dict = Field(default_factory=dict)


@runtime_checkable
class CreativeProtocol(Protocol):
    """创意模块协议 — 外部调用者只通过此接口操作创意域"""

    def check_quality(
        self, task_id: str, task_data: dict
    ) -> CreativeQualityGateResult: ...

    async def get_task_status(self, task_id: str) -> CreativeTaskInfo: ...

    async def submit_task(self, task_id: str) -> bool: ...
