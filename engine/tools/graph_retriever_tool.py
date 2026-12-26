"""graph_retriever_tool.py — 双级检索工具（2026-11-17 P1：后端迁移至问谱 hybrid）

原双级检索器（PG→JSON→空图兜底 + chunk_index 假索引）已退役；
本工具现为问谱混合检索（图谱关键词 + legacy 向量 → RRF）的标准工具包装，
供 ToolRegistry 统一注册和 king_console dispatch 调度。

用法:
    from tools.graph_retriever_tool import graph_retrieve
    result = graph_retrieve(query="用户认证模块", top_k=5)
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_BASE = Path(__file__).resolve().parent.parent
if str(_BASE) not in sys.path:
    sys.path.insert(0, str(_BASE))


def graph_retrieve(
    query: str,
    top_k: int = 5,
    mode: str = "fusion",
) -> dict[str, Any]:
    """问谱双级检索工具。

    Args:
        query: 检索关键词
        top_k: 返回 top-k 条结果，默认 5
        mode: 检索模式 — "fusion"（图谱+向量 RRF 融合，默认）/
                      "entity_only"（仅图谱关键词匹配）/
                      "chunk_only"（仅向量语义相似度）

    Returns:
        dict: {ok, mode, count, results, ...}
    """
    try:
        from scripts.search.kg_wenpu.builtin import hybrid
    except Exception as e:
        return {"ok": False, "error": f"问谱 hybrid 不可用: {e}"}

    try:
        if mode == "entity_only":
            results = hybrid._graph_keyword_search(query, top_k=top_k)
            return {"ok": True, "mode": "entity_only", "count": len(results), "results": results}
        if mode == "chunk_only":
            results = hybrid.vector_search_domains(query, top_k=top_k)
            return {"ok": True, "mode": "chunk_only", "count": len(results), "results": results}
        out = hybrid.hybrid_search(query, top_k=top_k)
        return {"ok": True, "mode": "fusion", **out}
    except Exception as e:
        return {"ok": False, "error": f"检索异常: {e}"}