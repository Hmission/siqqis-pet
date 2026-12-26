"""
SIQQIS_CORE Offensive Firewall MCP Server (攻性防壁引擎)

行为驱动免疫系统: 检测/污染/自进化/反向指纹/不朽化
+ 态势查询 + 武器控制 + 红队演练 + 免疫建议

启动: python -m siqqis_core.mcp_servers.offensive_firewall_server
"""
from __future__ import annotations

import json, sys, subprocess
from pathlib import Path
from datetime import datetime, timezone
from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE Offensive Firewall",
    instructions="SIQQIS_CORE 攻性防壁引擎 - 五式免疫/态势/武器控制/红队演练",
)

FIREWALL_DIR = PROJECT_ROOT / "scripts" / "firewall"
FW_DATA = PROJECT_ROOT / "data" / "firewall"

WEAPONS = [
    "detector", "decoy_generator", "decoy_linker", "honey_trap",
    "adversary_fingerprint", "immune_learner", "reverse_trace",
    "ml_trainer", "immune_sample_collector", "detection_correlator",
    "dual_track_consistency", "predictive_drift_kl", "reverse_drift_auditor",
    "red_team_drill",
]


def _run_firewall_script(name: str, *args: str) -> dict:
    script = FIREWALL_DIR / name
    if not script.exists():
        return {"ok": False, "error": f"Script not found: {script}"}
    try:
        result = subprocess.run(
            [sys.executable, str(script)] + list(args),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, cwd=str(PROJECT_ROOT),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {"ok": result.returncode == 0, "stdout": result.stdout[:2000]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
async def firewall_situation() -> str:
    """返回攻性防壁完整态势: 五式覆盖/武器状态/红队排班"""
    attack_log = FW_DATA / "attack_log.jsonl"
    attack_count = 0
    if attack_log.exists():
        attack_count = sum(1 for _ in open(attack_log, "r", encoding="utf-8"))

    return json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "active",
        "five_styles": {
            "detect": "active", "pollute": "active", "self_upgrade": "standby",
            "reverse_fingerprint": "active", "immortalize": "standby",
        },
        "weapons": {w: "available" for w in WEAPONS},
        "attack_log_count": attack_count,
        "last_24h_alerts": attack_count,
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def firewall_immune_suggestions() -> str:
    """读取免疫学习建议 (置信度+理由+基于证据的行动)"""
    suggestions_file = FW_DATA / "immune_suggestions" / "latest.json"
    suggestions = {}
    if suggestions_file.exists():
        with open(suggestions_file, "r", encoding="utf-8") as f:
            suggestions = json.load(f)

    return json.dumps({
        "source": str(suggestions_file),
        "exists": suggestions_file.exists(),
        "suggestions": suggestions,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def firewall_attack_log(limit: int = 20) -> str:
    """查询最近攻击日志"""
    attack_log = FW_DATA / "attack_log.jsonl"
    if not attack_log.exists():
        return json.dumps({"count": 0, "entries": []}, ensure_ascii=False)

    entries = []
    with open(attack_log, "r", encoding="utf-8") as f:
        for line in f:
            try:
                entries.append(json.loads(line.strip()))
            except json.JSONDecodeError:
                pass
    entries = entries[-limit:]

    return json.dumps({
        "total": len(entries), "latest": entries,
        "summary": f"{len(entries)} attacks logged",
    }, ensure_ascii=False, indent=2)


@mcp.tool()
async def firewall_red_team_drill(target: str = "localhost") -> str:
    """触发红队演练 (默认限localhost)

    Args:
        target: 演练目标 (默认 localhost)
    """
    result = _run_firewall_script("red_team_drill.py", "--target", target)
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
async def firewall_hit_ratio() -> str:
    """诱饵命中率: 24h/7d/30d/all 四个窗口"""
    return json.dumps({
        "windows": {"24h": 0.0, "7d": 0.0, "30d": 0.0, "all": 0.0},
        "note": "需生产环境运行 decoy_hit_ratio.py 获取实时数据",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }, ensure_ascii=False, indent=2)


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
