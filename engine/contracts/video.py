"""
视频模块契约 (Video Contract)

定义视频域的标准接口。video_* 域的外部调用者只通过此契约交互，
禁止直接 import video_* 内部实现。

修改前置条件:
- 读取 video_task_poller / video_task_worker_manager 等 manifest
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field
from enum import Enum


class VideoTaskStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class VideoTaskRequest(BaseModel):
    """视频任务请求"""
    task_id: str
    source_url: str = ""
    params: dict = Field(default_factory=dict)
    callback_url: Optional[str] = None


class VideoTaskResult(BaseModel):
    """视频任务结果"""
    task_id: str
    status: VideoTaskStatus
    output_url: Optional[str] = None
    duration_ms: float = 0
    error: Optional[str] = None
    metadata: dict = Field(default_factory=dict)


@runtime_checkable
class VideoProtocol(Protocol):
    """视频模块协议 — 外部调用者只通过此接口操作视频域"""

    async def submit_task(self, request: VideoTaskRequest) -> VideoTaskResult: ...

    async def poll_status(self, task_id: str) -> VideoTaskResult: ...

    async def cancel_task(self, task_id: str) -> bool: ...
