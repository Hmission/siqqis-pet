"""
SIQQIS_CORE 6D Governance MCP Server

将 SIQQIS_CORE 6D 治理体系暴露为 MCP Tools，供 OpenCode 通过 MCP 协议调用。

MCP Tools:
- governance_gate() → 门禁检查
- governance_route(agent, context) → 专工路由
- governance_return(status) → 路由返回
- governance_status() → 治理状态
- governance_compass() → 6D 指南针

启动: python -m siqqis_core.mcp_servers.governance_server
"""
from __future__ import annotations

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
    "SIQQIS_CORE 6D Governance",
    instructions="SIQQIS_CORE 6D Governance - 六维治理体系：链/簇/面/锚/态/策，门禁→路由→返回协议",
)

ROUTER_SCRIPT = PROJECT_ROOT / "scripts" / "agent" / "agent_router.py"


def _call_router(action: str, **kwargs) -> dict:
    """调用 agent_router.py"""
    cmd = [sys.executable, str(ROUTER_SCRIPT), action]
    for k, v in kwargs.items():
        if v is not None:
            cmd.extend([f"--{k.replace('_', '-')}", str(v)])

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, cwd=str(PROJECT_ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        # Try to parse JSON from stdout
        for line in result.stdout.split("\n"):
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
        return {
            "ok": result.returncode == 0,
            "stdout": result.stdout[:1000],
            "stderr": result.stderr[:1000],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    except FileNotFoundError:
        return {"ok": False, "error": f"router not found: {ROUTER_SCRIPT}"}


@mcp.tool()
async def governance_gate() -> str:
    """SIQQIS_CORE 门禁检查 - 验证会话状态、治理评分、执行许可"""
    result = _call_router("gate")
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
async def governance_route(agent: str, context: str) -> str:
    """SIQQIS_CORE 专工路由 - 将任务路由到指定专工

    Args:
        agent: 专工ID (nv-yao/hei-xiong-jing/hong-yan/qing-she-ya-tou/...)
        context: 任务上下文描述
    """
    result = _call_router("route", agent=agent, context=context)
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
async def governance_return(
    status: str = "success",
    activation_id: str = "",
) -> str:
    """SIQQIS_CORE 路由返回 - 任务完成后返回治理状态

    Args:
        status: success / failed / partial
        activation_id: 激活ID（可选，自动获取）
    """
    args = {"status": status}
    if activation_id:
        args["activation_id"] = activation_id
    result = _call_router("return", **args)
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
async def governance_status() -> str:
    """SIQQIS_CORE 治理状态 - 查看当前治理评分、活跃专工、路由历史"""
    result = _call_router("status")
    return json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool()
async def governance_compass() -> str:
    """SIQQIS_CORE 6D 指南针 - 获取当前六维态势

    返回链(chain)/簇(cluster)/面(surface)/锚(anchor)/态(state)/策(strategy) 六维态势
    """
    compass = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dimensions": {
            "chain": {"locate": "SIQQIS_CORE-OpenCode 长期二次开发链路", "navigate": "沿Phase0→3执行", "dive_deeper": "按6阶段路线图推进"},
            "cluster": {"locate": "跨系统集成任务簇", "navigate": "SIQQIS_CORE Core ↔ OpenCode Host 双向对接", "dive_deeper": "MCP协议桥接"},
            "surface": {"locate": "插件层+Agent层+MCP层", "navigate": "不改OpenCode核心代码", "dive_deeper": "全走扩展点"},
            "anchor": {"locate": "高内聚低耦合架构", "navigate": "组件化模块化可rebase", "dive_deeper": "独立演进各自升级"},
            "state": {"locate": "Phase 0-1执行中", "navigate": "基础设施+9D记忆注入", "dive_deeper": "先文档后代码SOP闭环"},
            "strategy": {"locate": "渐进注入逐层验证", "navigate": "P0优先→P1追加→P2优化", "dive_deeper": "每Phase自闭环"},
        },
    }
    return json.dumps(compass, ensure_ascii=False, indent=2)


def main():
    import asyncio

    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
