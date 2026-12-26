"""
PostgreSQL advisory lock — 全局单例卫士。

契约（见 .cursor/rules/port-keepalive-sop.mdc §P3_PG_SINGLETON）:
- 拿到锁 → 持有会话级 advisory lock 直到进程退出 / 连接关闭；OS 自动释放
- 拿不到锁 → 另一实例正在跑，当前进程应记一条 heartbeat{state: preempted} 然后退出
- 无 DATABASE_URL / psycopg2 不可用 → 降级：不加锁（避免 breaking 本地无 PG 的场景）

仅用 pg_try_advisory_lock（非阻塞），不用阻塞式 pg_advisory_lock，避免僵死。
锁键用 64-bit int，由 name 稳定哈希导出。
"""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

_LOCK_NAMESPACE = "onetake:companion"


def _derive_lock_key(name: str) -> int:
    """把字符串名稳定映射到 64-bit signed int（pg_advisory_lock 签名要求）。"""
    raw = f"{_LOCK_NAMESPACE}:{name.strip()}".encode("utf-8")
    digest = hashlib.blake2b(raw, digest_size=8).digest()
    value = int.from_bytes(digest, byteorder="big", signed=False)
    return value & 0x7FFFFFFFFFFFFFFF


@dataclass
class AdvisoryLock:
    name: str
    key: int
    acquired: bool
    reason: str  # acquired | preempted | skipped_no_dsn | skipped_driver | error
    _conn: Optional[object] = None

    def release(self) -> None:
        if not self.acquired or self._conn is None:
            return
        try:
            conn = self._conn
            with conn.cursor() as cur:  # type: ignore[attr-defined]
                cur.execute("SELECT pg_advisory_unlock(%s)", (self.key,))
            conn.commit()  # type: ignore[attr-defined]
        except Exception:
            pass
        try:
            self._conn.close()  # type: ignore[attr-defined]
        except Exception:
            pass
        self.acquired = False

    def __del__(self) -> None:  # noqa: D401
        try:
            self.release()
        except Exception:
            pass


def _resolve_dsn() -> Optional[str]:
    dsn = os.getenv("DATABASE_URL", "").strip()
    return dsn or None


def try_acquire_advisory_lock(name: str, *, auto_bootstrap_env: bool = True) -> AdvisoryLock:
    """非阻塞尝试持锁。

    成功 → AdvisoryLock.acquired=True ∧ reason='acquired'，连接句柄随对象持有
    失败（另一实例在跑）→ acquired=False ∧ reason='preempted'
    降级（无 DSN/驱动）→ acquired=False ∧ reason='skipped_*'，调用方自行决定是否继续
    """
    key = _derive_lock_key(name)

    if auto_bootstrap_env and not os.getenv("DATABASE_URL"):
        try:
            from utils.env_bootstrap import bootstrap as _bootstrap
            _bootstrap(verbose=False)
        except Exception:
            pass

    dsn = _resolve_dsn()
    if not dsn:
        return AdvisoryLock(name=name, key=key, acquired=False, reason="skipped_no_dsn", _conn=None)

    try:
        import psycopg2  # type: ignore
    except Exception:
        return AdvisoryLock(name=name, key=key, acquired=False, reason="skipped_driver", _conn=None)

    conn = None
    try:
        conn = psycopg2.connect(dsn, connect_timeout=5)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (key,))
            row = cur.fetchone()
            got = bool(row and row[0])
    except Exception as exc:
        logger.warning("advisory_lock connection failed for %s: %s", name, exc)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        return AdvisoryLock(name=name, key=key, acquired=False, reason="error", _conn=None)

    if not got:
        try:
            conn.close()
        except Exception:
            pass
        return AdvisoryLock(name=name, key=key, acquired=False, reason="preempted", _conn=None)

    return AdvisoryLock(name=name, key=key, acquired=True, reason="acquired", _conn=conn)


__all__ = ("AdvisoryLock", "try_acquire_advisory_lock")
