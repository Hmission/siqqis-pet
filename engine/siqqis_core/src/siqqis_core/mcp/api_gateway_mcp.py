# -*- D-SELF-DESC -*-
# module: siqqis_core.mcp.api_gateway_mcp
# purpose: API 网关 MCP Server — execute_api / gateway_health
# modify_preconditions:
#   - 读取 contracts/api_gateway.py 了解契约
# constraints:
#   - TODO: Phase 3 - full protocol adaptation to api_gateway.gateway
"""
API 网关 MCP Server

暴露 execute_api / gateway_health 工具。
"""

from __future__ import annotations

from siqqis_core.mcp.base_mcp_server import MCPServerBase, ToolDefinition

try:
    from contracts.api_gateway import APIRequest
except ImportError:
    APIRequest = None

__siqqis_core_manifest__ = {
    "dimension": "execution",
    "capabilities": [
        {
            "id": "mcp_api_gateway",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/mcp/api_gateway_mcp.py"},
            "upstream": ["siqqis_core/src/siqqis_core/mcp/base_mcp_server.py"],
            "downstream": [],
        }
    ],
}


class APIGatewayMCPServer(MCPServerBase):
    server_name = "api-gateway"

    def _setup_tools(self):
        self.register_tool(
            ToolDefinition(
                name="execute_api",
                description="执行外部 API 调用",
                input_schema=APIRequest.model_json_schema(),
            ),
            self._execute_api,
        )
        self.register_tool(
            ToolDefinition(
                name="gateway_health",
                description="检查 API 网关健康状态",
                input_schema={
                    "type": "object",
                    "properties": {"config_id": {"type": "string"}},
                },
            ),
            self._health,
        )

    async def _execute_api(self, params: dict) -> dict:
        # Bridge to existing gateway
        # TODO: Phase 3 - full protocol adaptation
        request = APIRequest(**params)
        return {"status": "bridge-mode", "config_id": request.config_id}

    async def _health(self, params: dict) -> dict:
        return {"status": "healthy", "config_id": params.get("config_id", "unknown")}
