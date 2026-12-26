"""SIQQIS_CORE SDK — route/return/manifest/list 的 Python API 封装

基于 agent_router.py CLI 的编程式调用接口，供第三方代码 / CI/CD / MCP 工具使用。

用法：
    from siqqis_core.sdk import route, return_activation, list_agents, manifest, AgentHandle

    result = route("nv-yao", "执行日扫", session_id="my-session")
    agents = list_agents()
    m = manifest()

    with AgentHandle("nv-yao", "分析日志") as handle:
        activation_id = handle.activation_id
        # ... 业务逻辑 ...
"""

from siqqis_core.sdk.router import route, return_activation, list_agents, manifest
from siqqis_core.sdk.agent import AgentHandle
from siqqis_core.sdk.types import RouteResult, ReturnResult, AgentInfo, ManifestDict

__all__ = [
    "route",
    "return_activation",
    "list_agents",
    "manifest",
    "AgentHandle",
    "RouteResult",
    "ReturnResult",
    "AgentInfo",
    "ManifestDict",
]
