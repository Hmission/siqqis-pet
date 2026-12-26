"""原子 JSON/bytes 写入公共模块 —— 第十班 §15.2 立项。

**背景**：
    截至第九班，项目内三处写关键 JSON 文件都做了"锁 + 原子写"保护，但策略分两派：
    1. `scripts/governance/governance_health_check.py` + `database/bridges/governance_bridge.py`:
       `file_mutex + os.open(O_BINARY) + os.write + os.fsync`（就地覆盖 + 字节级 verify）
    2. `scripts/agent/session_mind_snapshot.py`:
       `file_mutex + tmp.write_text + os.replace`（tmp 文件 + 原子 rename）

    两种模式各有场景：
    - inplace_binary：写完立刻 readback verify 的场景（C9b race 检测）、不需要"reader 永不见半写"的场景
    - tmp_replace：reader 对"半写态"敏感的场景（snapshot、索引）；但 tmp 的默认 text-mode 有 Windows `\r\n` 风险

    **本模块**统一接口，让 caller 按语义选策略，避免三处各自维护（L14-03 红利 +
    L13-01 防"封堵只封一路 = 没封"）。

**刻意不做的事**：
    1. 不强制 callers 迁移 —— 只是提供选项。已稳定的 caller 可以按自己节奏切换
    2. 不隐藏 file_mutex —— mutex 是独立的正交能力，可 opt-out；公共函数也支持无锁写
    3. 不做 readback verify —— verify 是 caller 关注点（选择什么时机读、错误怎么处理）

**⚠ Pitfall：mutex 与 readback verify 的边界**（L15-01 · 第十班血泪经验）:

    本模块的 `mutex_lock_path` 参数**默认 None 是刻意的**。
    如果 caller 需要做 "write + readback verify" 的原子语义周期（例如
    governance_health_check 的 C9b race 探测），**必须自己外包 file_mutex
    覆盖 write 与 verify 两步**，不能依赖公共模块内置 mutex —— 因为公共模块
    在函数返回时释放锁，caller 的 readback 会被排除在锁外，产生真 race：

        ❌ anti-example（会 race）::

            meta = atomic_write_bytes(path, payload,
                                       mutex_lock_path=lock)  # 函数内释锁
            # ↓ 这里锁已释放
            actual = hashlib.sha1(path.read_bytes()).hexdigest()  # <- 读到别人的字节
            verified = actual == hashlib.sha1(payload).hexdigest()

        ✅ correct pattern（caller 显式外包锁）::

            from utils.file_mutex import file_mutex, FileMutexTimeout
            try:
                with file_mutex(lock, timeout=5.0):
                    atomic_write_bytes(path, payload,
                                        mutex_lock_path=None,  # caller 已持锁
                                        strategy="inplace_binary")
                    actual = hashlib.sha1(path.read_bytes()).hexdigest()  # 还在锁内
                    verified = actual == hashlib.sha1(payload).hexdigest()
            except FileMutexTimeout:
                # 降级告警 ...

    **背后的元原则**（L15-01）：**锁的粒度是 caller 的语义契约，不是底层
    实现细节**。公共模块提供便利而非强制；复杂 use-case 需要显式表达。

    反之，纯写入（例如 session_mind_snapshot 这种不做 readback 的场景）可以
    放心用内置 mutex ——write 一步的原子性由 `os.replace` / `file_mutex` 本身保证。

**用法**：
    >>> from utils.atomic_json_write import atomic_write_json, atomic_write_bytes
    >>>
    >>> # governance-style: 就地二进制写 + 自带锁
    >>> meta = atomic_write_json(
    ...     Path("data/governance/latest_check.json"),
    ...     {"score": 91},
    ...     mutex_lock_path=PROJECT_ROOT / ".locks" / "latest_check.lock",
    ...     lock_timeout=5.0,
    ...     strategy="inplace_binary",
    ...     fsync=True,
    ... )
    >>> meta["sha1"]        # 写入字节的 sha1
    'abc123...'
    >>> meta["locked"]      # 是否成功拿到锁
    True
    >>>
    >>> # snapshot-style: tmp + rename + 自带锁
    >>> meta = atomic_write_json(
    ...     Path("data/subconscious/snapshot.json"),
    ...     snapshot_dict,
    ...     mutex_lock_path=PROJECT_ROOT / ".locks" / "snapshot.lock",
    ...     strategy="tmp_replace",
    ... )

见 PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 v1.7 与 SESSION_TECH_DEBT_LEDGER §15.2。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Literal, Optional

__all__ = [
    "atomic_write_bytes",
    "atomic_write_json",
    "AtomicWriteError",
]

AtomicStrategy = Literal["inplace_binary", "tmp_replace"]


class AtomicWriteError(RuntimeError):
    """原子写不可恢复错误（锁超时不属于此类 —— 锁超时通过 metadata.locked=False 返回）。"""


def _sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _write_inplace_binary(path: Path, payload: bytes, fsync: bool) -> None:
    """os.open(O_BINARY) + os.write + 可选 fsync。不做 tmp 中转，写完即覆盖原文件。

    Windows 上 O_BINARY 绕过 text-mode 的 `\\n → \\r\\n` 翻译；POSIX 上 O_BINARY=0 无效果。
    """
    bin_flag = getattr(os, "O_BINARY", 0)
    fh = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | bin_flag, 0o644)
    try:
        os.write(fh, payload)
        if fsync:
            try:
                os.fsync(fh)
            except OSError:
                # 某些 SMB share / tmpfs 不支持 fsync；close 时仍会隐式 flush
                pass
    finally:
        os.close(fh)


def _write_tmp_replace(path: Path, payload: bytes, fsync: bool) -> None:
    """tmp 文件 + os.replace 原子改名（Windows 与 POSIX 均保证原子）。

    tmp 文件名用 pid+tid+uuid 避免多 writer 共用同一 tmp（Windows WinError 32 风险）。
    tmp 也走 O_BINARY，避免 text-mode newline 漂移。
    """
    token = f".tmp.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}"
    tmp_path = path.with_suffix(path.suffix + token)
    try:
        _write_inplace_binary(tmp_path, payload, fsync=fsync)
        os.replace(str(tmp_path), str(path))
    except Exception:
        # 写 tmp 失败或 replace 失败时，尽量清理 tmp
        try:
            tmp_path.unlink(missing_ok=True)  # type: ignore[arg-type]
        except Exception:
            pass
        raise


def atomic_write_bytes(
    path: Path | str,
    payload: bytes,
    *,
    mutex_lock_path: Optional[Path | str] = None,
    lock_timeout: float = 5.0,
    strategy: AtomicStrategy = "inplace_binary",
    fsync: bool = True,
) -> dict[str, Any]:
    """原子写字节流到 path；返回元数据字典。

    Args:
        path: 目标文件路径
        payload: 字节内容（caller 负责 encoding）
        mutex_lock_path: 锁文件路径（**必须在本地磁盘**，不能放 SMB 网络盘 —— 见 file_mutex 文档）；
                         None = 不加锁（当 caller 已经在外层持锁 / 单进程场景）
        lock_timeout: 锁获取超时（秒）；超时返回 metadata.locked=False 且不写
        strategy: "inplace_binary" 或 "tmp_replace"
        fsync: 是否在 close/replace 前调用 os.fsync（SMB 场景建议 True）

    Returns:
        {
            "written": bool,      # 是否实际写入磁盘
            "locked": bool,       # 是否拿到锁（mutex_lock_path 为 None 时永远 True）
            "sha1": str,          # payload 的 sha1（即使 written=False 也返回）
            "bytes": int,         # payload 长度
            "strategy": str,
            "path": str,
        }

    Raises:
        AtomicWriteError: 写入过程中发生不可恢复错误
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    sha = _sha1(payload)
    meta: dict[str, Any] = {
        "written": False,
        "locked": True,
        "sha1": sha,
        "bytes": len(payload),
        "strategy": strategy,
        "path": str(p),
    }

    def _do_write() -> None:
        if strategy == "inplace_binary":
            _write_inplace_binary(p, payload, fsync=fsync)
        elif strategy == "tmp_replace":
            _write_tmp_replace(p, payload, fsync=fsync)
        else:
            raise AtomicWriteError(f"unknown strategy: {strategy!r}")
        meta["written"] = True

    if mutex_lock_path is None:
        try:
            _do_write()
        except Exception as exc:
            raise AtomicWriteError(f"write failed: {exc}") from exc
        return meta

    # 带 mutex 保护
    from utils.file_mutex import file_mutex, FileMutexTimeout
    lp = Path(mutex_lock_path)
    lp.parent.mkdir(parents=True, exist_ok=True)
    try:
        with file_mutex(lp, timeout=lock_timeout):
            try:
                _do_write()
            except Exception as exc:
                raise AtomicWriteError(f"write failed (lock held): {exc}") from exc
    except FileMutexTimeout:
        meta["locked"] = False
    return meta


def atomic_write_json(
    path: Path | str,
    data: Any,
    *,
    indent: int = 2,
    ensure_ascii: bool = False,
    default: Any = str,
    **kwargs: Any,
) -> dict[str, Any]:
    """JSON 便利函数 —— 内部 json.dumps 后调 atomic_write_bytes。

    额外参数全部透传给 atomic_write_bytes；kwargs 中可设 mutex_lock_path / strategy 等。

    Returns: 同 atomic_write_bytes（metadata dict）
    """
    payload = json.dumps(data, ensure_ascii=ensure_ascii, indent=indent, default=default).encode("utf-8")
    return atomic_write_bytes(path, payload, **kwargs)
