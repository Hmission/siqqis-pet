"""
硅炁街道委员会 Tool-Calling 工具包。

提供：
- TOOL_DEFS: 豆包 Function Calling schema（注入 llm_body["tools"]）
- dispatch_tool(name, args): 根据工具名调度执行
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict

from .tool_defs import TOOL_DEFS
from .file_ops import read_file, list_dir, write_file, edit_file
from .search_ops import grep_search, glob_find
from .shell_ops import shell_exec
from .git_ops import git_ops
from .script_runner import run_script
from .agent_skill import read_agent_skill, list_agents
from .inbox_writer import submit_to_inbox
from .knowledge_base import query_knowledge_base
from .graph_query import query_knowledge_graph
from .doc_index_ops import search_doc_index
from .gate_snapshot import agent_router_gate_snapshot
from .canvas_ops import canvas_get_state, canvas_apply_ops, canvas_create_flow

# Graph4LLM 工具 — 从项目根 tools/ 导入（避免与 king_console/tools/ 包名冲突）
import sys as _sys, importlib as _importlib
from pathlib import Path as _Path
_root_tools = str(_Path(__file__).resolve().parent.parent.parent / "tools")
if _root_tools not in _sys.path:
    _sys.path.insert(0, _root_tools)
graph_retrieve = _importlib.import_module("graph_retriever_tool").graph_retrieve
workflow_graph_query = _importlib.import_module("workflow_graph_tool").workflow_graph_query
_sys.path.remove(_root_tools)

logger = logging.getLogger("king_console.tools")

# ── 工具注册表 ────────────────────────────────────────────
_TOOL_REGISTRY: Dict[str, callable] = {
    "read_file": lambda args: read_file(args.get("path", "")),
    "list_dir": lambda args: list_dir(args.get("path", "")),
    "write_file": lambda args: write_file(
        args.get("path", ""), args.get("content", ""), args.get("create_dirs", False)
    ),
    "edit_file": lambda args: edit_file(
        args.get("path", ""), args.get("old_string", ""), args.get("new_string", "")
    ),
    "grep_search": lambda args: grep_search(
        args.get("pattern", ""), args.get("glob_filter", ""), args.get("max_results", 50)
    ),
    "glob_find": lambda args: glob_find(
        args.get("pattern", ""), args.get("max_results", 50)
    ),
    "shell_exec": lambda args: shell_exec(
        args.get("command", ""), args.get("working_dir", "")
    ),
    "git_ops": lambda args: git_ops(
        args.get("action", ""), args.get("message", ""), args.get("file_path", "")
    ),
    "run_governance_check": lambda args: run_script(
        args.get("script", ""), args.get("mode", "quick")
    ),
    "read_agent_skill": lambda args: read_agent_skill(args.get("agent_id", "")),
    "submit_to_inbox": lambda args: submit_to_inbox(
        title=args.get("title", ""),
        body=args.get("body", ""),
        priority=args.get("priority", "normal"),
        agent_id=args.get("agent_id", ""),
    ),
    "query_knowledge_base": lambda args: query_knowledge_base(
        topic=args.get("topic", ""),
    ),
    "query_knowledge_graph": lambda args: query_knowledge_graph(
        action=args.get("action", ""),
        target=args.get("target", ""),
    ),
    "search_doc_index": lambda args: search_doc_index(
        args.get("pattern", ""),
        max_lines=int(args.get("max_lines", 40) or 40),
    ),
    "agent_router_gate_snapshot": lambda args: agent_router_gate_snapshot(),
    "graph_retrieve": lambda args: graph_retrieve(
        query=args.get("query", ""),
        top_k=int(args.get("top_k", 5) or 5),
        mode=args.get("mode", "fusion"),
    ),
    "workflow_graph_query": lambda args: workflow_graph_query(
        action=args.get("action", "stats"),
        query=args.get("query", ""),
        min_similarity=float(args.get("min_similarity", 0.3) or 0.3),
        top_k=int(args.get("top_k", 5) or 5),
    ),
    # ── 画布工具面（SIQQIS_CORE 移植 v0.2）────────
    "canvas_get_state": lambda args: canvas_get_state(),
    "canvas_apply_ops": lambda args: canvas_apply_ops(args.get("ops") or []),
    "canvas_create_flow": lambda args: canvas_create_flow(
        args.get("prompt", ""),
        args.get("title", ""),
        args.get("mode", "image"),
        float(args.get("x", 0) or 0),
        float(args.get("y", 0) or 0),
    ),
}


def dispatch_tool(name: str, arguments: Dict[str, Any]) -> str:
    """调度工具执行，返回 JSON 字符串结果。

    Args:
        name: 工具名称（如 "read_file"）
        arguments: 工具参数字典

    Returns:
        JSON 字符串，供 role="tool" 消息使用。
    """
    handler = _TOOL_REGISTRY.get(name)
    if handler is None:
        result = {"ok": False, "error": f"未知工具: {name}"}
        logger.warning("未知工具调用: %s", name)
    else:
        try:
            logger.info("执行工具: %s(%s)", name, json.dumps(arguments, ensure_ascii=False)[:200])
            result = handler(arguments)
        except Exception as e:
            result = {"ok": False, "error": f"工具执行异常: {e}"}
            logger.error("工具 %s 执行异常: %s", name, e, exc_info=True)

    return json.dumps(result, ensure_ascii=False, default=str)


__all__ = ["TOOL_DEFS", "dispatch_tool"]
