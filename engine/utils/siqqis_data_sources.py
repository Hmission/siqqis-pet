"""硅炁观测面数据源寻址：NAS/本地/热根三层候选路径拼接与去重（含 stat 超时防护）。
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Iterable


def _dedupe_paths(paths: Iterable[Path]) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def hot_data_pick_root() -> Path:
    """观测面寻址用热数据根（单点出口 · 调用方禁自拼）。

    热盘真实布局是 `_hot_data/data/<域>/…`（与 storage_roots.ensure_hot_dir("data/…") 同构）。
    雷区：`get_hot_data_root()` 返回 `_hot_data` 裸根（供 read_hot_file/ensure_hot_dir 相对
    拼接用），直接 joinpath("king_evolution", …) 恒缺一层 `data` → 仅存热根的观测文件全 miss。
    2026-09-05 天体仪四连病灶同族 / 2026-09-21 读侧漏网复查根治。
    """
    from utils.storage_roots import get_hot_data_root

    return get_hot_data_root() / "data"


def candidate_paths(
    data_root: Path,
    local_data_root: Path,
    *rel_parts: str,
    hot_data_root: Path | None = None,
) -> list[Path]:
    """返回候选数据路径列表（NAS + 本地 + 热数据），按 mtime 排序选最新者。
    
    ADR-0165 Tiered Storage v2.0:
    - NAS (data_root): 长期备份/冷数据
    - Local (local_data_root): PROJECT_ROOT/data — 本地副本
    - Hot (_hot_data): 小文件高频读写 SSD 路径
    
    调用方（如 snapshot_core._pick_data）无需改动——新参数是可选的。
    """
    candidates: list[Path] = [
        Path(data_root).joinpath(*rel_parts),
        Path(local_data_root).joinpath(*rel_parts),
    ]
    hot_root = hot_data_root or hot_data_pick_root()
    candidates.append(hot_root.joinpath(*rel_parts))
    return _dedupe_paths(candidates)


def choose_freshest_path(
    data_root: Path,
    local_data_root: Path,
    *rel_parts: str,
    hot_data_root: Path | None = None,
) -> Path:
    candidates = candidate_paths(data_root, local_data_root, *rel_parts, hot_data_root=hot_data_root)
    existing: list[tuple[float, int, Path]] = []
    for path in candidates:
        if not path.exists():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        existing.append((float(stat.st_mtime), int(stat.st_size), path))
    if not existing:
        return candidates[0]
    # Prefer freshest mtime, then larger file size.
    existing.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return existing[0][2]


def path_kind(path: Path, data_root: Path, local_data_root: Path) -> str:
    raw = str(path)
    if raw.startswith(str(local_data_root)):
        return "local_data"
    if raw.startswith(str(data_root)):
        return "data_root"
    return "external"


def source_meta(path: Path, data_root: Path, local_data_root: Path) -> dict[str, Any]:
    exists = path.exists()
    mtime: float | None = None
    size_bytes = 0
    if exists:
        try:
            stat = path.stat()
            mtime = float(stat.st_mtime)
            size_bytes = int(stat.st_size)
        except OSError:
            pass
    age_sec: int | None = None
    if mtime is not None:
        age_sec = max(0, int(time.time() - mtime))
    return {
        "source_path": str(path),
        "source_path_kind": path_kind(path, data_root, local_data_root),
        "source_exists": exists,
        "source_age_sec": age_sec,
        "source_size_bytes": size_bytes,
    }


def freshness_tier(
    age_sec: int | None,
    *,
    fresh_sec: int = 300,
    stale_sec: int = 1800,
    dead_sec: int = 7200,
) -> str:
    if age_sec is None:
        return "unknown"
    if age_sec <= fresh_sec:
        return "fresh"
    if age_sec <= stale_sec:
        return "stale"
    if age_sec <= dead_sec:
        return "dead"
    return "very_dead"
