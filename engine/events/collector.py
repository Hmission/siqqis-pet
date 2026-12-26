"""
统一事件收集器

系统级别的事件收集入口，提供：
- 统一的事件发送接口
- 上下文管理（链路追踪）
- 便捷方法（API调用、工作流、任务等）
- 自动集成存储、日志、实时流
"""

import threading
import traceback
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable
import logging

from events.models import Event, EventType, EventLevel
from events.config import EventConfig, LogWriterConfig, get_default_config
from events.store import EventStore
from events.log_writer import LogWriter
from events.stream import EventStream

logger = logging.getLogger(__name__)


class EventCollector:
    """
    统一事件收集器
    
    系统中所有事件都通过此收集器发送。
    
    特性:
    - 统一入口：所有模块通过同一接口发送事件
    - 上下文管理：自动注入 workflow_id, task_id 等上下文
    - 链路追踪：correlation_id 贯穿整个请求链路
    - 多目标输出：同时写入存储、日志、实时流
    - 便捷方法：针对常见场景的简化接口
    
    Example:
        collector = get_collector()
        
        # 基本使用
        collector.emit(
            EventType.API_CALL_SUCCESS,
            message="API 调用成功",
            config_id="volcengine_video",
            data={"latency_ms": 1523}
        )
        
        # 使用上下文
        with collector.context(workflow_id="wf_123", task_id="task_456"):
            collector.emit(EventType.NODE_START, message="节点开始执行")
            # ... 业务逻辑 ...
            collector.emit(EventType.NODE_COMPLETE, message="节点执行完成")
        
        # 便捷方法
        collector.api_success(config_id="xxx", latency_ms=1523)
        collector.api_error(config_id="xxx", error="连接超时")
    """
    
    def __init__(self, config: Optional[EventConfig] = None):
        """
        初始化事件收集器
        
        Args:
            config: 事件配置，为空则使用默认配置
        """
        self.config = config or get_default_config()
        
        # 初始化存储
        self.store = EventStore(
            storage_path=self.config.storage_path,
            buffer_size=self.config.buffer_size,
            flush_interval=self.config.flush_interval,
            archive_after_days=self.config.archive_after_days,
            compress_archive=self.config.compress_archive
        )
        
        # 初始化日志写入器
        log_config = LogWriterConfig(
            log_path=self.config.log_path,
            max_bytes=self.config.log_max_bytes,
            backup_count=self.config.log_backup_count,
            log_level=self.config.log_level
        )
        self.log_writer = LogWriter(log_config)
        
        # 初始化实时流
        self.stream = EventStream(
            buffer_size=self.config.stream_buffer_size
        ) if self.config.stream_enabled else None
        
        # 线程本地上下文
        self._context = threading.local()
        
        # 事件处理钩子
        self._hooks: List[Callable[[Event], None]] = []
        try:
            from events.classifier import classify_and_route
            self.add_hook(classify_and_route)
        except Exception as e:
            logger.debug("Event classifier hook not registered: %s", e)

        # 统计
        self._stats = {
            "total_emitted": 0,
            "by_type": {},
            "by_level": {},
        }
        self._stats_lock = threading.Lock()
    
    # === 上下文管理 ===
    
    def set_context(self, **kwargs):
        """
        设置当前线程的上下文信息
        
        Example:
            collector.set_context(workflow_id="wf_123", user_id="user_456")
        """
        for key, value in kwargs.items():
            setattr(self._context, key, value)
    
    def get_context(self, key: str, default=None):
        """获取上下文值"""
        return getattr(self._context, key, default)
    
    def clear_context(self):
        """清除当前线程的上下文"""
        self._context = threading.local()
    
    @contextmanager
    def context(self, **kwargs):
        """
        上下文管理器
        
        在代码块内自动设置上下文，退出时恢复原值。
        
        Example:
            with collector.context(workflow_id="wf_123"):
                collector.emit(...)  # 自动包含 workflow_id
        """
        # 保存旧值
        old_values = {}
        for key in kwargs:
            old_values[key] = getattr(self._context, key, None)
        
        # 设置新值
        self.set_context(**kwargs)
        
        try:
            yield
        finally:
            # 恢复旧值
            for key, value in old_values.items():
                if value is None:
                    # 删除属性
                    try:
                        delattr(self._context, key)
                    except AttributeError:
                        pass
                else:
                    setattr(self._context, key, value)
    
    # === 核心发送方法 ===
    
    def emit(
        self,
        event_type: EventType,
        message: str,
        level: EventLevel = EventLevel.INFO,
        data: Optional[Dict[str, Any]] = None,
        duration_ms: Optional[float] = None,
        tags: Optional[List[str]] = None,
        **kwargs
    ) -> Event:
        """
        发送事件
        
        Args:
            event_type: 事件类型
            message: 可读消息
            level: 事件级别
            data: 事件详细数据
            duration_ms: 耗时（毫秒）
            tags: 标签
            **kwargs: 覆盖上下文字段（workflow_id, task_id, config_id 等）
        
        Returns:
            创建的事件对象
        """
        # 创建事件
        event = self._create_event(
            event_type=event_type,
            message=message,
            level=level,
            data=data or {},
            duration_ms=duration_ms,
            tags=tags or [],
            **kwargs
        )
        
        # 写入存储
        self.store.write(event)
        
        # 写入日志
        if level in [EventLevel.WARN, EventLevel.ERROR, EventLevel.CRITICAL]:
            self.log_writer.write(event)
        elif self.config.log_level.upper() == "DEBUG":
            self.log_writer.write(event)
        elif level == EventLevel.INFO:
            self.log_writer.write(event)
        
        # 推送实时流
        if self.stream:
            self.stream.push(event)
        
        # 调用钩子
        for hook in self._hooks:
            try:
                hook(event)
            except Exception as e:
                logger.error(f"Event hook error: {e}")
        
        # 更新统计
        self._update_stats(event)
        
        return event
    
    def _create_event(
        self,
        event_type: EventType,
        message: str,
        level: EventLevel,
        data: Dict[str, Any],
        duration_ms: Optional[float],
        tags: List[str],
        **kwargs
    ) -> Event:
        """创建事件对象"""
        # 从上下文获取默认值
        context_fields = [
            "correlation_id", "session_id", "user_id", "center",
            "workflow_id", "task_id", "node_id", "config_id", "project_id"
        ]
        
        for field in context_fields:
            if field not in kwargs:
                ctx_value = getattr(self._context, field, None)
                if ctx_value is not None:
                    kwargs[field] = ctx_value
        
        # 添加默认标签
        auto_tags = [event_type.value.split(".")[0]]  # 添加分类标签
        if level in [EventLevel.ERROR, EventLevel.CRITICAL]:
            auto_tags.append("error")
        
        return Event(
            event_type=event_type,
            message=message,
            level=level,
            source=kwargs.pop("source", self.config.default_source),
            source_version=kwargs.pop("source_version", self.config.source_version),
            data=data,
            duration_ms=duration_ms,
            tags=list(set(tags + auto_tags)),
            **kwargs
        )
    
    def _update_stats(self, event: Event):
        """更新统计信息"""
        with self._stats_lock:
            self._stats["total_emitted"] += 1
            
            # 按类型统计
            type_key = event.event_type.value
            self._stats["by_type"][type_key] = self._stats["by_type"].get(type_key, 0) + 1
            
            # 按级别统计
            level_key = event.level.value
            self._stats["by_level"][level_key] = self._stats["by_level"].get(level_key, 0) + 1
    
    # === 便捷方法：API 调用 ===
    
    def api_start(
        self,
        config_id: str,
        provider: str,
        endpoint: str,
        **kwargs
    ) -> Event:
        """记录 API 调用开始"""
        return self.emit(
            EventType.API_CALL_START,
            message=f"API 调用开始: {provider}",
            config_id=config_id,
            data={
                "provider": provider,
                "endpoint": endpoint,
                **kwargs.pop("data", {})
            },
            tags=["api", provider],
            **kwargs
        )
    
    def api_success(
        self,
        config_id: str,
        provider: str = "",
        latency_ms: float = 0,
        status_code: int = 200,
        cost_cents: float = 0,
        tokens: int = 0,
        **kwargs
    ) -> Event:
        """记录 API 调用成功"""
        return self.emit(
            EventType.API_CALL_SUCCESS,
            message=f"API 调用成功: {config_id}",
            config_id=config_id,
            duration_ms=latency_ms,
            data={
                "provider": provider,
                "status_code": status_code,
                "latency_ms": latency_ms,
                "cost_cents": cost_cents,
                "tokens": tokens,
                **kwargs.pop("data", {})
            },
            tags=["api", "success"],
            **kwargs
        )
    
    def api_error(
        self,
        config_id: str,
        error: str,
        provider: str = "",
        status_code: Optional[int] = None,
        latency_ms: float = 0,
        **kwargs
    ) -> Event:
        """记录 API 调用失败"""
        return self.emit(
            EventType.API_CALL_ERROR,
            message=f"API 调用失败: {error}",
            level=EventLevel.ERROR,
            config_id=config_id,
            duration_ms=latency_ms,
            data={
                "provider": provider,
                "error": error,
                "status_code": status_code,
                "latency_ms": latency_ms,
                **kwargs.pop("data", {})
            },
            tags=["api", "error"],
            **kwargs
        )
    
    # === 便捷方法：工作流 ===
    
    def workflow_start(
        self,
        workflow_id: str,
        workflow_name: str = "",
        node_count: int = 0,
        **kwargs
    ) -> Event:
        """记录工作流开始"""
        return self.emit(
            EventType.WORKFLOW_START,
            message=f"工作流开始: {workflow_name or workflow_id}",
            workflow_id=workflow_id,
            data={
                "workflow_name": workflow_name,
                "node_count": node_count,
                **kwargs.pop("data", {})
            },
            tags=["workflow"],
            **kwargs
        )
    
    def workflow_complete(
        self,
        workflow_id: str,
        duration_ms: float = 0,
        success_nodes: int = 0,
        total_nodes: int = 0,
        **kwargs
    ) -> Event:
        """记录工作流完成"""
        return self.emit(
            EventType.WORKFLOW_COMPLETE,
            message=f"工作流完成: {workflow_id}",
            workflow_id=workflow_id,
            duration_ms=duration_ms,
            data={
                "success_nodes": success_nodes,
                "total_nodes": total_nodes,
                "duration_ms": duration_ms,
                **kwargs.pop("data", {})
            },
            tags=["workflow", "complete"],
            **kwargs
        )
    
    def workflow_error(
        self,
        workflow_id: str,
        error: str,
        failed_node: str = "",
        **kwargs
    ) -> Event:
        """记录工作流错误"""
        return self.emit(
            EventType.WORKFLOW_ERROR,
            message=f"工作流错误: {error}",
            level=EventLevel.ERROR,
            workflow_id=workflow_id,
            data={
                "error": error,
                "failed_node": failed_node,
                **kwargs.pop("data", {})
            },
            tags=["workflow", "error"],
            **kwargs
        )
    
    # === 便捷方法：节点执行 ===
    
    def node_start(
        self,
        node_id: str,
        node_name: str = "",
        node_type: str = "",
        **kwargs
    ) -> Event:
        """记录节点执行开始"""
        return self.emit(
            EventType.NODE_START,
            message=f"节点开始: {node_name or node_id}",
            node_id=node_id,
            data={
                "node_name": node_name,
                "node_type": node_type,
                **kwargs.pop("data", {})
            },
            tags=["node"],
            **kwargs
        )
    
    def node_complete(
        self,
        node_id: str,
        duration_ms: float = 0,
        output: Optional[Dict] = None,
        **kwargs
    ) -> Event:
        """记录节点执行完成"""
        return self.emit(
            EventType.NODE_COMPLETE,
            message=f"节点完成: {node_id}",
            node_id=node_id,
            duration_ms=duration_ms,
            data={
                "duration_ms": duration_ms,
                "has_output": output is not None,
                **kwargs.pop("data", {})
            },
            tags=["node", "complete"],
            **kwargs
        )
    
    def node_error(
        self,
        node_id: str,
        error: str,
        **kwargs
    ) -> Event:
        """记录节点执行错误"""
        return self.emit(
            EventType.NODE_ERROR,
            message=f"节点错误: {error}",
            level=EventLevel.ERROR,
            node_id=node_id,
            data={
                "error": error,
                **kwargs.pop("data", {})
            },
            tags=["node", "error"],
            **kwargs
        )
    
    # === 便捷方法：错误记录 ===
    
    def error(
        self,
        message: str,
        exception: Optional[Exception] = None,
        **kwargs
    ) -> Event:
        """
        记录错误事件
        
        Args:
            message: 错误消息
            exception: 异常对象（可选）
            **kwargs: 其他参数
        """
        data = kwargs.pop("data", {})
        
        if exception:
            data["exception"] = {
                "type": type(exception).__name__,
                "message": str(exception),
                "traceback": traceback.format_exc()
            }
        
        return self.emit(
            EventType.SYSTEM_ERROR,
            message=message,
            level=EventLevel.ERROR,
            data=data,
            tags=["error", "system"],
            **kwargs
        )
    
    def critical(
        self,
        message: str,
        exception: Optional[Exception] = None,
        **kwargs
    ) -> Event:
        """记录严重错误事件"""
        data = kwargs.pop("data", {})
        
        if exception:
            data["exception"] = {
                "type": type(exception).__name__,
                "message": str(exception),
                "traceback": traceback.format_exc()
            }
        
        return self.emit(
            EventType.SYSTEM_ERROR,
            message=message,
            level=EventLevel.CRITICAL,
            data=data,
            tags=["critical", "system"],
            **kwargs
        )
    
    # === 便捷方法：成本记录 ===
    
    def cost_record(
        self,
        config_id: str,
        cost_cents: float,
        tokens: int = 0,
        provider: str = "",
        model: str = "",
        **kwargs
    ) -> Event:
        """记录成本"""
        return self.emit(
            EventType.COST_RECORD,
            message=f"成本记录: {cost_cents} cents",
            config_id=config_id,
            data={
                "cost_cents": cost_cents,
                "tokens": tokens,
                "provider": provider,
                "model": model,
                **kwargs.pop("data", {})
            },
            tags=["cost"],
            **kwargs
        )
    
    # === 钩子管理 ===
    
    def add_hook(self, hook: Callable[[Event], None]):
        """添加事件处理钩子"""
        self._hooks.append(hook)
    
    def remove_hook(self, hook: Callable[[Event], None]):
        """移除事件处理钩子"""
        if hook in self._hooks:
            self._hooks.remove(hook)
    
    # === 统计和管理 ===
    
    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        with self._stats_lock:
            return {
                **self._stats,
                "store": self.store.get_stats(),
                "log_writer": self.log_writer.get_stats(),
                "stream": self.stream.get_stats() if self.stream else None,
            }
    
    def flush(self):
        """刷新所有缓冲区"""
        self.store.flush()
    
    def close(self):
        """关闭收集器"""
        self.store.close()
        self.log_writer.close()
        if self.stream:
            self.stream.clear()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# === 全局单例 ===

_collector: Optional[EventCollector] = None
_collector_lock = threading.Lock()


def get_collector(config: Optional[EventConfig] = None) -> EventCollector:
    """
    获取全局事件收集器（单例）
    
    Args:
        config: 事件配置，首次调用时使用
    
    Returns:
        EventCollector 实例
    """
    global _collector
    
    if _collector is None:
        with _collector_lock:
            if _collector is None:
                _collector = EventCollector(config)
    
    return _collector


def reset_collector():
    """重置全局收集器（仅用于测试）"""
    global _collector
    
    with _collector_lock:
        if _collector is not None:
            _collector.close()
            _collector = None
