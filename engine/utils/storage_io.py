"""
存储读写与轻量统计工具。

修改前置条件:
- 仅用于文件面存储，不处理数据库连接与 SQL 事务。

修改约束:
- 原子写只覆盖单文件，不在这里做目录级事务承诺。
- 大目录统计必须流式遍历，禁止一次性读入完整文件列表。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Iterable


def iter_storage_files(path: Path) -> Iterable[Path]:
    if path.is_file():
        yield path
        return
    if not path.exists() or not path.is_dir():
        return
    for child in path.rglob("*"):
        if child.is_file():
            yield child


def compute_storage_size(path: Path) -> int:
    return sum(item.stat().st_size for item in iter_storage_files(path))


def compute_storage_file_count(path: Path) -> int:
    return sum(1 for _ in iter_storage_files(path))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.tmp")
    with tmp_path.open("w", encoding=encoding) as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    tmp_path.replace(path)


def atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.tmp")
    with tmp_path.open("wb") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    tmp_path.replace(path)


def atomic_write_json(
    path: Path,
    payload: Any,
    *,
    ensure_ascii: bool = False,
    indent: int = 2,
    default: Any | None = None,
) -> None:
    atomic_write_text(
        path,
        json.dumps(payload, ensure_ascii=ensure_ascii, indent=indent, default=default),
        encoding="utf-8",
    )
