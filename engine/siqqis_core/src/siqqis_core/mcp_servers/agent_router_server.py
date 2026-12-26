"""
SIQQIS_CORE Agent Router MCP Server

暴露 agent_router 的 gate/route/return 能力为 MCP Tools。

启动: python -m siqqis_core.mcp_servers.agent_router_server
"""
from __future__ import annotations

import json
import sys
import subprocess
from pathlib import Path

from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(PROJECT_ROOT))

mcp = FastMCP(
    "SIQQIS_CORE Agent Router",
    instructions="SIQQIS_CORE Agent Router - 智能体路由器，gate→route→return 协议",
)

ROUTER_SCRIPT = PROJECT_ROOT / "scripts" / "agent" / "agent_router.py"

SPECIALISTS = {
    "nv-yao": {"name": "女妖", "role": "架构分析/跨域协调/兜底路由"},
    "hei-xiong-jing": {"name": "黑熊精", "role": "后端API/Service/数据库/存储桥"},
    "hong-yan": {"name": "红眼", "role": "前端视觉/Three.js/3D/CSS/动画"},
    "qing-she-ya-tou": {"name": "青蛇丫头", "role": "画布全链路/节点注册/连线校验"},
    "chuan-shan-jia": {"name": "穿山甲", "role": "穿透式代码搜索/调用链追踪"},
    "zhuo-mu-niao": {"name": "啄木鸟", "role": "Bug修复/代码重构/技术债务"},
    "hu-mei-ren": {"name": "狐美人", "role": "产品/UX/需求分析/用户故事"},
    "di-ting": {"name": "谛听", "role": "审计专工/思维链质检/路由合规"},
    "lao-gui": {"name": "老龟", "role": "文档治理/INDEX/同步/知识管理"},
    "xie-zhi": {"name": "獬豸", "role": "规则/策略/治理文件解释裁决"},
    "ye-xiao": {"name": "夜枭", "role": "安全审计/漏洞检测/敏感信息检查"},
    "liu-yi-fei": {"name": "刘亦菲", "role": "全栈审美/界面设计/设计系统"},
    "test-falcon": {"name": "测试猎鹰", "role": "测试编排/单元/集成/E2E"},
    "king-daemon": {"name": "守护进程", "role": "系统守护/进程监控/健康检查"},
    "north-star": {"name": "北极星", "role": "长期目标对齐/决策校验"},
}


def _call_router(action: str, **kwargs) -> dict:
    cmd = [sys.executable, str(ROUTER_SCRIPT), action]
    for k, v in kwargs.items():
        if v is not None:
            cmd.extend([f"--{k.replace('_', '-')}", str(v)])
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, cwd=str(PROJECT_ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for line in result.stdout.split("\n"):
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
        return {"ok": result.returncode == 0, "stdout": result.stdout[:1000]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
async def list_specialists() -> str:
    """列出所有可用的 SIQQIS_CORE 专工"""
    return json.dumps(SPECIALISTS, ensure_ascii=False, indent=2)


@mcp.tool()
async def get_specialist(agent_id: str) -> str:
    """获取指定专工的详细信息

    Args:
        agent_id: 专工ID
    """
    info = SPECIALISTS.get(agent_id)
    if info:
        return json.dumps({"id": agent_id, **info}, ensure_ascii=False, indent=2)
    return json.dumps({"error": f"Unknown specialist: {agent_id}", "available": list(SPECIALISTS.keys())}, ensure_ascii=False)


def main():
    import asyncio
    asyncio.run(mcp.run_stdio_async())


if __name__ == "__main__":
    main()
