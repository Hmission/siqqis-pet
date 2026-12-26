"""
文档索引检索 — 封装 scripts/search/project_search.search_docs，供 Tool-Calling。
"""
from __future__ import annotations

from typing import Any, Dict


def search_doc_index(pattern: str, max_lines: int = 40) -> Dict[str, Any]:
    """在 data/doc_index.json 中按关键词匹配 doc_id/title/path 等（brief 行）。"""
    p = (pattern or "").strip()
    if not p:
        return {"ok": False, "error": "pattern 不能为空"}

    cap = max(1, min(int(max_lines or 40), 80))
    try:
        from scripts.search.project_search import search_docs

        lines = search_docs(p, brief=True)
        total = len(lines)
        lines = lines[:cap]
        return {
            "ok": True,
            "pattern": p,
            "total_lines": total,
            "lines": lines,
            "hint": "用 read_file 打开 path 列路径可读全文；索引需 build_all_indexes.py --only doc 更新",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


