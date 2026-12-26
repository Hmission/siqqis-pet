# D-FORMAT:v1
"""请求级租户上下文：与 middleware / AuthContext 对齐。"""

from __future__ import annotations

from typing import Optional

from fastapi import Request


def get_tenant_id(request: Request) -> Optional[str]:
    return getattr(request.state, "tenant_id", None)


def get_tenant_role(request: Request) -> Optional[str]:
    return getattr(request.state, "tenant_role", None)


def apply_tenant_state(
    request: Request,
    *,
    tenant_id: Optional[str],
    tenant_role: Optional[str],
) -> None:
    request.state.tenant_id = tenant_id
    request.state.tenant_role = tenant_role
