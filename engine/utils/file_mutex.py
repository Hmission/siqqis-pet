"""跨平台最小文件互斥锁（纯标准库，零第三方依赖）。

目的：根治 PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 C9 / C9b 假稳子型——
并发 writer 在毫秒级对同一快照文件的 race-overwrite。

设计决策：
- **不引 filelock/portalocker**：治理链脚本的依赖越少越稳；仓内已有 msvcrt/fcntl 就够用
- **轮询式等待**（poll-interval 默认 50ms）：简单、超时可控；治理检查频率 ≤ 每分钟数次，无性能压力
- **独立锁文件**：不对 target 文件本身 open，避免锁持有期间阻塞 reader（reader 只要能读就行）
- **Windows 语义**：`msvcrt.locking(fd, LK_NBLCK, 1)` 锁 1 字节即足以全互斥（原子性）
- **Unix 语义**：`fcntl.flock(fd, LOCK_EX | LOCK_NB)` 建议性锁（BSD 系）

**重要部署约束**：
- **锁文件必须位于本地磁盘**，不能放 NAS / SMB 网络盘。
  Windows 的 `msvcrt.locking()` 在 SMB redirector 上语义不保证（可能被忽略），
  Linux fcntl.flock 在 NFS 上也同样有名声问题。同一台 host 多 python 进程的互斥只需要本地锁文件。
- 跨 host（多机并发写同一 NAS 文件）场景需要分布式锁（Redis / DB），本模块不解决

使用：
    from utils.file_mutex import file_mutex

    try:
        with file_mutex(Path("data/governance/latest_check.json.lock"), timeout=5.0):
            target.write_text(payload, encoding="utf-8")
    except FileMutexTimeout:
        # 做降级处理（记录告警 / 放弃本次写 / 写 sidecar）
        ...

参考：SESSION_TECH_DEBT_LEDGER_WIN_0AED8CDE §11.7（第七班任务单）
"""
from __future__ import annotations

import logging
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

__all__ = ["file_mutex", "FileMutexTimeout", "STALE_LOCK_TTL", "STALE_LOCK_MIN_AGE"]

# 僵尸锁判定阈值：持锁进程已死（通过 PID 验证）时，锁最低存活秒数才触发清理。
# 取值 5s 消除 PID 读取→存活性检查→unlink 间的 TOCTOU 竞态窗口；
# 超过此值的死 PID 锁 100% 是僵尸（NSSM 重启远快于 PID 复用）
STALE_LOCK_MIN_AGE = 5
# 无 PID 的旧格式锁（v1 兼容）回退到纯 mtime 判定阈值
STALE_LOCK_TTL = 300  # 5min

# ADR-0225: 文件互斥锁默认超时，可通过 FILE_MUTEX_DEFAULT_TIMEOUT 环境变量覆盖
# 原默认 5s，在 NAS 高并发/心跳风暴场景下可能不足，提升到 10s
_DEFAULT_TIMEOUT = float(os.getenv("FILE_MUTEX_DEFAULT_TIMEOUT", "10.0") or "10.0")


def _pid_alive(pid: int) -> bool:
    """检查进程是否存活（跨平台）。"""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            SYNCHRONIZE = 0x00100000
            PROCESS_QUERY_INFORMATION = 0x0400
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_INFORMATION | SYNCHRONIZE, False, pid
            )
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        else:
            os.kill(pid, 0)
            return True
    except (OSError, ProcessLookupError):
        return False


def _read_lock_pid(lp: Path) -> int | None:
    """从锁文件读取 PID（第1字节为 NUL 分隔符，之后为 PID 十进制文本）。"""
    try:
        raw = lp.read_bytes()
        # 跳过 NUL 填充字节，找第一个数字
        content = raw.lstrip(b"\x00")
        pid_str = content.split(b"\x00")[0].decode("ascii", errors="ignore").strip()
        if pid_str.isdigit():
            return int(pid_str)
    except (OSError, ValueError):
        pass
    return None


class FileMutexTimeout(TimeoutError):
    """锁等待超时——已持有者未在 timeout 内释放。"""

    def __init__(self, lock_path: Path, timeout: float):
        super().__init__(f"file_mutex timeout {timeout}s on {lock_path}")
        self.lock_path = lock_path
        self.timeout = timeout


if sys.platform == "win32":
    import msvcrt

    def _try_acquire(fd: int) -> bool:
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _release(fd: int) -> None:
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass

