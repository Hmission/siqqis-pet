"""ADR-0230 P10+12: governance_packet.py -> governance_packet_impl/_body.py (模式A)."""
import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)
from scripts.agent.governance_packet_impl import *  # noqa: F403
