"""
workflow_graph_tool.py — WorkflowGraph 图记忆工具包装

暴露 WorkflowGraph（路由记忆 + 历史检索 + 专工统计）为可调用工具，
用于 ToolRegistry 统一注册和 king_console dispatch 调度。

用法:
    from tools.workflow_graph_tool import workflow_graph_query
    result = workflow_graph_query(action="lookup", query="知识图谱")
    result = workflow_graph_query(action="stats")
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_BASE = Path(__file__).resolve().parent.parent
if str(_BASE) not in sys.path:
    sys.path.insert(0, str(_BASE))


def workflow_graph_query(
    action: str = "stats",
    query: str = "",
    min_similarity: float = 0.3,
    top_k: int = 5,
) -> dict[str, Any]:
    """WorkflowGraph 图记忆路由查询工具。

    Args:
        action: 查询类型
            - "lookup": 按 query 检索历史路由记录
            - "stats":  各专工路由统计
            - "raw":    返回全量图结构
        query:    仅 action="lookup" 时使用，检索关键词
        min_similarity: lookup 时最小文本重叠度，默认 0.3
        top_k:    lookup 返回 top-k 条，默认 5

    Returns:
        dict: {ok, action, ...结果字段}
    """
    try:
        from scripts.agent.workflow_graph import WorkflowGraph
    except ImportError as e:
        return {"ok": False, "error": f"导入 WorkflowGraph 失败: {e}"}

    try:
        wg = WorkflowGraph()
        if action == "lookup":
            if not query:
                return {"ok": False, "error": "lookup 需要 query 参数"}
            hits = wg.lookup(query, min_similarity=min_similarity)
            return {
                "ok": True,
                "action": "lookup",
                "query": query,
                "count": len(hits),
                "results": hits[:top_k],
            }
        elif action == "stats":
            stats = wg.specialist_stats(top_k=10)
            return {"ok": True, "action": "stats", "count": len(stats), "specialists": stats}
        elif action == "raw":
            raw = wg.to_dict()
            nodes = raw.get("nodes", {})
            edges = raw.get("edges", [])
            return {
                "ok": True,
                "action": "raw",
                "nodes_total": len(nodes),
                "edges_total": len(edges),
            }
        else:
            return {"ok": False, "error": f"未知 action: {action}，支持: lookup / stats / raw"}
    except Exception as e:
        return {"ok": False, "error": f"查询异常: {e}"}
