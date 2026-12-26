#!/usr/bin/env python3
"""index_lock.py — Git index 排他锁 (P0 根因修复)

多窗口并发保护：safe_stage.py stage 文件后到 git commit 完成之间，
阻止 git_governance_async.py (PATROL-4) 修改 .git/index。

历史血案（v0.9.1 postmortem H3 假设闭环）：
- 2026-06-09 commit 吞噬：safe_stage 正确 stage 8 文件，但 PATROL-4 并发
  调用 git_governance_async._git_add_files() 覆写了暂存区

锁生命周期：
    safe_stage.py acquire → [staging protected] → pre-commit hook release
    TTL=30s 兜底：safe_stage.py 下次运行时自动清理过期锁

文件位置：data/_governance/index_lock.json

设计约束：
    - 观测不可成为 SPOF：所有操作失败静默
    - Windows 兼容：不用 fcntl/flock，用文件存在性 + JSON 元数据
    - 逃生口：SIQQIS_SKIP_INDEX_LOCK=1 跳过锁检查
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# RCA-004: 锁文件从 NAS (ROOT/data/) 迁移到本地临时目录，消除 SMB 延迟风险
LOCK_PATH = Path(tempfile.gettempdir()) / "siqqis_core_governance" / "index_lock.json"

DEFAULT_TTL_SECONDS = 30


def acquire_index_lock(
    holder: str = "unknown",
    *,
    ttl: int = DEFAULT_TTL_SECONDS,
    force: bool = False,
) -> bool:
    """获取 index 排他锁。

    Args:
        holder: 锁持有者标识（agent_id / session_id）
        ttl: 锁过期时间（秒），默认 30s
        force: 为 True 时自动清理过期锁

    Returns:
        True 获取成功，False 被其他进程持有
    """
    if os.environ.get("SIQQIS_SKIP_INDEX_LOCK"):
        return True

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)

    # 检查现有锁
    if LOCK_PATH.exists():
        if force and is_index_lock_expired():
            release_index_lock(reason="force_acquire_expired")
        elif not force and is_index_lock_expired():
            # 自动清理过期锁（无需 force）
            release_index_lock(reason="auto_cleanup_expired")
        else:
            return False

    payload = {
        "holder": holder,
        "acquired_at": time.time(),
        "ttl": ttl,
        "pid": os.getpid(),
        "ts_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        with open(LOCK_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def release_index_lock(*, reason: str = "normal") -> bool:
    """释放 index 排他锁。"""
    try:
        if LOCK_PATH.exists():
            LOCK_PATH.unlink()
            return True
    except OSError:
        pass
    return False


def is_index_locked() -> bool:
    """检查 index 是否被锁住（未过期）。"""
    if os.environ.get("SIQQIS_SKIP_INDEX_LOCK"):
        return False
    if not LOCK_PATH.exists():
        return False
    return not is_index_lock_expired()


def is_index_lock_expired() -> bool:
    """检查锁文件是否已过期。"""
    try:
        with open(LOCK_PATH, "r", encoding="utf-8") as f:
            payload = json.load(f)
        acquired = float(payload.get("acquired_at", 0))
        ttl = int(payload.get("ttl", DEFAULT_TTL_SECONDS))
        return (time.time() - acquired) > ttl
    except (OSError, json.JSONDecodeError, ValueError):
        return True  # 读不了就当过期，直接清理


def get_lock_info() -> dict:
    """获取锁的诊断信息。"""
    if not LOCK_PATH.exists():
        return {"locked": False}
    try:
        with open(LOCK_PATH, "r", encoding="utf-8") as f:
            payload = json.load(f)
        acquired = float(payload.get("acquired_at", 0))
        ttl = int(payload.get("ttl", DEFAULT_TTL_SECONDS))
        elapsed = time.time() - acquired
        return {
            "locked": elapsed <= ttl,
            "expired": elapsed > ttl,
            "holder": payload.get("holder", "unknown"),
            "acquired_at": payload.get("ts_iso", "unknown"),
            "ttl": ttl,
            "elapsed_seconds": round(elapsed, 1),
            "remaining_seconds": max(0, round(ttl - elapsed, 1)),
            "pid": payload.get("pid", "unknown"),
        }
    except (OSError, json.JSONDecodeError, ValueError):
        return {"locked": False, "error": "unreadable_lock"}
