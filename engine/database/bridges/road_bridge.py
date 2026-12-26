# D-FORMAT:v1
"""Road 域 PostgreSQL 桥：路段 / 巡检 / 检测 / 标注 / PCI历史 / 资金面板。"""

import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)

from .road_bridge_impl import _RoadBridge  # noqa: F401 — re-export 保持向后兼容
