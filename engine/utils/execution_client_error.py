"""
画布/智能体调试中心 test-execution 等协议：结构化错误体（与前端 executionApiError 对齐）。

修改前置条件:
- 调用方已读 api/workflow_execution_endpoints.py 中 HTTPException 用法
修改约束:
- 保持字段稳定：message, message_code, retryable, category, node_id?, retry_after_ms?
"""

from __future__ import annotations

import asyncio
import errno
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

# 仅将「高概率网络/连接」类 OSError 标为可重试；其余 OSError 走 internal，避免 ENOENT/EACCES 等误标 network。
_NETWORK_OS_ERRNOS = frozenset(
    {
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.ETIMEDOUT,
        errno.ENETUNREACH,
        errno.EHOSTUNREACH,
        errno.ENETDOWN,
        errno.EPIPE,
        errno.ENOTCONN,
        errno.ECONNABORTED,
    }
)
# Windows Winsock 常见：连接被拒绝、超时、网络不可达等（非穷尽，未知 winerror 仍走 internal）
_WIN_NETWORK_WINERRORS = frozenset({10061, 10060, 10051, 10050, 10065, 10013, 10054})


def _os_error_looks_like_network(exc: OSError) -> bool:
    en = getattr(exc, "errno", None)
    if isinstance(en, int) and en in _NETWORK_OS_ERRNOS:
        return True
    we = getattr(exc, "winerror", None)
    return isinstance(we, int) and we in _WIN_NETWORK_WINERRORS


def execution_error_detail(
    *,
    message: str,
    message_code: str = "EXECUTION_FAILED",
    retryable: bool = False,
    category: str = "internal",
    node_id: Optional[str] = None,
    retry_after_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """FastAPI HTTPException(detail=...) 推荐使用本 dict，客户端从 body.detail 读取。"""
    out: Dict[str, Any] = {
        "message": message,
        "message_code": message_code,
        "retryable": retryable,
        "category": category,
    }
    if node_id is not None:
        out["node_id"] = node_id
    if retry_after_ms is not None:
        out["retry_after_ms"] = retry_after_ms
    return out


def classify_test_execution_exception(exc: BaseException) -> Tuple[bool, str, str]:
    """
    返回 (retryable, category, message_code)。
    category: network | upstream | validation | internal
    """
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True, "upstream", "EXECUTION_TIMEOUT"
    if isinstance(exc, (ConnectionError, BrokenPipeError, ConnectionResetError)):
        return True, "network", "EXECUTION_TRANSPORT"
    if isinstance(exc, OSError) and _os_error_looks_like_network(exc):
        return True, "network", "EXECUTION_TRANSPORT"
    if isinstance(exc, OSError):
        return False, "internal", "EXECUTION_FAILED"
    if isinstance(exc, json.JSONDecodeError):
        return False, "validation", "EXECUTION_JSON_PARSE"
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return False, "validation", "EXECUTION_INPUT_INVALID"
    try:
        import httpx

        if isinstance(exc, httpx.HTTPStatusError):
            resp = exc.response
            code = int(resp.status_code) if resp is not None else 0
            retryable = code in (408, 425, 429) or code >= 500
            if code == 429:
                return True, "upstream", "EXECUTION_RATE_LIMIT"
            if code >= 500:
                return retryable, "upstream", "EXECUTION_UPSTREAM_HTTP"
            return False, "validation", "EXECUTION_HTTP_CLIENT_ERROR"
        if isinstance(exc, httpx.TimeoutException):
            return True, "upstream", "EXECUTION_TIMEOUT"
        if isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
            return True, "network", "EXECUTION_TRANSPORT"
    except ImportError:
        pass
    try:
        import requests

        if isinstance(exc, requests.exceptions.Timeout):
            return True, "upstream", "EXECUTION_TIMEOUT"
        if isinstance(exc, requests.exceptions.ConnectionError):
            return True, "network", "EXECUTION_TRANSPORT"
        if isinstance(exc, requests.exceptions.HTTPError):
            resp = getattr(exc, "response", None)
            code = int(resp.status_code) if resp is not None and resp.status_code is not None else 0
            if code == 429:
                return True, "upstream", "EXECUTION_RATE_LIMIT"
            if code >= 500:
                return True, "upstream", "EXECUTION_UPSTREAM_HTTP"
            return False, "validation", "EXECUTION_HTTP_CLIENT_ERROR"
    except ImportError:
        pass
    return False, "internal", "EXECUTION_FAILED"


def http_detail_from_test_execution_failure(exc: BaseException) -> Dict[str, Any]:
    retryable, category, message_code = classify_test_execution_exception(exc)
    message = str(exc).strip() if exc else ""
    if not message:
        message = type(exc).__name__ if exc is not None else "unknown error"
    return execution_error_detail(
        message=message,
        message_code=message_code,
        retryable=retryable,
        category=category,
    )


def build_dispatch_project_extra_for_failure(
    *,
    execution_id: str,
    client_error: Optional[Dict[str, Any]] = None,
    legacy_error: Optional[str] = None,
    execution_time: Optional[float] = None,
) -> Dict[str, Any]:
    """
    供 DispatchStateManager.update_project_status(..., extra=) 合并：与画布 client_error 同口径，
    塔台可据 dispatch_retry_eligible / last_client_error 做程序化重试或展示。
    """
    out: Dict[str, Any] = {}
    if execution_time is not None:
        out["execution_time"] = execution_time
    if client_error is None and legacy_error:
        client_error = execution_error_detail(
            message=str(legacy_error),
            retryable=False,
            category="internal",
            message_code="EXECUTION_FAILED",
        )
    if not client_error:
        return out
    msg = str(client_error.get("message") or legacy_error or "")
    out["error"] = legacy_error or msg
    out["last_failure_at"] = datetime.now(timezone.utc).isoformat()
    out["last_linked_execution_id"] = execution_id or ""
    out["last_client_error"] = client_error
    rb = bool(client_error.get("retryable"))
    out["retryable"] = rb
    out["dispatch_retry_eligible"] = rb
    mc = client_error.get("message_code")
    if mc is not None:
        out["failure_message_code"] = mc
    cat = client_error.get("category")
    if cat is not None:
        out["failure_category"] = cat
    return out
