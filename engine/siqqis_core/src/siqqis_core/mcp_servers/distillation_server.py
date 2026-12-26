"""
SIQQIS_CORE Distillation Engine MCP Server (蒸馏引擎)

对话→记忆图谱蒸馏，投射到9D记忆总线

启动: python -m siqqis_core.mcp_servers.distillation_server
"""
from __future__ import annotations

import json, sys
from pathlib import Path
from datetime import datetime, timezone
from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE Distillation Engine",
    instructions="SIQQIS_CORE 蒸馏引擎 - 对话→记忆图谱蒸馏/知识原子提取",
)

TRANSCRIPTS_DIR = PROJECT_ROOT / "data" / "agent_transcripts"
MEMORY_GRAPH = PROJECT_ROOT / "data" / "memory_graph.json"


@mcp.tool()
async def distillation_status() -> str:
    """蒸馏引擎状态: 待蒸馏对话数/已蒸馏数/记忆图谱节点数"""
    pending = list(TRANSCRIPTS_DIR.glob("*.json")) if TRANSCRIPTS_DIR.exists() else []
    total_distilled = len(pending)  # 简化

    graph_nodes = 0
    if MEMORY_GRAPH.exists():
        with open(MEMORY_GRAPH, "r", encoding="utf-8") as f:
            graph = json.load(f)
            graph_nodes = len(graph.get("nodes", []))

    return json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "pending_transcripts": total_distilled,
        "memory_graph_nodes": graph_nodes,
        "status": "active",
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def distillation_extract_key_decision(
    conversation_summary: str,
    decision: str,
    rationale: str,
) -> str:
    """从对话中提取关键决策，写入记忆图谱

    Args:
        conversation_summary: 对话简要总结
        decision: 做出的决策
        rationale: 决策理由
    """
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "summary": conversation_summary[:500],
        "decision": decision[:300],
        "rationale": rationale[:300],
        "type": "key_decision",
    }

    # 写入蒸馏记录
    dist_dir = PROJECT_ROOT / "data" / "distillation"
    dist_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    record_file = dist_dir / f"decision_{ts}.json"
    with open(record_file, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)

    return json.dumps({
        "status": "distilled",
        "file": str(record_file),
        "record": record,
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def distillation_search_memory(query: str) -> str:
    """搜索蒸馏后的记忆图谱

    Args:
        query: 搜索关键词
    """
    if not MEMORY_GRAPH.exists():
        return json.dumps({"error": "memory_graph.json not found"}, ensure_ascii=False)

    with open(MEMORY_GRAPH, "r", encoding="utf-8") as f:
        graph = json.load(f)

    results = []
    query_lower = query.lower()
    for node in graph.get("nodes", []):
        label = node.get("label", "")
        if query_lower in label.lower():
            results.append(node)

    return json.dumps({
        "query": query,
        "results_count": len(results),
        "results": results[:10],
    }, ensure_ascii=False, indent=2)


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
