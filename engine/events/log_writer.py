"""
日志文件写入器

支持：
- 日志轮转（按大小）
- 错误日志分离
- 结构化日志格式
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional
import threading

from events.models import Event, EventLevel
from events.config import LogWriterConfig


class LogWriter:
    """
    日志文件写入器
    
    将事件写入日志文件，支持：
    - 按大小轮转 (RotatingFileHandler)
    - 错误日志分离
    - 结构化格式
    
    文件结构:
        logs/
        ├── app.log           # 应用日志（当前）
        ├── app.log.1         # 轮转日志
        ├── app.log.2
        ├── ...
        └── error.log         # 错误日志（独立）
    
    Example:
        writer = LogWriter(LogWriterConfig(log_path="logs"))
        writer.write(event)
    """
    
    def __init__(self, config: LogWriterConfig):
        """
        初始化日志写入器
        
        Args:
            config: 日志配置
        """
        self.config = config
        self.log_path = Path(config.log_path)
        self.log_path.mkdir(parents=True, exist_ok=True)
        
        self._lock = threading.Lock()
        
        # 设置应用日志处理器
        self._app_handler = self._create_handler(
            self.log_path / "app.log",
            config.max_bytes,
            config.backup_count
        )
        
        # 设置错误日志处理器（如果启用分离）
        self._error_handler: Optional[RotatingFileHandler] = None
        if config.separate_error_log:
            self._error_handler = self._create_handler(
                self.log_path / "error.log",
                config.max_bytes,
                config.backup_count
            )
        
        # 设置访问日志处理器
        self._access_handler = self._create_handler(
            self.log_path / "access.log",
            config.max_bytes,
            config.backup_count
        )
        
        # 统计
        self._stats = {
            "total_written": 0,
            "error_written": 0,
            "access_written": 0,
        }
    
    def _create_handler(
        self,
        file_path: Path,
        max_bytes: int,
        backup_count: int
    ) -> RotatingFileHandler:
        """创建轮转日志处理器"""
        handler = RotatingFileHandler(
            file_path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8"
        )
        formatter = logging.Formatter(
            self.config.format,
            datefmt=self.config.date_format
        )
        handler.setFormatter(formatter)
        return handler
    
    def write(self, event: Event):
        """
        写入事件到日志文件
        
        - 所有事件写入 app.log
        - 错误事件额外写入 error.log
        - API 调用事件写入 access.log
        """
        log_line = event.to_log_line()
        
        with self._lock:
            # 写入应用日志
            self._write_to_handler(self._app_handler, event, log_line)
            self._stats["total_written"] += 1
            
            # 错误事件额外写入错误日志
            if self._error_handler and event.is_error:
                self._write_to_handler(self._error_handler, event, log_line)
                self._stats["error_written"] += 1
            
            # API 调用事件写入访问日志
            if event.category == "api":
                self._write_to_handler(self._access_handler, event, log_line)
                self._stats["access_written"] += 1
    
    def _write_to_handler(
        self,
        handler: RotatingFileHandler,
        event: Event,
        log_line: str
    ):
        """写入到指定处理器"""
        # 创建临时日志记录
        record = logging.LogRecord(
            name=event.source,
            level=self._event_level_to_log_level(event.level),
            pathname="",
            lineno=0,
            msg=log_line,
            args=(),
            exc_info=None
        )
        handler.emit(record)
    
    def _event_level_to_log_level(self, level: EventLevel) -> int:
        """将事件级别转换为日志级别"""
        mapping = {
            EventLevel.DEBUG: logging.DEBUG,
            EventLevel.INFO: logging.INFO,
            EventLevel.WARN: logging.WARNING,
            EventLevel.ERROR: logging.ERROR,
            EventLevel.CRITICAL: logging.CRITICAL,
        }
        return mapping.get(level, logging.INFO)
    
    def get_stats(self) -> dict:
        """获取统计信息"""
        return {
            **self._stats,
            "log_path": str(self.log_path),
            "app_log_size": self._get_file_size(self.log_path / "app.log"),
            "error_log_size": self._get_file_size(self.log_path / "error.log"),
            "access_log_size": self._get_file_size(self.log_path / "access.log"),
        }
    
    def _get_file_size(self, file_path: Path) -> int:
        """获取文件大小"""
        try:
            return file_path.stat().st_size if file_path.exists() else 0
        except:
            return 0
    
    def close(self):
        """关闭日志写入器"""
        with self._lock:
            if self._app_handler:
                self._app_handler.close()
            if self._error_handler:
                self._error_handler.close()
            if self._access_handler:
                self._access_handler.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class PythonLoggingBridge:
    """
    Python 标准日志桥接
    
    将 Python 标准日志系统的输出桥接到事件系统。
    
    Example:
        bridge = PythonLoggingBridge(collector)
        bridge.install()  # 安装到根日志器
    """
    
    def __init__(self, collector):
        """
        初始化桥接器
        
        Args:
            collector: EventCollector 实例
        """
        self.collector = collector
        self._handler: Optional[logging.Handler] = None
    
    def install(self, logger_name: Optional[str] = None, level: int = logging.INFO):
        """
        安装到日志器
        
        Args:
            logger_name: 日志器名称，None 表示根日志器
            level: 最低日志级别
        """
        from events.models import EventType, EventLevel
        
        class EventHandler(logging.Handler):
            def __init__(handler_self, collector):
                super().__init__()
                handler_self.collector = collector
            
            def emit(handler_self, record: logging.LogRecord):
                # 转换日志级别
                level_map = {
                    logging.DEBUG: EventLevel.DEBUG,
                    logging.INFO: EventLevel.INFO,
                    logging.WARNING: EventLevel.WARN,
                    logging.ERROR: EventLevel.ERROR,
                    logging.CRITICAL: EventLevel.CRITICAL,
                }
                event_level = level_map.get(record.levelno, EventLevel.INFO)
                
                # 确定事件类型
                if record.levelno >= logging.ERROR:
                    event_type = EventType.SYSTEM_ERROR
                elif record.levelno >= logging.WARNING:
                    event_type = EventType.SYSTEM_WARN
                else:
                    event_type = EventType.SYSTEM_HEALTH
                
                # 发送事件
                handler_self.collector.emit(
                    event_type=event_type,
                    message=record.getMessage(),
                    level=event_level,
                    source=record.name,
                    data={
                        "logger_name": record.name,
                        "pathname": record.pathname,
                        "lineno": record.lineno,
                        "funcName": record.funcName,
                    }
                )
        
        self._handler = EventHandler(self.collector)
        self._handler.setLevel(level)
        
        logger = logging.getLogger(logger_name)
        logger.addHandler(self._handler)
    
    def uninstall(self, logger_name: Optional[str] = None):
        """卸载桥接器"""
        if self._handler:
            logger = logging.getLogger(logger_name)
            logger.removeHandler(self._handler)
            self._handler = None
