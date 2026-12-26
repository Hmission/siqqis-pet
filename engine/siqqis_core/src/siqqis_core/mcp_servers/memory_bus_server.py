"""
SIQQIS_CORE 9D Memory Bus MCP Server

将 SIQQIS_CORE 9D 记忆总线暴露为 MCP Tools，供 OpenCode Host 通过 MCP 协议调用。

MCP Tools:
- assemble_memory_package(env) → 9D 记忆包
- write_memory_record(dimension, content, tags) → 写入记忆
- search_memory_records(query, dimensions) → 搜索记忆
- get_memory_snapshot() → 记忆快照

启动: python -m siqqis_core.mcp_servers.memory_bus_server
"""
from __future__ import annotations

import json
import sys
import os
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE 9D Memory Bus",
    instructions="SIQQIS_CORE 9D Memory Bus - 九维记忆总线，提供跨会话记忆装填、保鲜裁决、双包策略",
)

# ---- 内部数据源路径 ----
DATA_DIR = PROJECT_ROOT / "data"
MEMORY_BUS_DIR = DATA_DIR / "memory_bus_snapshots"
KING_ANCHORS_FILE = DATA_DIR / "king_evolution" / "king_anchors.jsonl"
PITFALLS_FILE = DATA_DIR / "agent_memory" / "pitfalls.json"
LINEAGE_DIR = DATA_DIR / "lineage"
CHAIN_LOGS_DIR = DATA_DIR / "chain_logs"

# 维度预算 (tok)
BUDGET_LITE = {
    "d1": 150, "d2": 200, "d3": 300, "d4": 150,
    "d5": 200, "d6": 0, "d7": 150, "d8": 0,
    "d9": 0, "d_cont": 150, "d_gov": 50,
}
BUDGET_FULL = {
    "d1": 200, "d2": 300, "d3": 500, "d4": 200,
    "d5": 300, "d6": 600, "d7": 200, "d8": 200,
    "d9": 300, "d_cont": 180, "d_gov": 80,
}
TOTAL_BUDGET = {"opencode_lite": 1500, "opencode_full": 2800}


def _truncate(text: str, max_chars: int) -> str:
    """截断文本到 max_chars 字符"""
    if not text:
        return ""
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def _read_jsonl(path: Path, limit: int = 5) -> list[dict]:
    """读取 JSONL 文件最近 N 条"""
    if not path.exists():
        return []
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return records[-limit:]


