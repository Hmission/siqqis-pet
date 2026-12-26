"""import 路径守卫：清理 sys.path 中的工作树/父仓重复条目，保证项目根优先。
"""
from __future__ import annotations

import sys
from pathlib import Path


def _norm(value: str | Path | None) -> str:
    return str(value or "").replace("\\", "/").rstrip("/").lower()


def sanitize_project_imports(project_root: str | Path) -> str:
    root = Path(project_root).resolve()
    root_text = _norm(root)
    primary_root = root.parent.parent.resolve() if root.parent.name == ".worktrees" else None
    primary_text = _norm(primary_root) if primary_root else ""

    cleaned: list[str] = []
    for entry in sys.path:
        entry_text = _norm(entry)
        if not entry_text:
            cleaned.append(entry)
            continue
        if primary_text and entry_text == primary_text:
            continue
        if entry_text == root_text:
            continue
        cleaned.append(entry)

    sys.path[:] = [str(root), *cleaned]
    return str(root)
