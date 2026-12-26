"""
NAS spool 回传守护进程 — 后台 worker，30s 周期探活 NAS，按 mtime 升序回传。

设计 SSOT: docs/storage/NAS_ONLY_DATA_SOVEREIGNTY_DESIGN.md §4

运行模式：
- 独立进程：python -m daemon.nas_spool_uploader
- 或由 heartbeat daemon 作为子 daemon 管理

行为：
- 每 30s 探活 NAS（NasStorageBackend.probe）
- NAS 不可达 → 跳过本轮
- NAS 可达 → 按 mtime 升序遍历 nas_spool 下的 .pending_upload.json
  - 回传文件到 NAS
  - 冲突（NAS 已存在同 id）→ 本地归档 .conflicts/
  - 成功 → 删除本地 spool 条目和 pending_marker
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# ── 加入项目根到 sys.path ──────────────────────────────────────────────────
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from utils.nas_storage_backend import NasStorageBackend, StorageUnavailableError
from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix
from utils.storage_roots import get_data_root, get_hot_local_root

logger = logging.getLogger(__name__)

# 默认探活周期（秒）
_DEFAULT_POLL_INTERVAL = 30.0
# 探活最大等待（秒），用于 probe 超时保护
_PROBE_TIMEOUT = 5.0


def _get_nas_backend() -> NasStorageBackend:
    from utils.storage_roots import get_storage_root

    unc = get_storage_root()
    return NasStorageBackend(unc_root=unc)


def _get_spool_dir() -> Path:
    return get_hot_local_root() / "nas_spool"


def _discover_pending_markers(spool_root: Path) -> List[Path]:
    """递归发现 spool 下所有 .pending_upload.json。"""
    markers: List[Path] = []
    if not spool_root.exists():
        return markers
    for p in spool_root.rglob(".pending_upload.json"):
        markers.append(p)
    return sorted(markers, key=lambda p: p.stat().st_mtime)


def _upload_one_entry(
    backend: NasStorageBackend,
    spool_root: Path,
    entry: Dict[str, Any],
    nas_root: Path,
) -> bool:
    """回传一个 spool 条目到 NAS。

    Returns:
        True → 回传成功，可清理本地 spool
        False → 回传失败（冲突或 I/O 错误），不做清理
    """
    rel_path = entry.get("rel_path", "")
    if not rel_path:
        logger.warning("[nas_spool_uploader] 跳过低质条目（缺 rel_path）: %s", entry)
        return True  # 清理掉这条

    spool_path = spool_root / rel_path
    nas_target = nas_root / rel_path

    if not spool_path.exists():
        logger.info("[nas_spool_uploader] spool 文件已不存在（可能已被清理）: %s", spool_path)
        return True  # 清理 pending 标记

    # 检查 NAS 是否已有相同路径
    try:
        if nas_target.exists():
            # 冲突策略：NAS 优先，本地归档
            conflict_dir = spool_root / ".conflicts"
            conflict_dir.mkdir(parents=True, exist_ok=True)
            conflict_path = conflict_dir / rel_path.replace("/", "_")
            shutil.copy2(str(spool_path), str(conflict_path))
            logger.info(
                "[nas_spool_uploader] 冲突归档: %s → %s (NAS 已有同路径, 本地版复制到 .conflicts)",
                spool_path,
                conflict_path,
            )
            # 不删 spool 文件本身，只清理 pending marker 中的这条记录
            return True
    except OSError as e:
        logger.warning("[nas_spool_uploader] NAS 存在性检查失败: %s", e)
        return False

    # 回传到 NAS
    # ADR-0270: 大文件（>10MB）使用流式分块写入，避免 OOM
    _LARGE_FILE_THRESHOLD = 10 * 1024 * 1024  # 10 MB
    try:
        io_type = entry.get("io_type", "text")
        encoding = entry.get("encoding", "utf-8")
        file_size = spool_path.stat().st_size
        
        if io_type == "bytes":
            if file_size > _LARGE_FILE_THRESHOLD:
                # 大文件：流式分块写入 NAS，块大小 1MB
                _CHUNK = 1024 * 1024
                with spool_path.open("rb") as src:
                    # 先用临时文件写入，完成后 rename（原子性）
                    tmp_nas = nas_target.with_suffix(nas_target.suffix + ".tmp_upload")
                    with tmp_nas.open("wb") as dst:
                        while True:
                            chunk = src.read(_CHUNK)
                            if not chunk:
                                break
                            dst.write(chunk)
                    # 原子 rename
                    tmp_nas.replace(nas_target)
                logger.info(
                    "[nas_spool_uploader] 大文件回传成功 (%.1f MB): %s → %s",
                    file_size / (1024 * 1024), spool_path, nas_target,
                )
            else:
                data = spool_path.read_bytes()
                backend.write_bytes(nas_target, data)
                logger.info("[nas_spool_uploader] 回传成功: %s → %s", spool_path, nas_target)
        else:
            data = spool_path.read_text(encoding=encoding or "utf-8")
            backend.write_text(nas_target, data, encoding=encoding or "utf-8")
            logger.info("[nas_spool_uploader] 回传成功: %s → %s", spool_path, nas_target)
    except StorageUnavailableError:
        logger.warning("[nas_spool_uploader] 回传时 NAS 断连，下次重试: %s", nas_target)
        return False
    except OSError as e:
        logger.error("[nas_spool_uploader] 回传 I/O 失败: %s", e)
        return False

    # 清理本地 spool 文件
    try:
        spool_path.unlink()
        # 如果父目录空了，尝试清理（但不递归向上清）
        parent = spool_path.parent
        if parent != spool_root and not any(parent.iterdir()):
            try:
                parent.rmdir()
            except OSError:
                pass
        logger.info("[nas_spool_uploader] 已清理本地 spool: %s", spool_path)
    except OSError as e:
        logger.warning("[nas_spool_uploader] 清理 spool 文件失败: %s", e)

    return True


def _process_pending_marker(
    backend: NasStorageBackend,
    spool_root: Path,
    marker_path: Path,
    nas_root: Path,
) -> bool:
    """处理一个 .pending_upload.json 标记文件。

    Returns:
        True → marker 可整体清理（所有条目均已处理）
        False → 还有条目待下次重试
    """
    try:
        raw = marker_path.read_text(encoding="utf-8")
        if not raw.strip():
            marker_path.unlink()
            return True
        entries: List[Dict[str, Any]] = json.loads(raw)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("[nas_spool_uploader] 读取标记文件失败（清理）: %s — %s", marker_path, e)
        try:
            marker_path.unlink()
        except OSError:
            pass
        return True

    remaining: List[Dict[str, Any]] = []
    all_ok = True
    for entry in entries:
        if not _upload_one_entry(backend, spool_root, entry, nas_root):
            remaining.append(entry)
            all_ok = False

    if remaining:
        # 只清理成功了的条目，失败的留到下次
        try:
            marker_path.write_text(
                json.dumps(remaining, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass
        return False
    else:
        try:
            marker_path.unlink()
            logger.info("[nas_spool_uploader] 已清理全部标记: %s", marker_path)
        except OSError:
            pass
        return True


# ADR-0270: NAS 状态变化检测——从不可达到可达时立即回传，不等下一周期
_nas_was_unreachable: bool = False


def _run_one_cycle() -> int:
    """执行一次完整回传周期。

    ADR-0270: NAS 从不可达到可达时，立即执行回传（不等30s周期），
    减少数据延迟。

    Returns:
        processed_count: 处理（成功+冲突）的条目数
    """
    global _nas_was_unreachable
    
    backend = _get_nas_backend()
    spool_root = _get_spool_dir()
    nas_root = get_data_root()

    if not backend.probe():
        _nas_was_unreachable = True
        logger.debug("[nas_spool_uploader] NAS 不可达，跳过本轮")
        return 0

    # ADR-0270: NAS 刚恢复，立即处理所有积压
    if _nas_was_unreachable:
        _nas_was_unreachable = False
        logger.info(
            "[nas_spool_uploader] NAS 已恢复！立即开始回传积压文件"
        )

    markers = _discover_pending_markers(spool_root)
    if not markers:
        return 0

    processed = 0
    for marker_path in markers:
        _process_pending_marker(backend, spool_root, marker_path, nas_root)
        processed += 1

    return processed


def run_forever(poll_interval: float = _DEFAULT_POLL_INTERVAL) -> None:
    """主循环：每 poll_interval 秒执行一次回传周期。"""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(sys.stderr),
        ],
    )
    logger.info("[nas_spool_uploader] 启动, poll_interval=%.1fs, spool=%s", poll_interval, _get_spool_dir())

    while True:
        try:
            cnt = _run_one_cycle()
            if cnt:
                logger.info("[nas_spool_uploader] 本轮处理 %d 个标记", cnt)
        except Exception as e:
            logger.error("[nas_spool_uploader] 周期处理异常: %s", e, exc_info=True)
        time.sleep(poll_interval)


if __name__ == "__main__":
    from dotenv import load_dotenv

    # 加载 .env（独立进程运行需要 env）
    env_candidates = [".env.development", ".env.production", ".env"]
    for candidate in env_candidates:
        p = _PROJECT_ROOT / candidate
        if p.exists():
            load_dotenv(p)
            break
    run_forever()
