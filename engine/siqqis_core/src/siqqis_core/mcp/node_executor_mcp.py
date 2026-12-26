# -*- D-SELF-DESC -*-
# module: siqqis_core.mcp.node_executor_mcp
# purpose: 节点执行器 MCP Server — execute_node
# modify_preconditions:
#   - 读取 contracts/node_executor.py 了解契约
# constraints:
#   - 当前所有节点类型共用一个 MCP Server，Phase 3 可按类型拆分
"""
节点执行器 MCP Server

暴露 execute_node 工具。每个节点类型未来可拆为独立 MCP Server。
"""

from __future__ import annotations

from siqqis_core.mcp.base_mcp_server import MCPServerBase, ToolDefinition

try:
    from contracts.node_executor import NodeExecutionRequest
except ImportError:
    NodeExecutionRequest = None

__siqqis_core_manifest__ = {
    "dimension": "execution",
    "capabilities": [
        {
            "id": "mcp_node_executor",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/mcp/node_executor_mcp.py"},
            "upstream": ["siqqis_core/src/siqqis_core/mcp/base_mcp_server.py"],
            "downstream": [],
        }
    ],
}


class NodeExecutorMCPServer(MCPServerBase):
    server_name = "node-executor"

    def _setup_tools(self):
        self.register_tool(
            ToolDefinition(
                name="execute_node",
                description="执行单个节点",
                input_schema=NodeExecutionRequest.model_json_schema(),
            ),
            self._execute_node,
        )

    async def _execute_node(self, params: dict) -> dict:
        from services.di_container import get_node_executor_facade

        facade = get_node_executor_facade()
        request = NodeExecutionRequest(**params)
        response = await facade.execute(request)
        return response.model_dump()
