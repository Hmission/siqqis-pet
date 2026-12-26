# -*- D-SELF-DESC -*-
# module: siqqis_core.mcp.workflow_engine_mcp
# purpose: 工作流引擎 MCP Server — execute/cancel/get_status
# modify_preconditions:
#   - 读取 contracts/workflow_engine.py 了解契约
#   - 读取 services/workflow_engine_facade.py 了解门面
# constraints:
#   - MCP Server 只做协议适配，业务逻辑在门面中
"""
工作流引擎 MCP Server

暴露 execute_workflow / cancel_execution / get_status 三个工具。
"""

from __future__ import annotations

from siqqis_core.mcp.base_mcp_server import MCPServerBase, ToolDefinition

try:
    from contracts.workflow_engine import (
        ExecuteWorkflowRequest,
        ExecutionStatus,
    )
except ImportError:
    ExecuteWorkflowRequest = None
    ExecutionStatus = None

__siqqis_core_manifest__ = {
    "dimension": "execution",
    "capabilities": [
        {
            "id": "mcp_workflow_engine",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/mcp/workflow_engine_mcp.py"},
            "upstream": ["siqqis_core/src/siqqis_core/mcp/base_mcp_server.py"],
            "downstream": [],
        }
    ],
}


class WorkflowEngineMCPServer(MCPServerBase):
    server_name = "workflow-engine"

    def _setup_tools(self):
        self.register_tool(
            ToolDefinition(
                name="execute_workflow",
                description="执行工作流",
                input_schema=ExecuteWorkflowRequest.model_json_schema(),
            ),
            self._execute_workflow,
        )
        self.register_tool(
            ToolDefinition(
                name="cancel_execution",
                description="取消执行",
                input_schema={
                    "type": "object",
                    "properties": {"execution_id": {"type": "string"}},
                },
            ),
            self._cancel_execution,
        )
        self.register_tool(
            ToolDefinition(
                name="get_execution_status",
                description="查询执行状态",
                input_schema={
                    "type": "object",
                    "properties": {"execution_id": {"type": "string"}},
                },
            ),
            self._get_status,
        )

    async def _execute_workflow(self, params: dict) -> dict:
        from services.di_container import get_workflow_engine_facade

        facade = get_workflow_engine_facade()
        request = ExecuteWorkflowRequest(**params)
        response = await facade.execute(request)
        return response.model_dump()

    async def _cancel_execution(self, params: dict) -> dict:
        from services.di_container import get_workflow_engine_facade

        facade = get_workflow_engine_facade()
        success = await facade.cancel(params["execution_id"])
        return {"success": success}

    async def _get_status(self, params: dict) -> dict:
        from services.di_container import get_workflow_engine_facade

        facade = get_workflow_engine_facade()
        status = await facade.get_status(params["execution_id"])
        return {"status": status.value}