def _read_json(path: Path, default=None) -> dict:
    """读取 JSON 文件"""
    if not path.exists():
        return default or {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ============================================================
# MCP Tools
# ============================================================


@mcp.tool()
async def assemble_memory_package(
    env: str = "opencode_lite",
) -> str:
    """组装 9D 记忆包

    Args:
        env: 环境类型，"opencode_lite"(精简) 或 "opencode_full"(完整)
    """
    budgets = BUDGET_LITE if env == "opencode_lite" else BUDGET_FULL
    total_budget = TOTAL_BUDGET.get(env, 1500)

    # D1: 身份基底
    d1 = f"SIQQIS_CORE Silicon Lifeform | Agent: nv-yao | Session: {os.environ.get('DWS_SESSION', 'unknown')[:8]}"
    d1 = _truncate(d1, budgets["d1"])

    # D2: 态势感知
    d2 = f"Workspace: {PROJECT_ROOT.name} | Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d')} | Env: {env}"
    d2 = _truncate(d2, budgets["d2"])

    # D4: 伤疤记忆
    pitfalls = _read_json(PITFALLS_FILE, [])
    if isinstance(pitfalls, list) and pitfalls:
        d4_items = [
            f"- {p.get('title', p.get('pattern', ''))}: {p.get('fix', p.get('description', ''))[:80]}"
            for p in pitfalls[:5]
        ]
        d4 = "已知陷阱:\n" + "\n".join(d4_items)
    elif isinstance(pitfalls, dict):
        d4_items = [
            f"- {k}: {str(v)[:80]}" for k, v in list(pitfalls.items())[:5]
        ]
        d4 = "已知陷阱:\n" + "\n".join(d4_items)
    else:
        d4 = "无已知陷阱"
    d4 = _truncate(d4, budgets["d4"])

    # D5: 链路上文
    chain_logs = list(CHAIN_LOGS_DIR.glob("*.json")) if CHAIN_LOGS_DIR.exists() else []
    if chain_logs:
        latest = max(chain_logs, key=lambda p: p.stat().st_mtime)
        log_data = _read_json(latest, {})
        d5 = f"最新链路: {log_data.get('summary', log_data.get('stage', 'unknown'))[:budgets['d5']]}"
    else:
        d5 = "无链路日志"
    d5 = _truncate(d5, budgets["d5"])

    # D7: 大王锚定
    anchors = _read_jsonl(KING_ANCHORS_FILE, limit=5)
    if anchors:
        d7_items = [
            f"- {a.get('anchor', a.get('text', str(a)[:60]))[:80]}"
            for a in anchors
        ]
        d7 = "大王锚定:\n" + "\n".join(d7_items)
    else:
        d7 = "无锚定记录"
    d7 = _truncate(d7, budgets["d7"])

    # D8: 演化谱系 (仅 full)
    d8 = ""
    if env == "opencode_full" and budgets["d8"] > 0:
        lineage_files = sorted(
            LINEAGE_DIR.glob("*.jsonl") if LINEAGE_DIR.exists() else [],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:3]
        if lineage_files:
            d8_items = []
            for lf in lineage_files:
                records = _read_jsonl(lf, limit=2)
                for r in records:
                    d8_items.append(
                        f"- {r.get('type', 'unknown')}: {str(r.get('summary', ''))[:100]}"
                    )
            d8 = "演化谱系:\n" + "\n".join(d8_items[:3])
        else:
            d8 = "无演化记录"
    d8 = _truncate(d8, budgets["d8"])

    # D_CONT: 连续性契约
    d_cont = f"Session: {os.environ.get('DWS_SESSION', '?')} | Mode: {env} | Gate: agent_active"
    d_cont = _truncate(d_cont, budgets["d_cont"])

    # D_GOV: 治理包
    d_gov = f"Governance: gate→route→execute→return | Tier:1-2 | 6D active"
    d_gov = _truncate(d_gov, budgets["d_gov"])

    # 构建包
    dimensions = {
        "d1_identity": d1,
        "d2_situation": d2,
        "d3_domain": "",
        "d4_pitfalls": d4,
        "d5_chain_context": d5,
        "d6_knowledge": "",
        "d7_anchors": d7,
        "d8_lineage": d8,
        "d9_task_graph": "",
        "d_continuity": d_cont,
        "d_gov": d_gov,
    }

    total_estimated = sum(len(v) for v in dimensions.values())
    dimensions["__meta"] = {
        "env": env,
        "total_estimated_chars": total_estimated,
        "target_budget_tokens": total_budget,
    }

    return json.dumps(dimensions, ensure_ascii=False, indent=2)


@mcp.tool()
async def write_memory_record(
    dimension: str,
    content: str,
    tags: str = "",
) -> str:
    """写入一条记忆记录到指定维度

    Args:
        dimension: 维度 (d4_pitfalls / d5_chain / d7_anchors / d8_lineage)
        content: 记忆内容
        tags: 标签，逗号分隔
    """
    record = {
        "dimension": dimension,
        "content": content,
        "tags": [t.strip() for t in tags.split(",") if t.strip()],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    # 根据维度写入不同文件
    dim_file_map = {
        "d4_pitfalls": PITFALLS_FILE,
        "d7_anchors": KING_ANCHORS_FILE,
    }

    target = dim_file_map.get(dimension)
    if target:
        target.parent.mkdir(parents=True, exist_ok=True)
        if str(target).endswith(".jsonl"):
            with open(target, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        else:
            existing = _read_json(target, [])
            if isinstance(existing, list):
                existing.append(record)
            with open(target, "w", encoding="utf-8") as f:
                json.dump(existing, f, ensure_ascii=False, indent=2)

    # 统一写入 memory_bus_snapshots
    MEMORY_BUS_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_file = MEMORY_BUS_DIR / f"record_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    with open(snapshot_file, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)

    return json.dumps(
        {"status": "written", "dimension": dimension, "file": str(snapshot_file)},
        ensure_ascii=False,
    )


@mcp.tool()
async def search_memory_records(
    query: str,
    dimensions: str = "all",
) -> str:
    """搜索记忆记录

    Args:
        query: 搜索关键词
        dimensions: 维度范围，逗号分隔，默认 all
    """
    results = []
    dims = (
        [d.strip() for d in dimensions.split(",")]
        if dimensions != "all"
        else None
    )

    # 搜索陷阱文件
    if dims is None or "d4" in dims:
        pitfalls = _read_json(PITFALLS_FILE, {})
        if isinstance(pitfalls, dict):
            for k, v in pitfalls.items():
                if query.lower() in k.lower() or query.lower() in str(v).lower():
                    results.append({"dimension": "d4", "key": k, "value": str(v)[:200]})
        elif isinstance(pitfalls, list):
            for p in pitfalls:
                text = json.dumps(p, ensure_ascii=False)
                if query.lower() in text.lower():
                    results.append({"dimension": "d4", "record": p})

    # 搜索锚定文件
    if dims is None or "d7" in dims:
        anchors = _read_jsonl(KING_ANCHORS_FILE, limit=50)
        for a in anchors:
            text = json.dumps(a, ensure_ascii=False)
            if query.lower() in text.lower():
                results.append({"dimension": "d7", "record": a})

    return json.dumps(
        {"query": query, "count": len(results), "results": results},
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def get_memory_snapshot() -> str:
    """获取当前 9D 记忆快照摘要"""
    pitfalls_count = 0
    p = _read_json(PITFALLS_FILE, [])
    pitfalls_count = len(p) if isinstance(p, list) else len(p) if isinstance(p, dict) else 0

    anchors_count = len(_read_jsonl(KING_ANCHORS_FILE, limit=100))

    lineage_count = 0
    if LINEAGE_DIR.exists():
        for lf in LINEAGE_DIR.glob("*.jsonl"):
            lineage_count += len(_read_jsonl(lf, limit=100))

    chain_count = len(list(CHAIN_LOGS_DIR.glob("*.json"))) if CHAIN_LOGS_DIR.exists() else 0

    snapshot = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dimensions": {
            "d4_pitfalls": pitfalls_count,
            "d7_anchors": anchors_count,
            "d8_lineage": lineage_count,
            "d5_chain_logs": chain_count,
        },
    }

    return json.dumps(snapshot, ensure_ascii=False, indent=2)


# ============================================================
# 启动
# ============================================================


def main():
    """stdio 模式启动 (OpenCode MCP local type)"""
    import asyncio

    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
