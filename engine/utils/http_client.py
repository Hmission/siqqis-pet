"""
标准化 HTTP 客户端 — ADR-0207 Phase 5

解决:
  - 服务间调用超时参数散落各处（httpx.get/post 各自传 timeout=N）
  - 重试逻辑不统一（有的 3 次，有的 0 次，有的无 backoff）
  - Request ID 未自动传播

提供:
  - ServiceHttpClient: 统一超时 + 重试 + Request ID 传播
  - get_service_client(): 获取面向特定服务的客户端实例

默认配置:
  - connect_timeout: 3s
  - read_timeout: 10s
  - retry: 最多 2 次，指数退避 (0.5s, 1s)
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from middleware.request_id import propagation_headers

logger = logging.getLogger(__name__)

# ── 默认配置 ──────────────────────────────────────────────────

DEFAULT_CONNECT_TIMEOUT = 3.0
DEFAULT_READ_TIMEOUT = 10.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_BACKOFF_BASE = 0.5  # 指数退避基数 (秒)


class ServiceHttpClient:
    """面向单个服务的标准化 HTTP 客户端。

    用法:
        client = ServiceHttpClient("lab-server", base_url="http://127.0.0.1:8055")
        data = await client.get("/api/lab/cache-metrics")
    """

    def __init__(
        self,
        service_name: str,
        base_url: str,
        *,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
    ) -> None:
        self._service_name = service_name
        self._base_url = base_url.rstrip("/")
        self._connect_timeout = connect_timeout
        self._read_timeout = read_timeout
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._timeout = httpx.Timeout(
            connect=connect_timeout,
            read=read_timeout,
            write=read_timeout,
            pool=connect_timeout,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict] = None,
        json: Optional[Any] = None,
        headers: Optional[dict] = None,
        retries: Optional[int] = None,
    ) -> httpx.Response:
        """统一请求入口（含重试逻辑）。"""
        max_retries = retries if retries is not None else self._max_retries
        merged_headers = {**propagation_headers(), **(headers or {})}
        url = f"{self._base_url}{path}"

        last_error: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.request(
                        method,
                        url,
                        params=params,
                        json=json,
                        headers=merged_headers,
                    )
                    response.raise_for_status()
                    return response
            except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as e:
                last_error = e
                if attempt < max_retries:
                    delay = self._backoff_base * (2 ** attempt)
                    logger.warning(
                        "ServiceHttpClient [%s] %s %s attempt %d failed: %s, retrying in %.1fs",
                        self._service_name, method, path, attempt + 1, e, delay,
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error(
                        "ServiceHttpClient [%s] %s %s failed after %d attempts: %s",
                        self._service_name, method, path, max_retries + 1, e,
                    )

        raise ServiceRequestError(
            f"[{self._service_name}] {method} {path} failed after {max_retries + 1} attempts",
            cause=last_error,
        )

    async def get(self, path: str, **kwargs: Any) -> Any:
        resp = await self._request("GET", path, **kwargs)
        return resp.json()

    async def post(self, path: str, **kwargs: Any) -> Any:
        resp = await self._request("POST", path, **kwargs)
        return resp.json()

    async def put(self, path: str, **kwargs: Any) -> Any:
        resp = await self._request("PUT", path, **kwargs)
        return resp.json()

    async def delete(self, path: str, **kwargs: Any) -> Any:
        resp = await self._request("DELETE", path, **kwargs)
        return resp.json()

    async def get_raw(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self._request("GET", path, **kwargs)


class ServiceRequestError(Exception):
    """服务间请求失败异常。"""

    def __init__(self, message: str, cause: Optional[Exception] = None) -> None:
        super().__init__(message)
        self.cause = cause


# ── 全局客户端注册表 ──────────────────────────────────────────

_clients: dict[str, ServiceHttpClient] = {}


def get_service_client(
    service_name: str,
    base_url: str,
    **kwargs: Any,
) -> ServiceHttpClient:
    """获取或创建面向特定服务的 HTTP 客户端（单例）。"""
    if service_name not in _clients:
        _clients[service_name] = ServiceHttpClient(service_name, base_url, **kwargs)
    return _clients[service_name]
