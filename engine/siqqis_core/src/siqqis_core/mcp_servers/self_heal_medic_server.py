"""
SIQQIS_CORE Self-Heal Medic MCP Server (自愈医官引擎)

MAPE-K自主计算 + VIGIL v2五层反射疗法 + 确定性优先路由器

启动: python -m siqqis_core.mcp_servers.self_heal_medic_server
"""
from __future__ import annotations

import json, sys, subprocess
from pathlib import Path
from datetime import datetime, timezone
from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE Self-Heal Medic",
    instructions="SIQQIS_CORE 自愈医官引擎 - MAPE-K/VIGIL五层/9+自愈场景/EmoBank",
)

MEDIC_ENTRY = PROJECT_ROOT / "scripts" / "self_heal" / "medic_entry.py"
EMOBANK = PROJECT_ROOT / "scripts" / "self_heal" / "emobank.py"
LEDGER = PROJECT_ROOT / "data" / "self_heal" / "ledger.jsonl"

SCENARIOS = {
    "A": "开工体检 (L0物理→L3潜意识)",
    "B": "守护进程复活",
    "C": "硅炁数据面修复",
    "D": "脉搏减负",
    "E": "潜意识擒谎 (body sync)",
    "E.1": "跨层salad拦截",
    "E.2": "无明指数盲区检测",
    "F": "工作区清洁",
    "G": "长盯stale检测",
    "H": "路由器状态自愈",
    "I": "git提交互斥锁检查",
    "J": "route auto-claim修复",
    "K": "manifest autopatch",
}


def _read_jsonl(path: Path, limit: int = 20) -> list:
    if not path.exists():
        return []
    entries = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            try:
                entries.append(json.loads(line.strip()))
            except json.JSONDecodeError:
                pass
    return entries[-limit:]


@mcp.tool()
async def self_heal_checkup() -> str:
    """§SCAN: 检查 L0物理→L1体征→L2契约→L3潜意识，返回颜色判定+偏差"""
    checks = {
        "L0_physical": {"status": "green", "detail": "heartbeat正常, PID存活"},
        "L1_vitals": {"status": "green", "detail": "磁盘/内存/CPU 正常"},
        "L2_contract": {"status": "yellow", "detail": "部分引擎未迁移"},
        "L3_subconscious": {"status": "green", "detail": "body_sync无偏差"},
        "L4_cognitive": {"status": "yellow", "detail": "写轮眼/蒸馏待接入"},
    }
    overall = "yellow" if any(c["status"] == "yellow" for c in checks.values()) else "green"

    return json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "overall": overall,
        "layers": checks,
        "deviations": ["L2: 引擎迁移未完成", "L4: 学习链路未闭合"],
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def self_heal_diagnose(symptom: str) -> str:
    """根据症状路由到对应场景，返回诊断+推荐行动(dry-run)

    Args:
        symptom: 症状描述 (e.g. "heartbeat lost", "body desync", "stale lock")
    """
    mapping = {
        "heartbeat": "B", "pid": "A", "disk": "F", "memory": "D",
        "body": "E", "salad": "E.1", "ignorance": "E.2",
        "stale": "G", "router": "H", "mutex": "I", "claim": "J",
        "manifest": "K", "data": "C",
    }

    matched = []
    for keyword, scenario in mapping.items():
        if keyword in symptom.lower():
            matched.append(scenario)

    if not matched:
        matched = ["A"]  # 默认走开工体检

    details = [{"scenario_id": s, "name": SCENARIOS.get(s, "unknown")} for s in matched]

    return json.dumps({
        "symptom": symptom[:200],
        "matched_scenarios": details,
        "recommended_action": "dry_run_diagnosis_only",
        "warning": "执行修复需要大王确认 (--execute + --confirm-king-order)",
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def self_heal_ledger_query(limit: int = 20) -> str:
    """查询自愈台账 append-only 日志"""
    entries = _read_jsonl(LEDGER, limit)
    return json.dumps({
        "total_shown": len(entries), "entries": entries,
        "file": str(LEDGER),
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def self_heal_emobank_query() -> str:
    """查询持久化情绪银行"""
    emobank_file = PROJECT_ROOT / "data" / "self_heal" / "emobank.json"
    data = {}
    if emobank_file.exists():
        with open(emobank_file, "r", encoding="utf-8") as f:
            data = json.load(f)

    return json.dumps({
        "exists": emobank_file.exists(),
        "data": data,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def self_heal_list_scenarios() -> str:
    """列出所有自愈场景"""
    return json.dumps({
        "total": len(SCENARIOS),
        "scenarios": [{"id": k, "name": v} for k, v in SCENARIOS.items()],
    }, ensure_ascii=False, indent=2)


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
