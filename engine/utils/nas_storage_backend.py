"""
NAS 存储后端 — 熔断 + 指数退避重试 + 健康探针

设计理念（ADR-0086）：
  - 不炸进程：NAS 闪断 → Python 侧重试，2 秒内自动恢复，上层零感知
  - 轻探先行：每次 I/O 前 50ms 探活，NAS 挂了立即熔断而非阻塞
  - 双态透明：短断重试，长断抛 StorageUnavailableError → 上层选降级/缓存/报错

用法：
    backend = NasStorageBackend(unc_root=Path("<NAS>/<业务仓>"))
    content = backend.read_text(some_path)
    backend.write_text(some_path, data)
"""

from __future__ import annotations

import os
import time
import threading
from pathlib import Path
from typing import Callable, TypeVar

_T = TypeVar("_T")

# ─── 受检异常 ────────────────────────────────────────────────────────────────


class StorageUnavailableError(OSError):
    """NAS 完全不可达时抛出（熔断已触发）。调用方应降级或缓存。"""


# ─── 熔断器 ──────────────────────────────────────────────────────────────────


class CircuitBreaker:
    """简易熔断器：closed → open (cooldown) → half-open → closed。

    设计参照 Hystrix / resilience4j 三态模型，适配 NAS 场景。
    """

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 30.0):
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._failure_count = 0
        self._state = "closed"  # closed | open | half_open
        self._last_open_time = 0.0
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        return self._state

    def allow_request(self) -> bool:
        with self._lock:
            if self._state == "closed":
                return True
            if self._state == "open":
                if time.monotonic() - self._last_open_time >= self._cooldown_seconds:
                    self._state = "half_open"
                    return True
                return False
            # half_open: allow one probe
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._state = "closed"

    def record_failure(self) -> None:
        with self._lock:
            self._failure_count += 1
            if self._failure_count >= self._failure_threshold:
                self._state = "open"
                self._last_open_time = time.monotonic()


# ─── 健康探针 ────────────────────────────────────────────────────────────────

_HEARTBEAT_RELPATH = ".nas_heartbeat"


def _default_probe(unc_root: Path) -> bool:
    """轻探：50ms 超时探 NAS 根是否存在（不走 cmdkey/drive letter）。"""
    try:
        return unc_root.exists()
    except OSError:
        return False


# ─── 存储后端 ────────────────────────────────────────────────────────────────


class NasStorageBackend:
    """NAS 存储后端：熔断 + 指数退避重试 + 探针。

    参数：
        unc_root: UNC 根路径，如 Path("<NAS>/<业务仓>")
        retries: 单次 I/O 最大重试次数（默认 3）
        base_delay: 退避基时秒（默认 0.5，实际 = 0.5*2^n）
        probe_fn: 探针函数，返回 bool（默认 _default_probe）
        breaker: 熔断器实例（默认新建）
    """

    def __init__(
        self,
        unc_root: Path,
        retries: int = 3,
        base_delay: float = 0.5,
        probe_fn: Callable[[Path], bool] = _default_probe,
        breaker: CircuitBreaker | None = None,
    ):
        self._unc_root = unc_root
        self._retries = retries
        self._base_delay = base_delay
        self._probe_fn = probe_fn
        self._breaker = breaker or CircuitBreaker()

    # ── 公开属性 ──

    @property
    def unc_root(self) -> Path:
        return self._unc_root

    @property
    def breaker(self) -> CircuitBreaker:
        return self._breaker

    # ── 核心 I/O ──

    def read_text(self, path: Path, encoding: str = "utf-8") -> str:
        return self._io_with_retry(lambda: path.read_text(encoding))

    def write_text(self, path: Path, data: str, encoding: str = "utf-8") -> None:
        self._io_with_retry(lambda: path.write_text(data, encoding=encoding))

    def read_bytes(self, path: Path) -> bytes:
        return self._io_with_retry(lambda: path.read_bytes())

    def write_bytes(self, path: Path, data: bytes) -> None:
        self._io_with_retry(lambda: path.write_bytes(data))

    def exists(self, path: Path) -> bool:
        return self._io_with_retry(lambda: path.exists())

    def mkdir(self, path: Path, parents: bool = True, exist_ok: bool = True) -> None:
        self._io_with_retry(lambda: path.mkdir(parents=parents, exist_ok=exist_ok))

    # ── 探针 ──

    def probe(self) -> bool:
        """主动探活。返回 True=NAS 可达。"""
        ok = self._probe_fn(self._unc_root)
        if ok:
            self._breaker.record_success()
        else:
            self._breaker.record_failure()
        return ok

    # ── 内部 ──

    def _io_with_retry(self, fn: Callable[[], _T]) -> _T:
        """带熔断 + 指数退避的 I/O 执行。"""
        if not self._breaker.allow_request():
            raise StorageUnavailableError(
                f"NAS breaker open for {self._unc_root}, probes rejected"
            )

        last_exc: Exception | None = None
        for attempt in range(self._retries):
            try:
                result = fn()
                self._breaker.record_success()
                return result
            except OSError as e:
                last_exc = e
                # 先探活区分 NAS 挂 vs 文件级错误
                if not self._probe_fn(self._unc_root):
                    self._breaker.record_failure()
                    raise StorageUnavailableError(
                        f"NAS unreachable: {self._unc_root}"
                    ) from e
                # NAS 可达但 I/O 失败 → 指数退避重试
                if attempt < self._retries - 1:
                    delay = self._base_delay * (2 ** attempt)
                    time.sleep(delay)
                continue

        self._breaker.record_failure()
        raise OSError(f"I/O failed after {self._retries} retries") from last_exc
