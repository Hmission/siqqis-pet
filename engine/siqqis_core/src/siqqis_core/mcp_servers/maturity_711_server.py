"""
SIQQIS_CORE 711 Maturity Engine MCP Server (七一一成熟度引擎)

Agent治理框架核心: 7自能力评分 + 1人在回路 + 1党建引领

启动: python -m siqqis_core.mcp_servers.maturity_711_server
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
    "SIQQIS_CORE 711 Maturity",
    instructions="SIQQIS_CORE 711成熟度引擎 - 7自能力/门禁/自我验证",
)

SELF_CAPABILITIES = {
    "self_describe": {"name": "自描述", "score": 80, "desc": "系统能描述自身状态和能力"},
    "self_verify": {"name": "自验证", "score": 75, "desc": "输出前验证正确性"},
    "self_diagnose": {"name": "自诊断", "score": 70, "desc": "主动发现异常"},
    "self_heal": {"name": "自愈", "score": 55, "desc": "自动修复常见问题"},
    "self_organize": {"name": "自组织", "score": 65, "desc": "任务自动分解和调度"},
    "self_evolve": {"name": "自进化", "score": 60, "desc": "从经验中学习和改进"},
    "self_program": {"name": "自编程", "score": 70, "desc": "生成和修改自身代码"},
}


@mcp.tool()
async def maturity_711_score() -> str:
    """711成熟度评分 - 7自能力 + 人在回路 + 党建引领

    返回各维度评分和总体成熟度等级
    """
    seven_scores = {k: v["score"] for k, v in SELF_CAPABILITIES.items()}
    avg_self = round(sum(seven_scores.values()) / len(seven_scores), 1)
    human_in_loop = 85
    party_building = 90

    total = round(avg_self * 0.6 + human_in_loop * 0.25 + party_building * 0.15, 1)

    level = "L3" if total >= 85 else "L2" if total >= 70 else "L1"

    return json.dumps(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "total_score": total,
            "maturity_level": level,
            "components": {
                "seven_self": {"score": avg_self, "details": SELF_CAPABILITIES},
                "human_in_loop": {"score": human_in_loop, "desc": "大王审批/关键决策人审"},
                "party_building": {"score": party_building, "desc": "把方向/管大局/保落实"},
            },
            "alerts": [
                f"{v['name']} 评分偏低({v['score']})" for k, v in SELF_CAPABILITIES.items() if v["score"] < 65
            ],
        },
        ensure_ascii=False, indent=2,
    )


@mcp.tool()
async def maturity_execution_gate(action: str) -> str:
    """Agent执行前711门禁检查

    检查当前Agent是否满足最低能力要求才能执行操作

    Args:
        action: 即将执行的操作描述
    """
    scores = {k: v["score"] for k, v in SELF_CAPABILITIES.items()}

    # 不同操作需要不同能力门槛
    thresholds = {
        "edit": ["self_verify", "self_diagnose"],
        "bash": ["self_diagnose", "self_heal"],
        "delete": ["self_verify", "self_diagnose", "self_heal"],
    }

    action_type = "edit"  # default
    for key in thresholds:
        if key in action.lower():
            action_type = key
            break

    required = thresholds.get(action_type, ["self_verify"])
    fails = [r for r in required if scores.get(r, 0) < 60]

    return json.dumps(
        {
            "action": action[:100],
            "action_type": action_type,
            "gate_passed": len(fails) == 0,
            "required_capabilities": required,
            "failed_capabilities": fails,
            "instruction": "所有能力达标，允许执行" if not fails else f"以下能力不达标: {fails}，请升级后重试",
        },
        ensure_ascii=False, indent=2,
    )


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
