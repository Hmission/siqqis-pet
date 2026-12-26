"""
SQLite 安全连接工厂 — ADR-0207 Phase 4

解决:
  - 所有 sqlite3.connect() 调用统一启用 WAL 模式（并发读不阻塞）
  - 统一 busy_timeout=5000（5s 写锁等待，避免 SQLITE_BUSY）
  - 统一 check_same_thread=False（FastAPI 异步 executor 安全）

用法:
    from utils.sqlite_safe import safe_connect

    conn = safe_connect(db_path)
    # WAL + busy_timeout 已自动启用
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Optional

logger = logging.getLogger(__name__)

# ── 默认配置 ──────────────────────────────────────────────────

DEFAULT_BUSY_TIMEOUT_MS = 5000  # 5s 写锁等待
DEFAULT_JOURNAL_MODE = "WAL"


def safe_connect(
    db_path: str,
    *,
    journal_mode: str = DEFAULT_JOURNAL_MODE,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    check_same_thread: bool = False,
    row_factory: Optional[type] = None,
) -> sqlite3.Connection:
    """创建安全的 SQLite 连接。

    自动执行:
      1. PRAGMA journal_mode=WAL   — 并发读不阻塞写
      2. PRAGMA busy_timeout=5000  — 5s 写锁等待
      3. check_same_thread=False   — 跨线程安全

    Args:
        db_path: 数据库文件路径
        journal_mode: 日志模式（默认 WAL）
        busy_timeout_ms: 写锁等待超时（ms）
        check_same_thread: 是否限制同线程访问（默认 False）
        row_factory: 行工厂（如 sqlite3.Row）

    Returns:
        sqlite3.Connection
    """
    conn = sqlite3.connect(
        db_path,
        check_same_thread=check_same_thread,
        timeout=busy_timeout_ms / 1000.0,
    )

    # WAL 模式（幂等：已是 WAL 时不重复执行）
    try:
        current = conn.execute("PRAGMA journal_mode").fetchone()
        if current and current[0].upper() != journal_mode.upper():
            conn.execute(f"PRAGMA journal_mode={journal_mode}")
    except Exception as e:
        logger.debug("WAL mode set failed for %s: %s", db_path, e)

    # busy_timeout
    try:
        conn.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
    except Exception as e:
        logger.debug("busy_timeout set failed for %s: %s", db_path, e)

    # row_factory
    if row_factory:
        conn.row_factory = row_factory

    return conn


def patch_existing_connection(conn: sqlite3.Connection) -> sqlite3.Connection:
    """为已存在的连接补丁 WAL + busy_timeout。

    用于渐进式迁移：现有代码先 patch，后续逐步替换为 safe_connect。
    """
    try:
        current = conn.execute("PRAGMA journal_mode").fetchone()
        if current and current[0].upper() != "WAL":
            conn.execute("PRAGMA journal_mode=WAL")
    except Exception:
        pass

    try:
        conn.execute(f"PRAGMA busy_timeout={DEFAULT_BUSY_TIMEOUT_MS}")
    except Exception:
        pass

    return conn
