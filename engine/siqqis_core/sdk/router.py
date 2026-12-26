"""SIQQIS_CORE SDK Router — agent_router.py CLI 的 Python API 封装

全部基于 subprocess 调 agent_router.py 做后端，不重复实现 LED 调度逻辑。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from siqqis_core.sdk.types import AgentInfo, ManifestDict, ReturnResult, RouteResult

# 默认 agent_router.py 路径（相对于包所在仓库根目录）
_SCRIPT_DIR = Path(__file__).resolve().parents[2] / "scripts" / "agent" / "agent_router.py"

# session_id 缓存（模块级单例）
_SESSION_ID: str | None = None


def _ensure_router_script() -> Path:
    if not _SCRIPT_DIR.exists():
        raise FileNotFoundError(f"agent_router.py 未找到: {_SCRIPT_DIR}")
    return _SCRIPT_DIR


def _resolve_session_id(session_id: str | None) -> str:
    global _SESSION_ID
    if session_id:
        _SESSION_ID = session_id
        return session_id
    if _SESSION_ID:
        return _SESSION_ID
    env = os.environ.get("DWS_SESSION")
    if env:
        _SESSION_ID = env
        return env
    raise ValueError("session_id 未设置：显式传入或设置 DWS_SESSION 环境变量")


def _run_cli(*args: str) -> Dict[str, Any]:
    """运行 agent_router.py CLI 并解析输出 JSON"""
    script = _ensure_router_script()
    try:
        r = subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error_code": "E003", "error_message": "CLI 执行超时（30s）"}
    except Exception as e:
        return {"ok": False, "error_code": "E003", "error_message": f"CLI 执行异常: {e}"}

    if r.returncode != 0:
        return {
            "ok": False,
            "error_code": "E003",
            "error_message": f"CLI exit {r.returncode}: {r.stderr.strip() or r.stdout.strip()}",
        }

    # 尝试解析 JSON 输出（跳过非 JSON 头几行）
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue

    return {
        "ok": False,
        "error_code": "E005",
        "error_message": f"CLI 未输出 JSON: {r.stdout[:300]}",
    }


def route(
    agent_id: str,
    context: str,
    session_id: str | None = None,
) -> RouteResult:
    """路由激活 — 对应 agent_router.py route 子命令

    参数:
        agent_id: 目标专工 ID
        context: 路由上下文描述
        session_id: 可选，默认从 DWS_SESSION 环境变量读

    返回:
        RouteResult: {ok, activation_id, agent_name, agent_id, error_code, error_message}
    """
    sid = _resolve_session_id(session_id)
    raw = _run_cli("route", "--agent", agent_id, "--context", context, "--session-id", sid)

    if raw.get("ok"):
        return RouteResult(
            ok=True,
            activation_id=raw.get("activation_id"),
            agent_name=raw.get("agent_name"),
            agent_id=raw.get("agent_id"),
        )
    return RouteResult(
        ok=False,
        error_code=raw.get("error_code", "E003"),
        error_message=raw.get("error_message", "route failed"),
    )


def return_activation(
    activation_id: str,
    status: str = "done",
    session_id: str | None = None,
) -> ReturnResult:
    """返回激活 — 对应 agent_router.py return 子命令

    参数:
        activation_id: route 返回的激活 ID
        status: 完成状态（done / failed / partial）
        session_id: 可选，默认从 DWS_SESSION 环境变量读

    返回:
        ReturnResult: {ok, error_code, error_message}
    """
    sid = _resolve_session_id(session_id)
    raw = _run_cli("return", "--activation-id", activation_id, "--status", status, "--session-id", sid)

    if raw.get("ok"):
        return ReturnResult(ok=True)
    return ReturnResult(
        ok=False,
        error_code=raw.get("error_code", "E003"),
        error_message=raw.get("error_message", "return failed"),
    )


def list_agents(session_id: str | None = None) -> List[AgentInfo]:
    """列出可用专工 — 对应 agent_router.py list 子命令

    参数:
        session_id: 可选

    返回:
        专工列表（可能为空）
    """
    sid = _resolve_session_id(session_id)
    raw = _run_cli("list", "--session-id", sid)

    agents: List[AgentInfo] = []
    items = raw.get("agents", raw.get("routing_table", []))
    if isinstance(items, list):
        for a in items:
            agents.append(
                AgentInfo(
                    agent_id=a.get("agent_id", a.get("id", "")),
                    name=a.get("name", ""),
                    description=a.get("description", ""),
                    keywords=a.get("keywords", []),
                )
            )
    return agents


def manifest(session_id: str | None = None) -> ManifestDict:
    """获取路由清单 — 对应 agent_router.py manifest 子命令

    参数:
        session_id: 可选

    返回:
        ManifestDict: {ok, agent_count, routing_table, raw, error_code, error_message}
    """
    sid = _resolve_session_id(session_id)
    raw = _run_cli("manifest", "--session-id", sid)

    if not raw.get("ok", False):
        return ManifestDict(
            ok=False,
            error_code=raw.get("error_code", "E003"),
            error_message=raw.get("error_message", "manifest failed"),
        )

    routing_table: List[AgentInfo] = []
    table = raw.get("routing_table", raw.get("agents", []))
    if isinstance(table, list):
        for a in table:
            routing_table.append(
                AgentInfo(
                    agent_id=a.get("agent_id", a.get("id", "")),
                    name=a.get("name", ""),
                    description=a.get("description", ""),
                    keywords=a.get("keywords", []),
                )
            )

    return ManifestDict(
        ok=True,
        agent_count=len(routing_table),
        routing_table=routing_table,
        raw=raw,
    )
