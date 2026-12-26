"""
事件实时流

支持：
- SSE (Server-Sent Events) 推送
- 事件过滤订阅
- 多订阅者广播
"""

import asyncio
import threading
import queue
from typing import Optional, List, Callable, Set, AsyncIterator
from collections import deque
import logging

from events.models import Event, EventType, EventFilter

logger = logging.getLogger(__name__)


class EventStream:
    """
    事件实时流
    
    将事件广播给所有订阅者。
    支持同步和异步订阅。
    
    Example:
        stream = EventStream()
        
        # 推送事件
        stream.push(event)
        
        # 同步订阅
        for event in stream.subscribe_sync(timeout=1.0):
            print(event)
        
        # 异步订阅
        async for event in stream.subscribe():
            print(event)
    """
    
    def __init__(self, buffer_size: int = 1000):
        """
        初始化事件流
        
        Args:
            buffer_size: 缓冲区大小
        """
        self.buffer_size = buffer_size
        
        # 最近事件缓冲（用于新订阅者获取最近事件）
        self._recent_events: deque = deque(maxlen=100)
        
        # 同步订阅者队列
        self._sync_queues: List[queue.Queue] = []
        self._sync_lock = threading.Lock()
        
        # 异步订阅者队列
        self._async_queues: List[asyncio.Queue] = []
        self._async_lock = asyncio.Lock()
        
        # 订阅者过滤器
        self._filters: dict = {}
        
        # 统计
        self._stats = {
            "total_pushed": 0,
            "total_delivered": 0,
        }
    
    def push(self, event: Event):
        """
        推送事件
        
        将事件广播给所有订阅者。
        """
        # 添加到最近事件缓冲
        self._recent_events.append(event)
        self._stats["total_pushed"] += 1
        
        # 广播给同步订阅者
        with self._sync_lock:
            for q in self._sync_queues:
                try:
                    q.put_nowait(event)
                    self._stats["total_delivered"] += 1
                except queue.Full:
                    # 队列满了，丢弃最旧的事件
                    try:
                        q.get_nowait()
                        q.put_nowait(event)
                    except:
                        pass
        
        # 广播给异步订阅者
        for q in self._async_queues:
            try:
                q.put_nowait(event)
                self._stats["total_delivered"] += 1
            except asyncio.QueueFull:
                # 队列满了，丢弃
                pass
    
    def subscribe_sync(
        self,
        filter: Optional[EventFilter] = None,
        include_recent: bool = False,
        timeout: Optional[float] = None
    ):
        """
        同步订阅事件流
        
        Args:
            filter: 事件过滤器
            include_recent: 是否包含最近事件
            timeout: 获取超时（秒），None 表示永久等待
        
        Yields:
            匹配的事件
        """
        q: queue.Queue = queue.Queue(maxsize=self.buffer_size)
        
        with self._sync_lock:
            self._sync_queues.append(q)
            if filter:
                self._filters[id(q)] = filter
        
        try:
            # 先返回最近事件
            if include_recent:
                for event in list(self._recent_events):
                    if filter is None or filter.matches(event):
                        yield event
            
            # 持续获取新事件
            while True:
                try:
                    event = q.get(timeout=timeout)
                    if filter is None or filter.matches(event):
                        yield event
                except queue.Empty:
                    break
        finally:
            with self._sync_lock:
                if q in self._sync_queues:
                    self._sync_queues.remove(q)
                if id(q) in self._filters:
                    del self._filters[id(q)]
    
    async def subscribe(
        self,
        filter: Optional[EventFilter] = None,
        include_recent: bool = False
    ) -> AsyncIterator[Event]:
        """
        异步订阅事件流
        
        Args:
            filter: 事件过滤器
            include_recent: 是否包含最近事件
        
        Yields:
            匹配的事件
        """
        q: asyncio.Queue = asyncio.Queue(maxsize=self.buffer_size)
        
        async with self._async_lock:
            self._async_queues.append(q)
            if filter:
                self._filters[id(q)] = filter
        
        try:
            # 先返回最近事件
            if include_recent:
                for event in list(self._recent_events):
                    if filter is None or filter.matches(event):
                        yield event
            
            # 持续获取新事件
            while True:
                event = await q.get()
                if filter is None or filter.matches(event):
                    yield event
        finally:
            async with self._async_lock:
                if q in self._async_queues:
                    self._async_queues.remove(q)
                if id(q) in self._filters:
                    del self._filters[id(q)]
    
    def get_recent(self, limit: int = 100) -> List[Event]:
        """获取最近事件"""
        events = list(self._recent_events)
        return events[-limit:] if len(events) > limit else events
    
    def get_stats(self) -> dict:
        """获取统计信息"""
        return {
            **self._stats,
            "sync_subscribers": len(self._sync_queues),
            "async_subscribers": len(self._async_queues),
            "recent_buffer_size": len(self._recent_events),
        }
    
    def clear(self):
        """清空流"""
        self._recent_events.clear()
        with self._sync_lock:
            self._sync_queues.clear()
        self._async_queues.clear()
        self._filters.clear()


# SSE 格式化辅助函数
def format_sse(event: Event, event_name: Optional[str] = None) -> str:
    """
    格式化为 SSE 格式
    
    Args:
        event: 事件对象
        event_name: SSE 事件名称
    
    Returns:
        SSE 格式字符串
    """
    lines = []
    
    if event_name:
        lines.append(f"event: {event_name}")
    
    lines.append(f"id: {event.event_id}")
    lines.append(f"data: {event.to_json()}")
    lines.append("")  # 空行结束
    
    return "\n".join(lines) + "\n"
