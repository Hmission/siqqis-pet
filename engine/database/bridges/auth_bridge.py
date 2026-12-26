# D-FORMAT:v1
"""Auth 域 PostgreSQL 桥：租户 / 用户 / 会话 / refresh / 审计 / 登录限流。"""

# --- ADR-0230 Phase 1: 实现体 → auth_bridge_impl/_parts/ (模式B mixin) ---
import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)

from .auth_bridge_impl import _AuthBridge  # noqa: F401 — re-export 保持向后兼容
