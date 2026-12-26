"""
事件系统配置

集中管理事件系统的所有配置项。
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class EventConfig:
    """
    事件系统配置
    
    可通过环境变量覆盖默认值。
    """
    
    # === 存储配置 ===
    storage_path: str = field(default_factory=lambda: os.getenv(
        "EVENTS_STORAGE_PATH", 
        str(Path(__file__).parent.parent / "data" / "events_data")
    ))
    
    # === 日志配置 ===
    log_path: str = field(default_factory=lambda: os.getenv(
        "EVENTS_LOG_PATH",
        str(Path(__file__).parent.parent / "logs")
    ))
    log_max_bytes: int = field(default_factory=lambda: int(os.getenv(
        "EVENTS_LOG_MAX_BYTES",
        str(10 * 1024 * 1024)  # 10MB
    )))
    log_backup_count: int = field(default_factory=lambda: int(os.getenv(
        "EVENTS_LOG_BACKUP_COUNT",
        "10"
    )))
    log_level: str = field(default_factory=lambda: os.getenv(
        "EVENTS_LOG_LEVEL",
        "INFO"
    ))
    
    # === 缓冲配置 ===
    buffer_size: int = field(default_factory=lambda: int(os.getenv(
        "EVENTS_BUFFER_SIZE",
        "100"  # 缓冲区大小，达到后自动刷新
    )))
    flush_interval: float = field(default_factory=lambda: float(os.getenv(
        "EVENTS_FLUSH_INTERVAL",
        "1.0"  # 刷新间隔（秒）
    )))
    
    # === 归档配置 ===
    archive_after_days: int = field(default_factory=lambda: int(os.getenv(
        "EVENTS_ARCHIVE_AFTER_DAYS",
        "30"  # 30天后归档
    )))
    compress_archive: bool = field(default_factory=lambda: os.getenv(
        "EVENTS_COMPRESS_ARCHIVE",
        "true"
    ).lower() == "true")
    
    # === 实时流配置 ===
    stream_enabled: bool = field(default_factory=lambda: os.getenv(
        "EVENTS_STREAM_ENABLED",
        "true"
    ).lower() == "true")
    stream_buffer_size: int = field(default_factory=lambda: int(os.getenv(
        "EVENTS_STREAM_BUFFER_SIZE",
        "1000"  # 实时流缓冲区大小
    )))
    
    # === 来源信息 ===
    default_source: str = field(default_factory=lambda: os.getenv(
        "EVENTS_DEFAULT_SOURCE",
        "onetake_vace"
    ))
    source_version: str = field(default_factory=lambda: os.getenv(
        "EVENTS_SOURCE_VERSION",
        "1.0.0"
    ))
    
    def __post_init__(self):
        """确保目录存在"""
        Path(self.storage_path).mkdir(parents=True, exist_ok=True)
        Path(self.log_path).mkdir(parents=True, exist_ok=True)


@dataclass
class LogWriterConfig:
    """
    日志写入器配置
    """
    log_path: str
    max_bytes: int = 10 * 1024 * 1024  # 10MB
    backup_count: int = 10
    log_level: str = "INFO"
    
    # 是否分离错误日志
    separate_error_log: bool = True
    
    # 日志格式
    format: str = (
        "%(asctime)s [%(levelname)8s] [%(name)s] "
        "%(message)s"
    )
    
    # 日期格式
    date_format: str = "%Y-%m-%d %H:%M:%S"


# 全局默认配置
_default_config: Optional[EventConfig] = None


def get_default_config() -> EventConfig:
    """获取默认配置（单例）"""
    global _default_config
    if _default_config is None:
        _default_config = EventConfig()
    return _default_config


def set_default_config(config: EventConfig):
    """设置默认配置"""
    global _default_config
    _default_config = config
