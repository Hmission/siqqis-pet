"""
NAS I/O 防护 — ADR-0207 Phase 3

提供:
  - NASCircuitBreaker: NAS I/O 熔断器（防雪崩级联失败）
  - nas_timeout(): async 超时保护装饰器
  - safe_nas_read(): 带超时+熔断的 NAS 文件读取

熔断器状态机:
  CLOSED (正常) --[连续失败>=threshold]--> OPEN (熔断)
  OPEN --[cooldown 过期]--> HALF_OPEN (试探)
  HALF_OPEN --[成功]--> CLOSED
  HALF_OPEN --[失败]--> OPEN
"""

from __future__ import annotations

import asyncio
import enum
import logging
import threading
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable, Optional, TypeVar

from services.cache_metrics import nas_io_monitor

logger = logging.getLogger(__name__)

T = TypeVar("T")

# ── 默认配置 ──────────────────────────────────────────────────

DEFAULT_TIMEOUT_S = 10.0       # 单次 NAS I/O 超时
DEFAULT_FAILURE_THRESHOLD = 5  # 连续失败次数触发熔断
DEFAULT_COOLDOWN_S = 30.0      # 熔断冷却期
DEFAULT_HALF_OPEN_PROBES = 1   # 半开状态试探次数


class CircuitState(enum.Enum):
    CLOSED = "closed"       # 正常
    OPEN = "open"           # 熔断中
    HALF_OPEN = "half_open"  # 试探恢复


class NASCircuitBreaker:
    """NAS I/O 熔断器。

    用法:
        breaker = NASCircuitBreaker("review_tasks")

        # 同步
        with breaker.guard():
            data = json.load(open(nas_path))

        # 异步
        async with breaker.guard_async():
            data = await aiofiles.open(nas_path).read()
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
    ) -> None:
        self._name = name
        self._failure_threshold = failure_threshold
        self._cooldown_s = cooldown_s
        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = 0.0
        self._half_open_probes = 0

    @property
    def name(self) -> str:
        return self._name

    @property
    def state(self) -> CircuitState:
        with self._lock:
            if self._state == CircuitState.OPEN:
                if time.monotonic() - self._last_failure_time > self._cooldown_s:
                    self._state = CircuitState.HALF_OPEN
                    self._half_open_probes = 0
            return self._state

    @property
    def is_open(self) -> bool:
        return self.state == CircuitState.OPEN

    def _record_success(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._success_count += 1
            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.CLOSED
                logger.info("NAS breaker [%s]: HALF_OPEN → CLOSED (recovered)", self._name)

    def _record_failure(self) -> None:
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.monotonic()
            if self._failure_count >= self._failure_threshold:
                self._state = CircuitState.OPEN
                logger.warning(
                    "NAS breaker [%s]: → OPEN (failures=%d, threshold=%d)",
                    self._name, self._failure_count, self._failure_threshold,
                )

    @asynccontextmanager
    async def guard_async(self, timeout_s: float = DEFAULT_TIMEOUT_S) -> AsyncIterator[None]:
        """异步 NAS I/O 保护上下文。

        - 熔断器打开时立即抛 CircuitBreakerOpenError
        - 超时自动取消
        - 成功/失败自动记录
        """
        if self.is_open:
            nas_io_monitor.record_timeout()
            raise CircuitBreakerOpenError(f"NAS breaker [{self._name}] is OPEN")

        t0 = time.perf_counter()
        try:
            yield
            elapsed_ms = (time.perf_counter() - t0) * 1000
            nas_io_monitor.record_latency(f"breaker_{self._name}", elapsed_ms)
            self._record_success()
        except CircuitBreakerOpenError:
            raise
        except asyncio.TimeoutError:
            nas_io_monitor.record_timeout()
            self._record_failure()
            raise NASTimeoutError(f"NAS I/O timeout ({timeout_s}s) in [{self._name}]")
        except Exception as e:
            nas_io_monitor.record_error()
            self._record_failure()
            raise

    def guard(self, timeout_s: float = DEFAULT_TIMEOUT_S) -> _SyncGuardCtx:
        """同步 NAS I/O 保护上下文。"""
        return _SyncGuardCtx(self, timeout_s)


class _SyncGuardCtx:
    __slots__ = ("_breaker", "_timeout", "_t0")

    def __init__(self, breaker: NASCircuitBreaker, timeout_s: float) -> None:
        self._breaker = breaker
        self._timeout = timeout_s

    def __enter__(self) -> _SyncGuardCtx:
        if self._breaker.is_open:
            nas_io_monitor.record_timeout()
            raise CircuitBreakerOpenError(f"NAS breaker [{self._breaker.name}] is OPEN")
        self._t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        elapsed_ms = (time.perf_counter() - self._t0) * 1000
        nas_io_monitor.record_latency(f"breaker_{self._breaker.name}", elapsed_ms)
        if exc_type is None:
            self._breaker._record_success()
        else:
            nas_io_monitor.record_error()
            self._breaker._record_failure()


# ── 异常类 ────────────────────────────────────────────────────

class NASProtectionError(Exception):
    """NAS 防护基类异常。"""

class CircuitBreakerOpenError(NASProtectionError):
    """熔断器打开，拒绝 I/O。"""

class NASTimeoutError(NASProtectionError):
    """NAS I/O 超时。"""


# ── 全局断路器注册表 ──────────────────────────────────────────

_breakers: dict[str, NASCircuitBreaker] = {}
_breakers_lock = threading.Lock()


def get_breaker(name: str, **kwargs: Any) -> NASCircuitBreaker:
    """获取或创建 NAS 断路器（按 name 单例）。"""
    with _breakers_lock:
        if name not in _breakers:
            _breakers[name] = NASCircuitBreaker(name=name, **kwargs)
        return _breakers[name]


def get_all_breaker_states() -> dict[str, dict[str, Any]]:
    """返回所有断路器状态快照（供运维 API 使用）。"""
    with _breakers_lock:
        return {
            name: {
                "state": b.state.value,
                "failure_count": b._failure_count,
                "success_count": b._success_count,
            }
            for name, b in _breakers.items()
        }


# ── 便捷函数 ──────────────────────────────────────────────────

async def safe_nas_read(
    path: Any,
    breaker_name: str = "default",
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> Optional[str]:
    """带超时+熔断的 NAS 文件读取。

    用法:
        content = await safe_nas_read(nas_path, breaker_name="review_tasks")
        if content is None:
            # 熔断/超时/IOError，使用 fallback
    """
    breaker = get_breaker(breaker_name)
    try:
        async with breaker.guard_async(timeout_s=timeout_s):
            return await asyncio.wait_for(
                asyncio.to_thread(_sync_read_file, str(path)),
                timeout=timeout_s,
            )
    except (NASProtectionError, asyncio.TimeoutError, OSError) as e:
        logger.warning("safe_nas_read(%s) failed: %s", path, e)
        return None


def _sync_read_file(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()
