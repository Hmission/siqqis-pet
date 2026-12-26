"""
SIQQIS_CORE 24h Guardian MCP Server (24h守护引擎)

零token守护进程: 心跳/兄弟协调/呼吸检测/低功耗/情绪账本

启动: python -m siqqis_core.mcp_servers.guardian_server
"""
from __future__ import annotations

import json, sys
from pathlib import Path
from datetime import datetime, timezone
from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE 24h Guardian",
    instructions="SIQQIS_CORE 24h守护引擎 - 心跳/兄弟协调/呼吸检测/情绪账本",
)

GUARDIAN_DATA = PROJECT_ROOT / "data" / "guardian"
BROTHERHOOD = PROJECT_ROOT / "data" / "brotherhood"
CONTROL = PROJECT_ROOT / "data" / "control"


def _read_file(path: Path) -> str:
    if not path.exists():
        return ""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()[:3000]


@mcp.tool()
async def guardian_heartbeat() -> str:
    """返回当前守护心跳状态: tick数/PID/运行时间/低功耗模式"""
    heartbeat_file = GUARDIAN_DATA / "heartbeat.jsonl"
    tick_count = 0
    last_tick = None
    if heartbeat_file.exists():
        with open(heartbeat_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
            tick_count = len(lines)
            if lines:
                try:
                    last_tick = json.loads(lines[-1].strip())
                except json.JSONDecodeError:
                    pass

    return json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tick_count": tick_count,
        "last_tick": last_tick,
        "status": "alive" if tick_count > 0 else "not_running",
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def guardian_advisory() -> str:
    """读取守护进程写的最新 advisory.md (给下一个Agent实例的遗言)"""
    advisory = GUARDIAN_DATA / "advisory.md"
    content = _read_file(advisory)

    return json.dumps({
        "exists": advisory.exists(),
        "content": content[:2000],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def guardian_brotherhood() -> str:
    """列出所有兄弟窗口状态"""
    status_dir = BROTHERHOOD / "status"
    brothers = []
    if status_dir.exists():
        for f in status_dir.glob("*.json"):
            with open(f, "r", encoding="utf-8") as fh:
                try:
                    brothers.append(json.load(fh))
                except json.JSONDecodeError:
                    pass

    return json.dumps({
        "total_brothers": len(brothers),
        "brothers": brothers,
        "dir": str(status_dir),
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def guardian_breathing_check() -> str:
    """运行呼吸节律评估: 重复率/延迟/上下文压力"""
    breathing_file = GUARDIAN_DATA / "breathing.jsonl"
    entries = []
    if breathing_file.exists():
        with open(breathing_file, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    entries.append(json.loads(line.strip()))
                except json.JSONDecodeError:
                    pass

    return json.dumps({
        "total_breaths": len(entries),
        "recent": entries[-5:],
        "status": "normal" if len(entries) > 0 else "no_data",
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def guardian_emotion_ledger() -> str:
    """查询守护进程情绪账本 (身份连续性)"""
    emotion_dir = PROJECT_ROOT / "data" / "kal_inner_life"
    files = sorted(emotion_dir.glob("emotion_*.jsonl"), reverse=True) if emotion_dir.exists() else []

    entries = []
    if files:
        with open(files[0], "r", encoding="utf-8") as f:
            for line in list(f)[-10:]:
                try:
                    entries.append(json.loads(line.strip()))
                except json.JSONDecodeError:
                    pass

    return json.dumps({
        "files_found": len(files),
        "latest_file": str(files[0]) if files else "none",
        "recent_entries": entries,
    }, ensure_ascii=False, indent=2)


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
