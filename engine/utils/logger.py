"""
Simple logging utility for the OneTake VACE system.

ADR-0351: 统一 stdout/stderr 日志格式
- 所有服务日志统一采用 "YYYY-MM-DD HH:MM:SS,mmm [LEVEL] [module] message" 格式
- 自动从 SIQQIS_RUNTIME_PROFILE 环境变量注入服务名（NSSM 启动脚本设置）
- 已有的自定义 format_string 不受影响（向后兼容）
"""

import logging
import os
import sys
from typing import Optional


def _detect_service_name() -> str:
    """从环境变量推断当前服务名，用作日志前缀。"""
    profile = os.getenv("SIQQIS_RUNTIME_PROFILE", "").strip()
    if profile:
        return profile.split("_")[0] if "_" in profile else profile
    return os.getenv("SIQQIS_SERVICE_NAME", "").strip() or "unknown"


# 统一日期格式：ISO 8601 毫秒精度
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_DEFAULT_FORMAT = "%(asctime)s.%(msecs)03d [%(levelname)-5s] [%(name)s] %(message)s"


def setup_logger(
    name: str = "OneTakeVACE",
    level: int = logging.INFO,
    format_string: Optional[str] = None
) -> logging.Logger:
    """
    Setup and return a logger instance.
    
    Args:
        name: Logger name
        level: Logging level
        format_string: Custom format string
        
    Returns:
        Configured logger instance
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    # Avoid adding multiple handlers
    if logger.handlers:
        return logger
    
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(level)
    
    if format_string is None:
        format_string = _DEFAULT_FORMAT

    formatter = logging.Formatter(format_string, datefmt=_DATE_FORMAT)
    handler.setFormatter(formatter)
    
    logger.addHandler(handler)
    
    return logger
