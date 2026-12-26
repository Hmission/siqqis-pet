# D-FORMAT:v1
"""
structlog JSON 日志配置。

输出：
  stdout 一行一 JSON，字段固定有：
    ts, level, event, logger, module, line, pid,
    request_id?, tenant_id?, user_id?, trace_id?, span_id?
  其中 request_id/tenant_id/user_id 由 contextvars 注入（auth middleware 设置）。

用法：
  from observability.structlog_config import configure_structlog
  configure_structlog(level="INFO")
"""
from __future__ import annotations

import logging
import os
import sys
from contextvars import ContextVar
from typing import Any, Optional

_request_id: ContextVar[Optional[str]] = ContextVar("onetake_request_id", default=None)


def set_request_id(rid: Optional[str]) -> None:
    _request_id.set(rid)


def get_request_id() -> Optional[str]:
    return _request_id.get()


def _add_context(logger: Any, method_name: str, event_dict: dict) -> dict:
    rid = _request_id.get()
    if rid:
        event_dict.setdefault("request_id", rid)
    try:
        from database.session import get_tenant_context  # type: ignore

        tid = get_tenant_context()
        if tid and tid != "*":
            event_dict.setdefault("tenant_id", tid)
    except Exception:
        pass
    try:
        from opentelemetry import trace

        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        if ctx and ctx.is_valid:
            event_dict.setdefault("trace_id", f"{ctx.trace_id:032x}")
            event_dict.setdefault("span_id", f"{ctx.span_id:016x}")
    except Exception:
        pass
    return event_dict


def configure_structlog(level: str = "INFO") -> bool:
    try:
        import structlog
        from structlog.contextvars import merge_contextvars
    except Exception:
        logging.basicConfig(level=level)
        return False

    logging.basicConfig(
        level=level,
        stream=sys.stdout,
        format="%(message)s",
    )
    structlog.configure(
        processors=[
            merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            _add_context,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
    return True
