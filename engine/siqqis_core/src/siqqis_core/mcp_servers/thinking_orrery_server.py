"""
SIQQIS_CORE Thinking Framework Orrery MCP Server (思维框架引擎)

30+思考框架节点库，Agent的"联想器官"——遇到新问题时推荐最合适的思考角度。

启动: python -m siqqis_core.mcp_servers.thinking_orrery_server
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE Thinking Framework Orrery",
    instructions="SIQQIS_CORE 思维框架引擎 - 30+思考框架/推荐/采纳追踪/周回顾",
)

NODES_DIR = PROJECT_ROOT / "data" / "thinking_framework" / "nodes"
USAGE_FILE = PROJECT_ROOT / "data" / "thinking_framework" / "usage.jsonl"

FRAMEWORKS = {
    "6d_scan": {"name": "6D全量扫描", "layer": "L2", "when": "复杂问题需要结构化排查时", "anti": "简单修改不要用"},
    "biomimetic_iteration": {"name": "仿生迭代思维", "layer": "L1", "when": "需要多轮试探的问题", "anti": "答案明确时"},
    "onion_kg_reasoning": {"name": "洋葱KG推理", "layer": "L2", "when": "代码定位/影响分析", "anti": "非代码问题"},
    "cross_domain_impact": {"name": "跨域影响分析", "layer": "L2", "when": "涉及多模块变更", "anti": "单文件修改"},
    "competitive_analysis": {"name": "竞品分析", "layer": "L3", "when": "设计新功能/选型", "anti": "Bug修复"},
    "config_drift_detection": {"name": "配置漂移检测", "layer": "L2", "when": "环境问题排查", "anti": "代码逻辑问题"},
    "chain_trace": {"name": "链路追踪", "layer": "L1", "when": "数据流/调用链排查", "anti": "静态问题"},
    "skyeye_mode": {"name": "天眼模式", "layer": "L1", "when": "全局态势感知", "anti": "局部问题"},
    "evidence_ceiling": {"name": "证据天花板", "layer": "L1", "when": "上下文即将溢出", "anti": "信息充足时"},
    "north_star_check": {"name": "北极星校验", "layer": "L3", "when": "重大决策前", "anti": "日常执行"},
    "sop_closure": {"name": "SOP闭环", "layer": "L2", "when": "多步骤任务", "anti": "单步操作"},
    "funnel_slicing": {"name": "漏斗切片", "layer": "L1", "when": "处理大文档/大上下文", "anti": "小范围读取"},
}


@mcp.tool()
async def thinking_list_nodes(layer: str = "all") -> str:
    """列出所有思考框架节点

    Args:
        layer: 过滤层级 (L0/L1/L2/L3/all)
    """
    nodes = FRAMEWORKS
    if layer != "all":
        nodes = {k: v for k, v in FRAMEWORKS.items() if v["layer"] == layer}

    result = []
    for node_id, info in nodes.items():
        result.append(
            {
                "id": node_id,
                "name": info["name"],
                "layer": info["layer"],
                "when": info["when"],
                "status": "active",
            }
        )

    return json.dumps(
        {"total": len(result), "layer_filter": layer, "nodes": result},
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def thinking_show_node(node_id: str) -> str:
    """查看指定框架节点的完整详情

    Args:
        node_id: 框架ID (e.g. "6d_scan", "onion_kg_reasoning")
    """
    info = FRAMEWORKS.get(node_id)
    if not info:
        return json.dumps(
            {"error": f"Unknown node: {node_id}", "available": list(FRAMEWORKS.keys())},
            ensure_ascii=False,
        )

    return json.dumps(
        {
            "id": node_id,
            "name": info["name"],
            "layer": info["layer"],
            "when_to_use": info["when"],
            "anti_pattern": info.get("anti", ""),
            "action_template": f"使用 {info['name']} 框架分析当前问题",
        },
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def thinking_suggest(problem: str) -> str:
    """根据问题描述推荐最合适的思考框架

    Args:
        problem: 问题描述
    """
    problem_lower = problem.lower()
    scores = {}

    for node_id, info in FRAMEWORKS.items():
        score = 0
        keywords = f"{info['name']} {info['when']} {info.get('anti', '')}"
        for word in problem_lower.split():
            if word in keywords.lower():
                score += 1
        if score > 0:
            scores[node_id] = score

    if not scores:
        scores["biomimetic_iteration"] = 1

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:3]
    suggestions = []
    for node_id, score in ranked:
        info = FRAMEWORKS[node_id]
        suggestions.append(
            {
                "id": node_id,
                "name": info["name"],
                "relevance": score,
                "why": info["when"],
            }
        )

    return json.dumps(
        {"problem": problem[:200], "suggestions": suggestions},
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def thinking_record(node_id: str, outcome: str) -> str:
    """记录框架使用结果 (命中/部分/未命中)

    Args:
        node_id: 使用的框架ID
        outcome: hit / partial / miss
    """
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "node_id": node_id,
        "outcome": outcome,
    }

    USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(USAGE_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    return json.dumps(
        {"status": "recorded", "record": record},
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def thinking_health() -> str:
    """思维框架健康检查 - 未命中率/零调用节点"""
    zero_call = list(FRAMEWORKS.keys())

    if USAGE_FILE.exists():
        call_counts = {}
        with open(USAGE_FILE, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line.strip())
                    nid = rec.get("node_id", "")
                    call_counts[nid] = call_counts.get(nid, 0) + 1
                except json.JSONDecodeError:
                    pass

        zero_call = [n for n in FRAMEWORKS if n not in call_counts]

    return json.dumps(
        {
            "total_frameworks": len(FRAMEWORKS),
            "zero_call_nodes": zero_call,
            "zero_call_count": len(zero_call),
            "utilization_pct": round((len(FRAMEWORKS) - len(zero_call)) / len(FRAMEWORKS) * 100, 1),
        },
        ensure_ascii=False, indent=2,
    )


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
