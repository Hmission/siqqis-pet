# -*- D-SELF-DESC -*-
# module: siqqis_core.mcp.base_mcp_server
# purpose: MCP Server 基类 — 工具注册、请求分发、健康检查
# modify_preconditions:
#   - 读取 contracts/ 了解各模块契约
# constraints:
#   - 基类只提供框架，不包含具体业务逻辑
#   - 工具定义使用 contracts 中的 Pydantic 模型
"""
MCP Server 基类

提供工具注册、请求分发、健康检查的公共框架。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from pydantic import BaseModel

logger = logging.getLogger(__name__)

__siqqis_core_manifest__ = {
    "dimension": "execution",
    "capabilities": [
        {
            "id": "mcp_server_base",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/mcp/base_mcp_server.py"},
            "upstream": [],
            "downstream": ["siqqis_core/src/siqqis_core/mcp/agent_registry_mcp.py", "siqqis_core/src/siqqis_core/mcp/api_gateway_mcp.py"],
        }
    ],
}


class ToolDefinition(BaseModel):
    """工具定义 — 名称、描述、输入 schema，handler 为方法名（不序列化）"""

    name: str
    description: str
    input_schema: dict
    handler: Optional[str] = None  # method name on the server class


class MCPServerBase:
    """MCP Server 基类 — 提供工具注册和请求分发"""

    server_name: str = "base"
    server_version: str = "1.0.0"

    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}
        self._handlers: dict[str, Callable] = {}
        self._setup_tools()

    def _setup_tools(self):
        """子类覆盖此方法注册工具"""
        pass

    def register_tool(self, tool: ToolDefinition, handler: Callable):
        self._tools[tool.name] = tool
        self._handlers[tool.name] = handler

    async def handle_request(self, method: str, params: dict | None = None) -> dict:
        """处理 JSON-RPC 请求"""
        if method == "tools/list":
            return {"tools": [t.model_dump(exclude={"handler"}) for t in self._tools.values()]}

        if method.startswith("tools/call/"):
            tool_name = method.split("/")[-1]
            if tool_name not in self._handlers:
                return {"error": f"Unknown tool: {tool_name}"}
            try:
                result = await self._handlers[tool_name](params or {})
                return {"result": result}
            except Exception as e:
                logger.error("Tool %s failed: %s", tool_name, e)
                return {"error": str(e)}

        return {"error": f"Unknown method: {method}"}

    async def health_check(self) -> dict:
        return {
            "server": self.server_name,
            "version": self.server_version,
            "status": "healthy",
            "tools": list(self._tools.keys()),
        }
