"""
事件发射器 — EventCollector.emit() 的便捷门面。

video_task_poller 等异步调用方通过 emit_event() 发射事件，
内部委托给 EventCollector（同步）执行实际写入。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from events.collector import get_collector
from events.models import Event, EventLevel, EventType


async def emit_event(
    event_type: EventType,
    message: str = "",
    level: EventLevel = EventLevel.INFO,
    data: Optional[Dict[str, Any]] = None,
    duration_ms: Optional[float] = None,
    tags: Optional[List[str]] = None,
    **kwargs: Any,
) -> Event:
    """异步便捷发射事件，委托给 EventCollector.emit()。

    调用方示例::

        await emit_event(
            event_type=EventType.NODE_PROGRESS,
            message="task polling",
            workflow_id="wf-01",
            data={"progress": 0.5},
        )
    """
    collector = get_collector()
    return collector.emit(
        event_type=event_type,
        message=message,
        level=level,
        data=data,
        duration_ms=duration_ms,
        tags=tags,
        **kwargs,
    )
