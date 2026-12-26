"""
SIQQIS_CORE MCP Server 层

每个核心模块封装为 MCP Server，暴露标准 JSON-RPC 2.0 接口。
当前阶段：进程内直调。Phase 3+：可切换为 stdio/HTTP 传输。
"""
