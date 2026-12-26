"""执行器契约注册表 — 从 AgentRegistry 提取输入/输出 Schema"""
from typing import Dict, Any, Optional


def get_executor_input_schema(node_type_id: str) -> Optional[Dict[str, Any]]:
    """查询执行器的输入 Schema。
    从 AgentRegistry 动态提取，不硬编码。
    """
    try:
        from agents.agent_registry import get_registry
        registry = get_registry()
        node_def = registry.get(node_type_id)
        if not node_def:
            return None
        required = [(getattr(p, "semantic_name", None) or p.name) for p in node_def.input_ports if p.required]
        optional = [(getattr(p, "semantic_name", None) or p.name) for p in node_def.input_ports if not p.required]
        types = {
            (getattr(p, "semantic_name", None) or p.name): (
                p.port_type.value if hasattr(p.port_type, 'value') else str(p.port_type)
            )
            for p in node_def.input_ports
        }
        return {"required": required, "optional": optional, "types": types}
    except Exception:
        return None


def get_executor_output_schema(node_type_id: str) -> Optional[Dict[str, Any]]:
    """查询执行器的输出 Schema。"""
    try:
        from agents.agent_registry import get_registry
        registry = get_registry()
        node_def = registry.get(node_type_id)
        if not node_def:
            return None
        return {
            "ports": [
                {
                    "name": getattr(p, "semantic_name", None) or p.name,
                    "type": p.port_type.value if hasattr(p.port_type, 'value') else str(p.port_type),
                }
                for p in node_def.output_ports
            ]
        }
    except Exception:
        return None
