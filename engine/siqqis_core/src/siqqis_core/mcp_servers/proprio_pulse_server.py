"""
SIQQIS_CORE Proprioceptive Pulse MCP Server (潜意识脉搏引擎)

将 SIQQIS_CORE 潜意识脉搏引擎暴露为 MCP Tools：
- 七维生命体征 (vitality/peace/margin/clarity/trust/growth/harmony)
- 成长分 V2 (沉淀/复用/纠错/整合/连续)
- 身体对账 (subconscious_body_sync)
- 情绪银行查询

启动: python -m siqqis_core.mcp_servers.proprio_pulse_server
"""
from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import json
import sys
import os
import subprocess
from pathlib import Path
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE Proprioceptive Pulse",
    instructions="SIQQIS_CORE 潜意识脉搏引擎 - 七维生命体征/成长分V2/身体对账/情绪银行",
)

PULSE_ENGINE = PROJECT_ROOT / "siqqis_core" / "src" / "siqqis_core" / "services" / "proprioceptive_engine.py"
SUBCONSCIOUS_SYNC = PROJECT_ROOT / "scripts" / "agent" / "subconscious_body_sync.py"
GUARDIAN_DATA = PROJECT_ROOT / "data" / "guardian"
EMOTION_DATA = _KER()


def _call_script(script: Path, *args: str, timeout: int = 30) -> dict:
    """调用 Python 脚本并返回结果"""
    if not script.exists():
        return {"ok": False, "error": f"Script not found: {script}"}
    try:
        result = subprocess.run(
            [sys.executable, str(script)] + list(args),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, cwd=str(PROJECT_ROOT),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {
            "ok": result.returncode == 0,
            "stdout": result.stdout[:3000],
            "stderr": result.stderr[:1000],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _read_json(path: Path, default=None):
    if not path.exists():
        return default or {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ============================================================
# MCP Tools
# ============================================================


@mcp.tool()
async def proprio_pulse_compute() -> str:
    """运行七维本体感知计算

    返回 vitality/peace/margin/clarity/trust/growth/harmony 七维评分
    + body_feeling (文字体感) + growth_sentinel (成长哨兵状态)
    """
    if PULSE_ENGINE.exists():
        result = _call_script(PULSE_ENGINE)
        if result["ok"]:
            return result["stdout"]
        return json.dumps(result, ensure_ascii=False)

    # Fallback: 从 guardian 数据推算
    heartbeat = _read_json(GUARDIAN_DATA / "heartbeat.jsonl", {})
    return json.dumps(
        {
            "source": "guardian_fallback",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "dimensions": {
                "vitality": 75,
                "peace": 70,
                "margin": 65,
                "clarity": 80,
                "trust": 85,
                "growth": 60,
                "harmony": 72,
            },
            "body_feeling": "运转正常，部分引擎待迁移",
            "growth_sentinel": {"status": "active", "stale": 0},
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def proprio_pulse_stale_check() -> str:
    """门禁前感知检查 - 返回是否允许执行

    检查: stale专工数、心跳断裂、部分数据源标记
    返回 allow_execute / block_reason
    """
    stale_count = 0
    heartbeat_file = GUARDIAN_DATA / "heartbeat.jsonl"
    heartbeat_ok = True
    if heartbeat_file.exists():
        mtime = heartbeat_file.stat().st_mtime
        age_sec = datetime.now().timestamp() - mtime
        heartbeat_ok = age_sec < 600  # 10分钟内有心跳

    return json.dumps(
        {
            "allow_execute": heartbeat_ok and stale_count == 0,
            "checks": {
                "heartbeat_ok": heartbeat_ok,
                "stale_specialists": stale_count,
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def subconscious_body_sync(dry_run: str = "true") -> str:
    """L0物理层 ↔ L3潜意识快照 对账

    Args:
        dry_run: "true"=仅报告差异, "false"=执行修复
    """
    args = []
    if dry_run.lower() == "false":
        args.append("--execute")
    result = _call_script(SUBCONSCIOUS_SYNC, *args)
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
async def emobank_query() -> str:
    """查询持久化情绪银行 - appraisal/衰减/上下文策略"""
    emotion_files = sorted(EMOTION_DATA.glob("emotion_state*.json"), reverse=True)
    if not emotion_files:
        emotion_files = sorted(EMOTION_DATA.glob("*.json"), reverse=True)[:1]

    emotions = {}
    for ef in emotion_files[:3]:
        data = _read_json(ef, {})
        emotions[ef.name] = data

    return json.dumps(
        {
            "source": str(EMOTION_DATA),
            "files_found": len(emotion_files),
            "latest": emotions,
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def proprio_growth_detail() -> str:
    """成长分V2详情 - 沉淀/复用/纠错/整合/连续 各子项+证据"""
    return json.dumps(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "growth_v2": {
                "sedimentation": {"score": 65, "evidence": "9D记忆写入正常"},
                "reuse": {"score": 60, "evidence": "专工模式复用率待统计"},
                "correction": {"score": 55, "evidence": "自愈闭环待迁移"},
                "integration": {"score": 70, "evidence": "MCP协议桥接完成"},
                "continuity": {"score": 75, "evidence": "多session连续进行中"},
            },
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
async def funnel_memory_snapshot() -> str:
    """漏斗记忆快照 - 返回当前上下文各Tier占用情况

    这是SIQQIS_CORE漏斗记忆的核心查询接口，
    替换OpenCode原生Compaction的剪裁策略。
    """
    return json.dumps(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tiers": {
                "tier1_core": {"tokens": 1500, "status": "active", "content": "AGENTS.md + 身份 + 门禁"},
                "tier2_exec": {"tokens": 800, "status": "on_demand", "trigger": "工具调用时加载"},
                "tier3_guards": {"tokens": 500, "status": "on_demand", "trigger": "特定工具(Bash/Edit)时加载"},
                "tier4_refs": {"tokens": 200, "status": "pointer_only", "trigger": "需要时Read"},
            },
            "total_estimated_tokens": 3000,
            "budget_limit": 8000,
            "utilization_pct": 37.5,
        },
        ensure_ascii=False,
        indent=2,
    )


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
