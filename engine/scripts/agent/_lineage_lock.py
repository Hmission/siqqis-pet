"""Cross-platform file lock for ``data/king_evolution/lineage.jsonl`` writers.

Multiple agents / daemons / CLI 会同时 append 到 lineage.jsonl · 若无 OS 级
排他锁保护 · 两次 write() 可能穿插 · 产生半行 JSON / 乱序行 · 导致下游
``_read_all`` 丢数据或 JSONDecodeError 静默跳过。

实现取舍:
  - 不新增第三方依赖 (portalocker / filelock 都未声明在 requirements) ·
    走 stdlib · Windows=msvcrt.locking · POSIX=fcntl.flock
  - 采用 sidecar lock 文件 (``<path>.lock``) · 把锁与数据文件解耦 ·
    这样 ``_write_all`` 做全量重写时先 truncate 也不会破坏锁状态
  - 超时默认 3 秒 · 过期抛 ``LineageLockTimeout`` · 永不静默吞
  - 上下文管理器语义:进入=排他锁 · 退出=自动释放(即使异常)

⚠⚠ sidecar lock 文件不是僵尸锁（2026-09-13 灵芝·自愈医师 二波订正）⚠⚠
  - 本模块与 ``utils/file_mutex.py`` 不是一套：file_mutex 会往 lock 里写 PID
    能自动清理死进程僵尸锁；本 sidecar 只用 OS 级 msvcrt.locking / fcntl.flock ·
    **不写 PID · 不基于打开时机自动清理**。
  - lock 文件 0B 且存在 40+h 属正常：OS 锁随持有进程死亡自动释放 · sidecar
    只是历史“有人曾加过锁”的残留 · 不阻塞任何后续写入。
  - 审读时看到 ``lineage.jsonl.lock`` 存在 · 不能当 “僵尸锁” 报 · 归因先跑：
      `python scripts/agent/body_ct_probe.py` 确认 lineage.jsonl 本身仍在写入（mtime 新鲜）。
      若数据文件新鲜 · 那 lock 就是无害 sidecar。
  - 若真需删 sidecar · 直接 `os.remove(lock_path)` 安全（无其他依赖读它），不必
    走 file_mutex 那套“PID 活死检测”链路。

对外 API:
  - ``exclusive_lock(path, timeout=3.0)``  — 通用文件级排他锁
  - ``LineageLockTimeout``                  — 超时异常(继承 OSError)
"""

from __future__ import annotations

import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

LOCK_TIMEOUT_DEFAULT = 3.0
LOCK_RETRY_INTERVAL = 0.02
LOCK_BYTES = 1

_IS_WINDOWS = sys.platform.startswith("win")

if _IS_WINDOWS:
    import msvcrt
else:
    import fcntl  # type: ignore[import-not-found]


class LineageLockTimeout(OSError):
    """超时未拿到锁。调用方应明确感知、不要静默 fallback 成无锁写。"""


def _acquire(fd: int, timeout: float) -> None:
    deadline = time.monotonic() + max(timeout, 0.0)
    last_err: BaseException | None = None
    while True:
        try:
            if _IS_WINDOWS:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, LOCK_BYTES)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except (OSError, BlockingIOError) as e:
            last_err = e
            if time.monotonic() >= deadline:
                raise LineageLockTimeout(f"append lock timeout after {timeout:.2f}s: {e}") from last_err
            time.sleep(LOCK_RETRY_INTERVAL)


def _release(fd: int) -> None:
    try:
        if _IS_WINDOWS:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, LOCK_BYTES)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        # 释放失败一般是 fd 已被关或 lock 状态异常 · 关闭文件即可回收
        pass


def _open_lock_file(lock_path: Path):
    """打开(或创建) sidecar lock 文件。返回 file-like。"""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock_path, "a+b")
    return f


@contextmanager
def exclusive_lock(path: os.PathLike[str] | str, timeout: float = LOCK_TIMEOUT_DEFAULT) -> Iterator[None]:
    """OS 级排他文件锁(advisory)。

    进入 with 块 => 已持锁 · 其他进程/线程的 exclusive_lock(path) 会阻塞 ·
    最多等待 ``timeout`` 秒 · 超时抛 LineageLockTimeout。
    退出 with 块 => 自动释放 + 关闭 fd。

    注: sidecar 策略 — 锁文件是 ``<path>.lock`` · 与目标数据文件解耦 ·
    所以 _write_all 做 truncate/overwrite 也不会破坏锁。
    """
    p = Path(path)
    lock_path = p.with_name(p.name + ".lock")
    lock_file = _open_lock_file(lock_path)
    try:
        # Windows msvcrt.locking 锁定当前 fd 位置起的 N 字节 · 统一到 0
        try:
            lock_file.seek(0)
        except OSError:
            pass
        _acquire(lock_file.fileno(), timeout)
        try:
            yield
        finally:
            try:
                lock_file.seek(0)
            except OSError:
                pass
            _release(lock_file.fileno())
    finally:
        try:
            lock_file.close()
        except OSError:
            pass


__all__ = ["exclusive_lock", "LineageLockTimeout", "LOCK_TIMEOUT_DEFAULT"]
