"""
Agents module for OneTake VACE system.
Contains all specialized agent implementations.
"""

import logging
logger = logging.getLogger(__name__)

# 自动注册原子节点（逻辑组件）
try:
    from . import register_atomic_nodes
except ImportError as e:
    logger.error(f"Warning: Failed to register atomic nodes: {e}")

# 自动注册预览输出节点
try:
    from . import register_preview_nodes
except ImportError as e:
    logger.error(f"Warning: Failed to register preview nodes: {e}")

# 自动注册事件节点（事件开始、事件结束、输出节点）
try:
    from . import register_event_nodes
    register_event_nodes.register_all_event_nodes()
except ImportError as e:
    logger.error(f"Warning: Failed to register event nodes: {e}")

# 自动注册 API 调用节点（LLM、图像、视频等）
try:
    from . import register_api_nodes
except ImportError as e:
    logger.error(f"Warning: Failed to register API nodes: {e}")

# 自动注册工具/选择节点（视频时长、宽高比、分辨率等）
try:
    from . import register_utility_nodes
except ImportError as e:
    logger.warning(f"Failed to register utility nodes: {e}")

# 自动注册控制节点（data_input/data_output/human_qc 等）
try:
    from . import register_control_nodes
    register_control_nodes.register_all_control_nodes()
except ImportError as e:
    logger.warning(f"Failed to register control nodes: {e}")
