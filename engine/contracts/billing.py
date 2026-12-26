"""
计费模块契约 (Billing Contract)

定义计费域的标准接口。billing_* 域的外部调用者只通过此契约交互，
禁止直接 import billing_* 内部实现。

修改前置条件:
- 读取 billing_business_gate / quota_enforcer manifest 了解模块职责
修改约束:
- 仅包含数据模型和 Protocol，禁止业务逻辑
"""
from __future__ import annotations
from typing import Protocol, Optional, Any, runtime_checkable
from pydantic import BaseModel, Field


class BillingGateRequest(BaseModel):
    """计费门禁请求"""
    user_id: Optional[str] = None
    tenant_id: Optional[str] = None
    module_id: str
    service_type: str
    dimension: str
    reason: str = ""
    is_system_admin: bool = False


class BillingGateResult(BaseModel):
    """计费门禁结果"""
    ok: bool = True
    tenant_id: Optional[str] = None
    module_id: str = ""
    service_type: str = ""
    dimension: str = ""
    cost_tier: str = "high"
    soft_block_enabled: bool = False
    skipped_reason: Optional[str] = None
    reason: Optional[str] = None


@runtime_checkable
class BillingProtocol(Protocol):
    """计费模块协议 — 外部调用者只通过此接口操作计费域"""

    def gate_call(
        self, request: BillingGateRequest
    ) -> BillingGateResult: ...
