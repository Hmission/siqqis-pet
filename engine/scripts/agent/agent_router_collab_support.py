"""协作/门禁命令 support 模块，承接 agent_router_commands 后半段大体积实现。"""
import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)

# --- ADR-0230 Phase 6: 实现体 → agent_router_collab_support_impl/_body.py (模式A) ---
from scripts.agent.agent_router_collab_support_impl import *  # noqa: F403
