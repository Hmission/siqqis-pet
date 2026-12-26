#!/usr/bin/env python3
"""创意项目 NAS 幂等同步守护 — debounced reconciliation

监听本地热数据目录的变更，在静默期后批量比对并同步到 NAS 冷备。

设计原则:
- Debounce: 写入后等 60s 静默期再比对，避免高频写入风暴
- 差异比对: mtime+size 快筛 → SHA256 精确，幂等操作
- 防轮询风暴: 最小全量扫描间隔 5min，单批次上限 20 文件
- 进程崩溃恢复: pending 队列持久化到 JSON，重启自动续接
- 零外部依赖: 纯 stdlib

用法:
    # 前台运行（调试）
    python scripts/governance/creative_nas_sync_daemon.py

    # 后台运行（生产）
    pythonw scripts/governance/creative_nas_sync_daemon.py &

    # 单次扫描（CI/手动）
    python scripts/governance/creative_nas_sync_daemon.py --once

    # 强制全量比对（忽略 pending 队列）
    python scripts/governance/creative_nas_sync_daemon.py --full

日志输出到 stdout + logs/governance.log
"""

import hashlib
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Set

# ── 路径解析 ──
BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASE_DIR))

from utils.storage_roots import get_creative_projects_hot_root

logger = logging.getLogger("nas_sync")

# ── 配置 ──
_DEBOUNCE_SEC = 60          # 写入后静默等待期
_MIN_SCAN_INTERVAL_SEC = 300  # 全量扫描最小间隔（防轮询风暴）
_BATCH_LIMIT = 20           # 单次比对文件上限
_PENDING_FILE = get_creative_projects_hot_root().parent / ".nas_sync_pending.json"
_LOG_DIR = BASE_DIR / "logs"
_POLL_INTERVAL = 5          # 主循环轮询间隔（秒）


def _get_hot_root() -> Path:
    return get_creative_projects_hot_root()


def _get_nas_root() -> Optional[Path]:
    storage_root = os.getenv("SIQQIS_STORAGE_ROOT", "")
    if not storage_root:
        return None
    return Path(storage_root) / "data" / "creative_projects"


def _setup_logging():
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    fh = logging.FileHandler(_LOG_DIR / "governance.log", encoding="utf-8")
    fh.setFormatter(fmt)
    logger.setLevel(logging.INFO)
    logger.addHandler(sh)
    logger.addHandler(fh)


# ── Pending 队列持久化 ──


