"""
SIQQIS_CORE 网关层 — 独立于项目根 api_gateway 的原生实现。

GAP-08: 解耦过渡完成后，此模块完全独立运行。
过渡期保持兼容：优先用 SIQQIS_CORE 原生实现，缺失时降级到项目根 api_gateway。
"""

from .policies import (  # noqa: F401
    RateLimitPolicy,
    AuthPolicy,
    AuditPolicy,
    GatewayPolicy,
    RouteEntry,
    GatewayRegistry,
)

_COMPAT_IMPORTED = False

try:
    from api_gateway.config import get_config_manager as _legacy_get_config_manager  # noqa: F401

    _COMPAT_IMPORTED = True
except ImportError:
    _legacy_get_config_manager = None


def get_config_manager():
    """获取配置管理器，优先 SIQQIS_CORE 原生，降级到 legacy。"""
    if _legacy_get_config_manager:
        return _legacy_get_config_manager()
    raise ImportError("SIQQIS_CORE gateway config manager 尚未实现，legacy api_gateway 不可用")


def is_standalone() -> bool:
    """检查是否完全独立运行（不依赖 legacy api_gateway）。"""
    return not _COMPAT_IMPORTED
