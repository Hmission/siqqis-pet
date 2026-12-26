"""
OBS-LOG-1: 后端结构化日志统一格式。
提供 get_logger(module) 工厂函数，输出 JSON 格式日志到 logs/structured/{module}-{date}.jsonl。
开发环境同时输出人类可读控制台日志。
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


# ---------------------------------------------------------------------------
# 项目根 & 日志目录
# ---------------------------------------------------------------------------
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_LOG_DIR = _PROJECT_ROOT / "logs" / "structured"
_LOG_DIR.mkdir(parents=True, exist_ok=True)

# 环境变量：设为 "production" 则只输出文件日志，不输出控制台
_ENV = os.getenv("SIQQIS_ENV", "development")

# ---------------------------------------------------------------------------
# trace_id 线程上下文
# ---------------------------------------------------------------------------
_trace_ctx: threading.local = threading.local()


def set_trace_id(trace_id: str) -> None:
    """注入当前线程的 trace_id，供日志自动携带。"""
    _trace_ctx.trace_id = trace_id


def get_trace_id() -> str:
    """获取当前线程的 trace_id，未设置时返回空字符串。"""
    return getattr(_trace_ctx, "trace_id", "")


def clear_trace_id() -> None:
    """清除当前线程的 trace_id。"""
    _trace_ctx.trace_id = ""


# ---------------------------------------------------------------------------
# JSON Formatter
# ---------------------------------------------------------------------------
class _JSONFormatter(logging.Formatter):
    """将日志记录格式化为单行 JSON，写入 .jsonl 文件。

    格式:
        {"ts": "ISO8601", "level": "INFO", "module": "gateway",
         "trace_id": "xxx", "msg": "...", "data": {...}}
    """

    def __init__(self, module_name: str) -> None:
        super().__init__()
        self._module_name = module_name

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        entry: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "module": self._module_name,
            "trace_id": get_trace_id(),
            "msg": record.getMessage(),
        }
        # 附加 data 字段（通过 extra={"data": {...}} 传入）
        data = getattr(record, "data", None)
        if data is not None:
            entry["data"] = data
        # 异常信息
        if record.exc_info and record.exc_info[0] is not None:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
# 人类可读 Formatter（开发用控制台）
# ---------------------------------------------------------------------------
class _HumanFormatter(logging.Formatter):
    """控制台友好的格式：时间 | 级别 | 模块 | trace | 消息"""

    _COLORS = {
        "DEBUG": "\033[36m",     # 青
        "INFO": "\033[32m",      # 绿
        "WARNING": "\033[33m",   # 黄
        "ERROR": "\033[31m",     # 红
        "CRITICAL": "\033[35m",  # 紫
    }
    _RESET = "\033[0m"

    def __init__(self, module_name: str) -> None:
        super().__init__()
        self._module_name = module_name

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        color = self._COLORS.get(record.levelname, "")
        reset = self._RESET if color else ""
        trace = get_trace_id()
        trace_part = f" [{trace}]" if trace else ""
        msg = record.getMessage()
        line = f"{ts} {color}{record.levelname:<8}{reset} [{self._module_name}]{trace_part} {msg}"
        if record.exc_info and record.exc_info[0] is not None:
            line += "\n" + self.formatException(record.exc_info)
        return line


# ---------------------------------------------------------------------------
# 日期滚动文件 Handler
# ---------------------------------------------------------------------------
class _DailyFileHandler(logging.Handler):
    """按日期滚动写入 logs/structured/{module}-{date}.jsonl。

    每次 emit 检查日期，日期变化则自动切换文件。
    """

    def __init__(self, module_name: str) -> None:
        super().__init__()
        self._module_name = module_name
        self._current_date: str = ""
        self._stream: Any = None
        self._lock_obj = threading.Lock()

    def _open_stream(self) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        if today != self._current_date:
            if self._stream is not None:
                try:
                    self._stream.close()
                except OSError:
                    pass
            filepath = _LOG_DIR / f"{self._module_name}-{today}.jsonl"
            self._stream = open(filepath, "a", encoding="utf-8")  # noqa: SIM115
            self._current_date = today

    def emit(self, record: logging.LogRecord) -> None:
        try:
            with self._lock_obj:
                self._open_stream()
                msg = self.format(record)
                self._stream.write(msg + "\n")
                self._stream.flush()
        except Exception:  # noqa: BLE001
            self.handleError(record)

    def close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.close()
            except OSError:
                pass
        super().close()


# ---------------------------------------------------------------------------
# 已创建 logger 缓存（避免重复添加 handler）
# ---------------------------------------------------------------------------
_loggers: Dict[str, logging.Logger] = {}
_factory_lock = threading.Lock()


def get_logger(module: str, level: int = logging.INFO) -> logging.Logger:
    """工厂函数：获取指定模块的结构化 Logger。

    - 文件输出：JSON 格式，写入 logs/structured/{module}-{date}.jsonl
    - 控制台输出（开发环境）：人类可读彩色格式
    - 兼容标准 logging.getLogger()，同名 logger 只创建一次

    Args:
        module: 模块名，如 "gateway", "pipeline", "director"
        level: 日志级别，默认 INFO

    Returns:
        配置好的 logging.Logger 实例

    Usage::

        from utils.structured_logger import get_logger, set_trace_id
        logger = get_logger("gateway")
        set_trace_id("req-abc-123")
        logger.info("请求到达", extra={"data": {"path": "/api/run"}})
    """
    with _factory_lock:
        if module in _loggers:
            return _loggers[module]

        logger = logging.getLogger(f"onetake.{module}")
        logger.setLevel(level)
        logger.propagate = False  # 不向上传播，避免重复

        # 1) 文件 handler — JSON 格式
        file_handler = _DailyFileHandler(module)
        file_handler.setFormatter(_JSONFormatter(module))
        file_handler.setLevel(level)
        logger.addHandler(file_handler)

        # 2) 控制台 handler — 仅开发环境
        if _ENV != "production":
            console_handler = logging.StreamHandler(sys.stderr)
            console_handler.setFormatter(_HumanFormatter(module))
            console_handler.setLevel(level)
            logger.addHandler(console_handler)

        _loggers[module] = logger
        return logger