def _load_pending() -> Dict[str, float]:
    """加载 pending 队列: {project_id: last_write_timestamp}"""
    if not _PENDING_FILE.exists():
        return {}
    try:
        return json.loads(_PENDING_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save_pending(pending: Dict[str, float]):
    _PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
    _PENDING_FILE.write_text(
        json.dumps(pending, indent=2), encoding="utf-8"
    )


def mark_pending(project_id: str):
    """由 _nas_backup_async 调用，标记文件需要同步验证。"""
    pending = _load_pending()
    pending[project_id] = time.time()
    _save_pending(pending)


# ── 差异比对工具 ──


def _file_signature(path: Path) -> Optional[tuple]:
    """快速签名: (mtime, size)。用于初步筛选。"""
    try:
        st = path.stat()
        return (st.st_mtime, st.st_size)
    except OSError:
        return None


def _file_sha256(path: Path) -> Optional[str]:
    """SHA256 内容哈希。用于精确比对。"""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _needs_sync(hot_path: Path, nas_path: Path) -> bool:
    """幂等判断: hot 文件是否需要同步到 NAS。

    策略:
    1. NAS 不存在 → 需要同步
    2. mtime+size 相同 → 跳过（快速路径）
    3. SHA256 相同 → 跳过（幂等）
    4. SHA256 不同 → 需要同步
    """
    if not nas_path.exists():
        return True
    hot_sig = _file_signature(hot_path)
    nas_sig = _file_signature(nas_path)
    if hot_sig and nas_sig and hot_sig == nas_sig:
        return False  # mtime+size 一致，快速跳过
    hot_hash = _file_sha256(hot_path)
    nas_hash = _file_sha256(nas_path)
    if hot_hash and nas_hash and hot_hash == nas_hash:
        return False  # 内容一致，幂等跳过
    return True


def _sync_file(hot_path: Path, nas_path: Path) -> bool:
    """同步单个文件到 NAS。返回 True=成功。"""
    try:
        nas_path.parent.mkdir(parents=True, exist_ok=True)
        content = hot_path.read_bytes()
        nas_path.write_bytes(content)
        return True
    except OSError as exc:
        logger.warning("NAS sync failed for %s: %s", hot_path.name, exc)
        return False


# ── 核心比对逻辑 ──


def reconcile_pending(force_full: bool = False) -> dict:
    """执行一次 reconciliation pass。

    Returns: {synced: int, skipped: int, errors: int, scanned: int}
    """
    hot_root = _get_hot_root()
    nas_root = _get_nas_root()
    if nas_root is None:
        logger.debug("SIQQIS_STORAGE_ROOT not set, NAS sync disabled")
        return {"synced": 0, "skipped": 0, "errors": 0, "scanned": 0}

    stats = {"synced": 0, "skipped": 0, "errors": 0, "scanned": 0}

    if force_full:
        # 全量扫描: 所有 hot 目录下的 .json 文件
        candidates = list(hot_root.glob("*.json"))
    else:
        # Pending 模式: 只处理队列中的文件
        pending = _load_pending()
        now = time.time()
        candidates = []
        expired_ids = []

        for pid, write_ts in pending.items():
            # Debounce: 只处理写入时间超过静默期的文件
            if now - write_ts < _DEBOUNCE_SEC:
                continue
            hot_path = hot_root / f"{pid}.json"
            if hot_path.exists():
                candidates.append(hot_path)
            expired_ids.append(pid)

        # 清除已过期的 pending（无论同步是否成功，下一轮全量扫描会兜底）
        for pid in expired_ids:
            pending.pop(pid, None)
        _save_pending(pending)

    # 批次上限
    batch = candidates[:_BATCH_LIMIT]
    stats["scanned"] = len(batch)

    for hot_path in batch:
        nas_path = nas_root / hot_path.name
        if _needs_sync(hot_path, nas_path):
            if _sync_file(hot_path, nas_path):
                stats["synced"] += 1
                logger.info("NAS synced: %s", hot_path.name)
            else:
                stats["errors"] += 1
        else:
            stats["skipped"] += 1

    return stats


def reconcile_orphans() -> dict:
    """反向检查: NAS 上存在但本地不存在的文件（不删除，只报告）。"""
    hot_root = _get_hot_root()
    nas_root = _get_nas_root()
    if nas_root is None or not nas_root.exists():
        return {"orphans": 0}

    hot_ids = {f.stem for f in hot_root.glob("*.json")}
    nas_ids = {f.stem for f in nas_root.glob("*.json")}
    orphans = nas_ids - hot_ids
    if orphans:
        logger.info("NAS orphans (local deleted): %s", list(orphans)[:10])
    return {"orphans": len(orphans)}


# ── 守护循环 ──


def daemon_loop():
    """主守护循环: 轮询 pending 队列，debounce 后执行 reconciliation。"""
    logger.info("NAS sync daemon started (debounce=%ds, batch=%d)", _DEBOUNCE_SEC, _BATCH_LIMIT)

    last_full_scan = 0.0

    while True:
        time.sleep(_POLL_INTERVAL)

        # 检查 pending 队列
        pending = _load_pending()
        now = time.time()
        has_mature = any(now - ts >= _DEBOUNCE_SEC for ts in pending.values())

        if has_mature:
            stats = reconcile_pending(force_full=False)
            if stats["synced"] > 0:
                logger.info(
                    "Reconcile: synced=%d skipped=%d errors=%d",
                    stats["synced"], stats["skipped"], stats["errors"]
                )

        # 定期全量扫描（兜底，防漏）
        if now - last_full_scan >= _MIN_SCAN_INTERVAL_SEC:
            stats = reconcile_pending(force_full=True)
            orphans = reconcile_orphans()
            if stats["synced"] > 0 or stats["errors"] > 0:
                logger.info(
                    "Full scan: synced=%d skipped=%d errors=%d orphans=%d",
                    stats["synced"], stats["skipped"], stats["errors"],
                    orphans["orphans"]
                )
            last_full_scan = now


def main():
    import argparse
    parser = argparse.ArgumentParser(description="创意项目 NAS 幂等同步守护")
    parser.add_argument("--once", action="store_true", help="单次全量扫描后退出")
    parser.add_argument("--full", action="store_true", help="强制全量比对")
    args = parser.parse_args()

    _setup_logging()

    if args.once or args.full:
        stats = reconcile_pending(force_full=True)
        orphans = reconcile_orphans()
        print(json.dumps({**stats, **orphans}, indent=2))
    else:
        daemon_loop()


if __name__ == "__main__":
    main()
