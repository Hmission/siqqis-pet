"""
统一事件日志系统

提供系统级别的事件收集、存储和查询功能。
支持：
- 结构化事件记录
- 按日分片存储 (JSONL 格式)
- 日志文件轮转
- 实时事件流 (SSE)
- 聚合查询统计

使用示例:
    from events import get_collector, EventType, EventLevel
    
    collector = get_collector()
    
    # 记录 API 调用
    collector.emit(
        EventType.API_CALL_SUCCESS,
        message="API 调用成功",
        config_id="volcengine_video",
        data={"latency_ms": 1523, "cost_cents": 0.5}
    )
    
    # 使用上下文管理器
    with collector.context(workflow_id="wf_123"):
        collector.emit(EventType.NODE_START, message="节点开始执行")
        # ... 执行逻辑 ...
        collector.emit(EventType.NODE_COMPLETE, message="节点执行完成")
"""

from events.models import Event, EventType, EventLevel
from events.collector import EventCollector, get_collector
from events.store import EventStore
from events.query import EventQueryService

__all__ = [
    # 数据模型
    "Event",
    "EventType", 
    "EventLevel",
    # 核心组件
    "EventCollector",
    "EventStore",
    "EventQueryService",
    # 工厂函数
    "get_collector",
]

__version__ = "1.0.0"
