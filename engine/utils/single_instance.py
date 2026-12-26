"""
跨平台单实例文件锁（Windows + *nix）。

契约（见 .cursor/rules/port-keepalive-sop.mdc §P4_LAUNCHER_LOCK）:
- 持锁进程正常退出 → 锁文件自动释放
- 持锁进程异常崩溃 → OS 在 fd 关闭时释放锁；stale pid 由下轮 startup cleanup 清理
- 第二个实例抢不到锁 → 拿到当前持锁 PID，交给 UI 层决定弹窗/退出

用法::

    from utils.single_instance import acquire_named_lock
    lock = acquire_named_lock("onetake-launcher")
    if not lock.acquired:
        sys.exit(f"另一 launcher 已在跑 (PID {lock.owner_pid})")
    # 持有 lock 对象直到进程退出即可，GC 会释放
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

if sys.platform == "win32":
    import msvcrt  # type: ignore
else:
    import fcntl  # type: ignore


def _lock_root() -> Path:
    override = os.getenv("SIQQIS_RUNTIME_DATA_PATH", "").strip()
    if override:
        p = Path(override)
    else:
        p = Path(__file__).resolve().parent.parent / "data" / "runtime_health"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class NamedLock:
    """文件锁句柄。保留实例直到需要释放为止。"""

    name: str
    path: Path
    acquired: bool
    owner_pid: Optional[int]
    _fh: Optional[object] = None

    def release(self) -> None:
        if not self.acquired or self._fh is None:
            return
        try:
            if sys.platform == "win32":
                try:
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
                except OSError:
                    pass
            else:
                try:
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)  # type: ignore[attr-defined]
                except OSError:
                    pass
        finally:
            try:
                self._fh.close()  # type: ignore[union-attr]
            except Exception:
                pass
            try:
                if self.path.exists():
                    self.path.unlink()
            except OSError:
                pass
            self.acquired = False

    def __del__(self) -> None:  # noqa: D401
        try:
            self.release()
        except Exception:
            pass


def _read_owner_pid(path: Path) -> Optional[int]:
    try:
        raw = (path.read_text(encoding="utf-8") or "").strip()
        return int(raw) if raw else None
    except Exception:
        return None


def acquire_named_lock(name: str) -> NamedLock:
    """尝试独占 name 对应的文件锁。非阻塞。

    成功 → NamedLock.acquired=True ∧ 文件写当前 PID
    失败 → NamedLock.acquired=False ∧ owner_pid=其他 launcher 的 PID（best-effort）
    """
    safe_name = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in name.strip() or "unnamed")
    path = _lock_root() / f"{safe_name}.lock"

    try:
        fh = open(path, "a+", encoding="utf-8")
    except OSError as exc:
        return NamedLock(name=name, path=path, acquired=False, owner_pid=None, _fh=None)  # type: ignore[arg-type]

    try:
        if sys.platform == "win32":
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
            except OSError:
                fh.close()
                return NamedLock(name=name, path=path, acquired=False, owner_pid=_read_owner_pid(path), _fh=None)
        else:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined]
            except OSError:
                fh.close()
                return NamedLock(name=name, path=path, acquired=False, owner_pid=_read_owner_pid(path), _fh=None)

        try:
            fh.seek(0)
            fh.truncate()
            fh.write(str(os.getpid()))
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        except OSError:
            pass

        return NamedLock(name=name, path=path, acquired=True, owner_pid=os.getpid(), _fh=fh)
    except Exception:
        try:
            fh.close()
        except Exception:
            pass
        return NamedLock(name=name, path=path, acquired=False, owner_pid=_read_owner_pid(path), _fh=None)


__all__ = ("NamedLock", "acquire_named_lock")