else:
    import fcntl

    def _try_acquire(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _release(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


@contextmanager
def file_mutex(
    lock_path: Path | str,
    timeout: float = _DEFAULT_TIMEOUT,
    poll_interval: float = 0.05,
) -> Iterator[None]:
    """阻塞式获取文件互斥锁；超时抛 FileMutexTimeout。

    Args:
        lock_path: 锁文件路径（建议 target + ".lock"）；父目录会自动创建
        timeout: 最长等待秒数
        poll_interval: 未拿到锁时的轮询间隔秒
    """
    lp = Path(lock_path)
    lp.parent.mkdir(parents=True, exist_ok=True)

    # 僵尸锁自清理 + 重试：最多 2 次尝试（清理→获取→超时→再清理→再获取）
    for attempt in (1, 2):
        # ── 僵尸锁自清理 ──
        #   有 PID → 死进程 + age > STALE_LOCK_MIN_AGE(5s) → 100% 僵尸，清理
        #   无 PID（v1 旧格式）→ 回退到纯 mtime，age > STALE_LOCK_TTL(300s) → 清理
        if lp.exists():
            try:
                lock_age = time.time() - os.path.getmtime(str(lp))
                pid = _read_lock_pid(lp)
                if pid is not None:
                    if lock_age > STALE_LOCK_MIN_AGE and not _pid_alive(pid):
                        logger.warning(
                            "[file_mutex] 检测到僵尸锁 (PID=%d 已死, age=%.1fs)，尝试清理: %s",
                            pid, lock_age, str(lp),
                        )
                        try:
                            os.unlink(str(lp))
                        except OSError as exc:
                            # unlink 失败 = 文件仍被占用（Windows 不允许删除打开中的文件）。
                            # 必须如实留痕，禁止把"没删掉"叙述成"已清理"。
                            logger.warning(
                                "[file_mutex] 僵尸锁清理失败（文件仍被占用，保留锁文件）: %s (%s)",
                                str(lp), type(exc).__name__,
                            )
                    elif lock_age > STALE_LOCK_MIN_AGE:
                        logger.debug(
                            "[file_mutex] 锁持有者存活 (PID=%d, age=%.1fs): %s",
                            pid, lock_age, str(lp),
                        )
                elif lock_age > STALE_LOCK_TTL:
                    # ADR-0351：正常释放后锁内容清空、文件保留。空锁是**设计态**，
                    # 直接复用即可，既不是僵尸锁也不该 unlink（会引入 inode 竞态）。
                    logger.debug(
                        "[file_mutex] 空锁已空闲 %.1fs（ADR-0351 设计态），直接复用: %s",
                        lock_age, str(lp),
                    )
            except OSError:
                pass

        # Windows 上 msvcrt.locking 要求对非空字节加锁
        fd = os.open(str(lp), os.O_CREAT | os.O_RDWR, 0o644)
        try:
            try:
                # ADR-0350: 始终 truncate + 重写当前 PID，不再依赖 st_size==0 判断。
                # 旧逻辑只在文件为空时写 PID，导致非空锁文件永久残留旧 PID →
                # 旧进程死后被反复误判为僵尸锁 → 日志刷屏。
                os.ftruncate(fd, 0)
                os.lseek(fd, 0, os.SEEK_SET)
                os.write(fd, b"\x00" + str(os.getpid()).encode() + b"\x00")
                os.fsync(fd)
                os.lseek(fd, 0, os.SEEK_SET)
            except OSError:
                pass

            deadline = time.monotonic() + timeout
            acquired = False
            while True:
                if _try_acquire(fd):
                    acquired = True
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(poll_interval)

            if acquired:
                try:
                    yield
                    return  # 成功 → 退出重试循环
                finally:
                    _release(fd)
                    # ADR-0351: 释放后清空锁内容（不删文件，避免 inode 竞态）。
                    # 正常退出 → 空锁残留 → 下个进程无 PID 直接复用，不再误报僵尸锁；
                    # 崩溃退出 → 死 PID 残留 → 下个进程按 PID 存活检测清理（真异常才告警）。
                    try:
                        os.ftruncate(fd, 0)
                        os.fsync(fd)
                    except OSError:
                        pass
            # 未获取 → 关闭 fd，进入下一次重试（清理 + 再获取）
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    # 两次尝试均失败
    raise FileMutexTimeout(lp, timeout)
