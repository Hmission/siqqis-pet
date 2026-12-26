"""
SIQQIS_CORE-IND-10: API 网关通用策略

SIQQIS_CORE 层定义通用策略（限流/认证/日志），业务层通过 gateway_routes.yaml 定义具体路由。
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class RateLimitPolicy:
    rpm: int = 60
    daily_tokens: int = 1_000_000
    burst: int = 10


@dataclass
class AuthPolicy:
    require_api_key: bool = True
    require_role: Optional[str] = None
    ip_whitelist: List[str] = field(default_factory=list)


@dataclass
class AuditPolicy:
    enabled: bool = True
    log_request_body: bool = False
    log_response_body: bool = False
    retention_days: int = 30


@dataclass
class GatewayPolicy:
    """SIQQIS_CORE 网关通用策略，业务系统可覆盖"""

    rate_limit: RateLimitPolicy = field(default_factory=RateLimitPolicy)
    auth: AuthPolicy = field(default_factory=AuthPolicy)
    audit: AuditPolicy = field(default_factory=AuditPolicy)


@dataclass
class RouteEntry:
    """业务路由条目"""

    path: str
    service_type: str
    provider_id: str
    description: str = ""
    policy_override: Optional[Dict] = None


class GatewayRegistry:
    """路由注册表：业务系统注册自己的端点"""

    def __init__(self):
        self._routes: Dict[str, RouteEntry] = {}
        self._default_policy = GatewayPolicy()

    def register_route(self, route: RouteEntry) -> None:
        self._routes[route.path] = route

    def get_route(self, path: str) -> Optional[RouteEntry]:
        return self._routes.get(path)

    def list_routes(self) -> List[RouteEntry]:
        return list(self._routes.values())

    @property
    def default_policy(self) -> GatewayPolicy:
        return self._default_policy
