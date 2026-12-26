"""ADR-0230 P10+12: agent_router_command_helpers.py -> agent_router_command_helpers_impl/_body.py (模式A)."""
import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)
from scripts.agent.agent_router_command_helpers_impl import *  # noqa: F403
