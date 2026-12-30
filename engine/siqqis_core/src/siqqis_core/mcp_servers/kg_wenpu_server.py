"""
SIQQIS KG Wenpu MCP Server

将 SIQQIS 洋葱知识图谱暴露为 MCP Tools，供 OpenCode 通过 MCP 协议调用。

MCP Tools:
- kg_query(node, mode) → 知识图谱查询
- kg_impact_analysis(file) → 影响分析
- kg_blast_radius(file, depth) → 爆炸半径
- kg_hotspots() → 热点模块
- wenpu_search(query) → 问谱搜索

启动: python -m siqqis.mcp_servers.kg_wenpu_server
"""
from __future__ import annotations

import json
import sys
import os
import subprocess
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS KG Wenpu",
    instructions="SIQQIS KG Wenpu - 793洋葱知识图谱引擎，提供问谱查询、影响分析、爆炸半径、热点检测",
)

DATA_DIR = PROJECT_ROOT / "data"
KG_FILE = DATA_DIR / "knowledge_graph.json"
CODE_INDEX_FILE = DATA_DIR / "code_index.json"
DOC_INDEX_FILE = DATA_DIR / "doc_index.json"


def _read_json(path: Path, default=None):
    if not path.exists():
        return default or {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _call_script(script_name: str, *args: str) -> str:
    """调用 SIQQIS 脚本并返回 stdout"""
    script_path = PROJECT_ROOT / "scripts" / "search" / script_name
    cmd = [sys.executable, str(script_path)] + list(args)
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, cwd=str(PROJECT_ROOT))
        if result.returncode == 0:
            return result.stdout[:5000]
        return f"Error ({result.returncode}): {result.stderr[:1000]}"
    except subprocess.TimeoutExpired:
        return "Error: script timed out (>30s)"
    except FileNotFoundError:
        return f"Error: script not found: {script_path}"
    except Exception as e:
        return f"Error: {e}"


@mcp.tool()
async def wenpu_search(query: str) -> str:
    """问谱搜索 - SIQQIS 统一代码/文档/知识搜索入口

    Args:
        query: 搜索关键词，支持文件路径、符号名、概念关键词
    """
    kg = _read_json(KG_FILE, {})
    nodes = kg.get("nodes", [])
    edges = kg.get("edges", [])

    results = []
    query_lower = query.lower()

    # 搜索节点
    for node in nodes:
        node_id = node.get("id", "")
        node_label = node.get("label", "")
        node_type = node.get("type", "")
        if (
            query_lower in node_id.lower()
            or query_lower in node_label.lower()
            or query_lower in node_type.lower()
        ):
            results.append(
                {
                    "id": node_id,
                    "label": node_label,
                    "type": node_type,
                    "source": "kg_node",
                }
            )

    # 搜索代码索引
    code_idx = _read_json(CODE_INDEX_FILE, {})
    if isinstance(code_idx, dict):
        for key, val in code_idx.items():
            if query_lower in key.lower():
                results.append(
                    {"id": key, "label": str(val)[:200], "type": "code_index", "source": "code_index"}
                )

    # 尝试调用问谱脚本
    script_result = _call_script("kg_wenpu.py", "--query", query)
    script_ok = not script_result.startswith("Error")

    return json.dumps(
        {
            "query": query,
            "kg_nodes_found": len([r for r in results if r["source"] == "kg_node"]),
            "code_index_found": len([r for r in results if r["source"] == "code_index"]),
            "script_available": script_ok,
            "results": results[:20],
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def kg_impact_analysis(file: str) -> str:
    """KG 影响分析 - 分析文件变更对系统的影响范围

    Args:
        file: 文件路径（相对于项目根目录）
    """
    script_result = _call_script("knowledge_graph_query.py", "--impact", file)

    kg = _read_json(KG_FILE, {})
    nodes = kg.get("nodes", [])
    edges = kg.get("edges", [])

    # 在 KG 中查找相关边
    related = []
    for edge in edges:
        if file in edge.get("from", "") or file in edge.get("to", ""):
            related.append(edge)

    return json.dumps(
        {
            "file": file,
            "direct_dependencies": len(related),
            "related_edges": related[:10],
            "script_output": script_result[:2000] if not script_result.startswith("Error") else None,
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def kg_blast_radius(file: str, depth: int = 2) -> str:
    """KG 爆炸半径 - BFS 遍历依赖图

    Args:
        file: 起始文件路径
        depth: BFS 深度
    """
    script_result = _call_script("knowledge_graph_query.py", "--blast", file, "--depth", str(depth))

    return json.dumps(
        {
            "file": file,
            "depth": depth,
            "script_output": script_result[:3000] if not script_result.startswith("Error") else None,
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def kg_hotspots() -> str:
    """KG 热点检测 - 找出被依赖最多的模块"""
    script_result = _call_script("knowledge_graph_query.py", "--hotspots")

    kg = _read_json(KG_FILE, {})
    nodes = kg.get("nodes", [])
    edges = kg.get("edges", [])

    # 统计入度
    in_degree: dict[str, int] = {}
    for edge in edges:
        to_node = edge.get("to", "")
        in_degree[to_node] = in_degree.get(to_node, 0) + 1

    hotspots = sorted(in_degree.items(), key=lambda x: x[1], reverse=True)[:10]
    hotspot_list = [{"file": h[0], "in_degree": h[1]} for h in hotspots]

    return json.dumps(
        {
            "total_nodes": len(nodes),
            "total_edges": len(edges),
            "hotspots": hotspot_list,
            "script_output": script_result[:2000] if not script_result.startswith("Error") else None,
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def kg_query(node: str, mode: str = "neighbors") -> str:
    """KG 节点查询

    Args:
        node: 节点 ID 或文件路径
        mode: 查询模式 (neighbors / upstream / downstream / full)
    """
    kg = _read_json(KG_FILE, {})
    nodes = kg.get("nodes", [])
    edges = kg.get("edges", [])

    # 查找节点
    matching_nodes = [
        n for n in nodes if node in n.get("id", "") or node in n.get("label", "")
    ]
    if not matching_nodes:
        return json.dumps({"error": f"Node not found: {node}"}, ensure_ascii=False)

    target = matching_nodes[0]
    node_id = target.get("id", "")

    # 查找相关边
    related_edges = []
    for edge in edges:
        if mode == "neighbors":
            if edge.get("from") == node_id or edge.get("to") == node_id:
                related_edges.append(edge)
        elif mode == "upstream":
            if edge.get("to") == node_id:
                related_edges.append(edge)
        elif mode == "downstream":
            if edge.get("from") == node_id:
                related_edges.append(edge)
        else:  # full
            if edge.get("from") == node_id or edge.get("to") == node_id:
                related_edges.append(edge)

    # 收集邻居节点
    neighbor_ids = set()
    for e in related_edges:
        neighbor_ids.add(e.get("from", ""))
        neighbor_ids.add(e.get("to", ""))
    neighbor_ids.discard(node_id)
    neighbors = [n for n in nodes if n.get("id") in neighbor_ids]

    return json.dumps(
        {
            "target": target,
            "mode": mode,
            "neighbor_count": len(neighbors),
            "neighbors": [
                {"id": n.get("id"), "label": n.get("label"), "type": n.get("type")}
                for n in neighbors[:15]
            ],
            "edges": related_edges[:20],
        },
        ensure_ascii=False,
        indent=2,
    )


def main():
    import asyncio

    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
