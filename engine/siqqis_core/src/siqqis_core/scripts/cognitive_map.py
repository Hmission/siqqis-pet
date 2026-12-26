"""Shim: 从 SIQQIS_CORE 包路径访问 cognitive_map"""

import sys
from pathlib import Path

_root = Path(__file__).resolve().parent.parent.parent.parent.parent
sys.path.insert(0, str(_root))
from scripts.agent.cognitive_map import *  # noqa: F401,F403,E402
