"""8099 执行主权投影：统一入口契约、上下文包、宿主健康与时间线。

修改前置条件:
- 变更字段前同步检查 king_console/server_execution.py 与前端 ExecPanel 消费
- 变更时间线语义前同步 tests/platform/test_8099_execution_projection.py

修改约束:
- 这里只做投影与裁剪，不引入第二套 gate/route 真相源
- 所有输出必须容忍缺字段与旧状态文件
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


def _clean_prompt_preview(text: Any, *, limit: int = 240) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    clean = re.sub(r"\s*---\s*【执行日志要求】[\s\S]*", "", raw).strip()
    return clean[:limit]


def _normalize_actor_identity(payload: Any, fallback: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    actor = payload if isinstance(payload, dict) else {}
    fb = fallback or {}
    return {
        "agent_id": actor.get("agent_id") or fb.get("agent_id") or "",
        "agent_name": actor.get("agent_name") or fb.get("agent_name") or "",
        "agent_self": actor.get("agent_self") or fb.get("agent_self") or "",
        "activation_id": actor.get("activation_id") or fb.get("activation_id") or "",
        "trace_id": actor.get("trace_id") or fb.get("trace_id") or "",
        "session_id": actor.get("session_id") or fb.get("session_id") or "",
        "posture": actor.get("posture") or fb.get("posture") or "",
        "source": actor.get("source") or fb.get("source") or "",
    }


def _normalize_guard(payload: Any) -> Dict[str, Any]:
    guard = payload if isinstance(payload, dict) else {}
    return {
        "allow_execute": bool(guard.get("allow_execute")) if "allow_execute" in guard else None,
        "allow_route": bool(guard.get("allow_route")) if "allow_route" in guard else None,
        "required_posture": str(guard.get("required_posture") or ""),
        "reason": str(guard.get("reason") or ""),
        "governance_stage": str(guard.get("governance_stage") or ""),
    }


def build_context_packet(task: Dict[str, Any], gate_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    gate_data = gate_data if isinstance(gate_data, dict) else {}
    scope = [str(x) for x in (task.get("scope") or []) if str(x).strip()]
    guard = _normalize_guard(gate_data.get("execution_guard"))
    actor = _normalize_actor_identity(
        gate_data.get("actor_identity"),
        {
            "agent_id": task.get("agent_id"),
            "agent_name": task.get("agent_name"),
            "activation_id": task.get("activation_id"),
            "trace_id": task.get("trace_id"),
            "session_id": gate_data.get("session_id"),
            "source": "dispatch_task",
        },
    )
    packet = {
        "_type": "context_packet",
        "source_entry": str(task.get("source_entry") or "execution_dispatch"),
        "task_preview": _clean_prompt_preview(task.get("prompt")),
        "scope": scope[:12],
        "scope_count": len(scope),
        "conversation_id": str(task.get("conversation_id") or ""),
        "execution_host_requested": str(task.get("execution_host") or "ide"),
        "headless_fallback_ide": bool(task.get("headless_fallback_ide", True)),
        "gate_posture": str(gate_data.get("gate") or ""),
        "gate_hint": str(
            (gate_data.get("brief") or {}).get("human_brief")
            if isinstance(gate_data.get("brief"), dict)
            else gate_data.get("hint") or ""
        ),
        "execution_guard": guard,
        "actor_identity": actor,
    }
    return packet


def build_entry_contract(
    *,
    source_entry: str,
    execution_host: str = "",
    gate_data: Optional[Dict[str, Any]] = None,
    actor_identity: Optional[Dict[str, Any]] = None,
    route_bound: Optional[bool] = None,
    fallback_from_headless: bool = False,
) -> Dict[str, Any]:
    gate_data = gate_data if isinstance(gate_data, dict) else {}
    guard = _normalize_guard(gate_data.get("execution_guard"))
    actor = _normalize_actor_identity(
        actor_identity or gate_data.get("actor_identity"),
        {
            "session_id": gate_data.get("session_id"),
            "source": "entry_contract",
        },
    )
    if route_bound is None:
        route_bound = bool(actor.get("activation_id"))
    return {
        "_type": "entry_contract",
        "source_entry": str(source_entry or "execution_dispatch"),
        "execution_host": str(execution_host or ""),
        "gate_posture": str(gate_data.get("gate") or ""),
        "execution_guard": guard,
        "route_bound": bool(route_bound),
        "fallback_from_headless": bool(fallback_from_headless),
        "actor_identity": actor,
    }


def build_host_health(status: Dict[str, Any]) -> Dict[str, Any]:
    cli = status.get("cli") if isinstance(status, dict) else {}
    mcp = status.get("mcp") if isinstance(status, dict) else {}
    vscode = status.get("vscode") if isinstance(status, dict) else {}
    forwarder = status.get("forwarder") if isinstance(status, dict) else {}
    sdk = status.get("cursor_sdk_local") if isinstance(status, dict) else {}
    sdk = sdk if isinstance(sdk, dict) else {}
    return {
        "_type": "host_health",
        "cursor_cli_available": bool(cli.get("available")),
        "cursor_cli_path": str(cli.get("path") or ""),
        "agent_cli_available": bool(cli.get("agent_available")),
        "agent_cli_path": str(cli.get("agent_path") or ""),
        "agent_authenticated": bool(cli.get("agent_authenticated")),
        "mcp_available": bool(mcp.get("available")),
        "vscode_available": bool(vscode.get("available")),
        "ops_llm_available": bool(forwarder.get("llm_available")),
        "llm_candidate_count": int(forwarder.get("llm_candidate_count") or 0),
        "context_tokens": int(forwarder.get("context_tokens") or 0),
        "cursor_sdk_local_available": bool(sdk.get("available")),
        "cursor_sdk_api_key_configured": bool(sdk.get("api_key_configured")),
    }


def build_execution_timeline(state: Dict[str, Any], result: Dict[str, Any]) -> List[Dict[str, Any]]:
    state = state if isinstance(state, dict) else {}
    result = result if isinstance(result, dict) else {}
    items: List[Dict[str, Any]] = []

    entry = state.get("entry_contract") if isinstance(state.get("entry_contract"), dict) else result.get("entry_contract")
    if isinstance(entry, dict):
        guard = entry.get("execution_guard") if isinstance(entry.get("execution_guard"), dict) else {}
        gate_status = "blocked" if guard.get("allow_execute") is False else "ok"
        detail = str(guard.get("reason") or entry.get("gate_posture") or "")
        items.append({"stage": "gate", "status": gate_status, "label": "门禁", "detail": detail})

    actor = {}
    if isinstance(entry, dict) and isinstance(entry.get("actor_identity"), dict):
        actor = entry["actor_identity"]
    if result.get("returned_from") or actor.get("agent_name") or actor.get("agent_id"):
        actor_label = str(
            result.get("agent_name")
            or actor.get("agent_name")
            or result.get("returned_from")
            or actor.get("agent_id")
            or ""
        )
        route_status = "ok" if (entry or {}).get("route_bound") or result.get("activation_id") else "pending"
        items.append({"stage": "route", "status": route_status, "label": "路由", "detail": actor_label})

    exec_host = str(state.get("execution_host") or result.get("execution_host") or "")
    if exec_host or state.get("steps"):
        if state.get("active"):
            run_status = "running"
        elif state.get("final_status"):
            run_status = str(state.get("final_status"))
        else:
            run_status = "pending"
        detail = exec_host or "unknown"
        if state.get("current_step") and state.get("total_steps"):
            detail = f"{detail} · {state.get('current_step')}/{state.get('total_steps')}"
        items.append({"stage": "execution", "status": run_status, "label": "执行", "detail": detail})

    if state.get("fallback_from_headless"):
        items.append({"stage": "fallback", "status": "warn", "label": "回退", "detail": "headless → ide"})

    verify_mode = str(result.get("verification_mode") or "")
    if verify_mode:
        items.append({
            "stage": "validation",
            "status": str(result.get("verification_status") or "ok"),
            "label": "验收",
            "detail": str(result.get("verification_scope") or verify_mode),
        })

    if result.get("returned_at") or result.get("return_status"):
        items.append({
            "stage": "return",
            "status": str(result.get("return_status") or "ok"),
            "label": "回执",
            "detail": str(result.get("returned_at") or result.get("returned_from") or ""),
        })

    return items
