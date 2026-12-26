"""
SCHEMA-T1: 统一消息 Envelope Schema。
所有智能体间通信使用此格式：
  MessageEnvelope(sender, target, payload_type, payload, ...)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AgentId(str, Enum):
    """智能体标识枚举。"""
    DAZHI = "dazhi"
    TOWER = "tower"
    DIRECTOR = "director"
    PLUMBER = "plumber"
    KING_EVOLUTION = "king_evolution"
    BROADCAST = "broadcast"  # 广播给所有智能体


class PayloadType(str, Enum):
    """消息载荷类型枚举。"""
    TASK_DISPATCH = "task_dispatch"           # 派单
    REPAIR_TICKET = "repair_ticket"           # 修单
    ALERT = "alert"                           # 告警
    STATUS_UPDATE = "status_update"           # 状态更新
    CHAT_MESSAGE = "chat_message"             # 聊天消息
    EVOLUTION_NOTIFY = "evolution_notify"     # 进化通知


# ============================================================
# SCHEMA-T2: payload_type 子模型
# ============================================================

class TaskDispatchPayload(BaseModel):
    """派单载荷。"""
    task_id: str
    execution_id: str = ""
    pipeline_id: str = ""
    step: str = ""
    action: str = ""
    priority: str = "normal"
    description: str = ""


class RepairTicketPayload(BaseModel):
    """修单载荷。"""
    ticket_id: str = ""
    execution_id: str = ""
    task_id: str = ""
    summary: str = ""
    dispatched_by: str = "dazhi"
    status: str = "open"


class AlertPayload(BaseModel):
    """告警载荷。"""
    level: str = "info"  # info | warning | error | critical
    summary: str = ""
    detail: str = ""
    source: str = ""


class StatusUpdatePayload(BaseModel):
    """状态更新载荷。"""
    execution_id: str = ""
    task_id: str = ""
    old_status: str = ""
    new_status: str = ""
    reason: str = ""


class ChatMessagePayload(BaseModel):
    """聊天消息载荷。"""
    message: str = ""
    session_id: str = ""
    intent: str = ""


class EvolutionNotifyPayload(BaseModel):
    """进化通知载荷。"""
    evolution_type: str = ""  # suggest | apply | rollback
    patch_id: str = ""
    description: str = ""
    auto_apply_level: str = "L0"


# ============================================================
# 主 Envelope
# ============================================================

class MessageEnvelope(BaseModel):
    """统一消息信封。所有智能体间通信的标准格式。"""
    message_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: str = Field(default="")
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    version: str = "1.0"
    sender: AgentId
    target: AgentId
    payload_type: PayloadType
    payload: Dict[str, Any] = Field(default_factory=dict)
    context: Dict[str, Any] = Field(default_factory=dict)
    retry_count: int = 0
    idempotency_key: str = Field(default_factory=lambda: str(uuid.uuid4()))


def create_envelope(
    sender: AgentId | str,
    target: AgentId | str,
    payload_type: PayloadType | str,
    payload: Dict[str, Any] | None = None,
    trace_id: str = "",
    context: Dict[str, Any] | None = None,
) -> MessageEnvelope:
    """工厂函数：自动生成 message_id/timestamp/idempotency_key。"""
    if isinstance(sender, str):
        sender = AgentId(sender)
    if isinstance(target, str):
        target = AgentId(target)
    if isinstance(payload_type, str):
        payload_type = PayloadType(payload_type)

    return MessageEnvelope(
        sender=sender,
        target=target,
        payload_type=payload_type,
        payload=payload or {},
        trace_id=trace_id or str(uuid.uuid4()),
        context=context or {},
    )


# 载荷类型到子模型的映射（用于校验）
PAYLOAD_TYPE_MODELS = {
    PayloadType.TASK_DISPATCH: TaskDispatchPayload,
    PayloadType.REPAIR_TICKET: RepairTicketPayload,
    PayloadType.ALERT: AlertPayload,
    PayloadType.STATUS_UPDATE: StatusUpdatePayload,
    PayloadType.CHAT_MESSAGE: ChatMessagePayload,
    PayloadType.EVOLUTION_NOTIFY: EvolutionNotifyPayload,
}


def validate_payload(envelope: MessageEnvelope) -> bool:
    """校验 envelope.payload 是否符合对应 payload_type 的子模型。"""
    model = PAYLOAD_TYPE_MODELS.get(envelope.payload_type)
    if model is None:
        return True  # 未知类型不做校验
    try:
        model(**envelope.payload)
        return True
    except Exception:
        return False
