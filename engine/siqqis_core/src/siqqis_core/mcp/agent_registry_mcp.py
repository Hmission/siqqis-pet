# -*- D-SELF-DESC -*-
# module: siqqis_core.mcp.agent_registry_mcp
# purpose: 智能体注册中心 MCP Server — list_nodes / get_node
# modify_preconditions:
#   - 读取 contracts/agent_registry.py 了解契约
# constraints:
#   - 适配 agents.agent_registry 的 AgentNodeDefinition 结构
"""
智能体注册中心 MCP Server

暴露 list_nodes / get_node 工具。
"""

from __future__ import annotations

from siqqis_core.mcp.base_mcp_server import MCPServerBase, ToolDefinition

__siqqis_core_manifest__ = {
    "dimension": "execution",
    "capabilities": [
        {
            "id": "mcp_agent_registry",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/mcp/agent_registry_mcp.py"},
            "upstream": ["siqqis_core/src/siqqis_core/mcp/base_mcp_server.py"],
            "downstream": [],
        }
    ],
}


class AgentRegistryMCPServer(MCPServerBase):
    server_name = "agent-registry"

    def _setup_tools(self):
        self.register_tool(
            ToolDefinition(
                name="list_nodes",
                description="列出所有注册的节点定义",
                input_schema={
                    "type": "object",
                    "properties": {"category": {"type": "string"}},
                },
            ),
            self._list_nodes,
        )
        self.register_tool(
            ToolDefinition(
                name="get_node",
                description="获取指定节点定义",
                input_schema={
                    "type": "object",
                    "properties": {"node_type": {"type": "string"}},
                    "required": ["node_type"],
                },
            ),
            self._get_node,
        )

    async def _list_nodes(self, params: dict) -> dict:
        from agents.agent_registry import agent_registry, AgentCategory

        category = params.get("category")
        if category:
            try:
                cat = AgentCategory(category)
                nodes = agent_registry.get_by_category(cat)
            except ValueError:
                nodes = agent_registry.get_all()
        else:
            nodes = agent_registry.get_all()
        return {
            "nodes": [
                {
                    "node_type": n.node_type_id,
                    "display_name": n.name,
                    "category": n.category.value,
                }
                for n in nodes
            ]
        }

    async def _get_node(self, params: dict) -> dict:
        from agents.agent_registry import agent_registry

        node = agent_registry.get(params["node_type"])
        if not node:
            return {"error": f"Node not found: {params['node_type']}"}
        return {
            "node_type": node.node_type_id,
            "display_name": node.name,
            "category": node.category.value,
        }
