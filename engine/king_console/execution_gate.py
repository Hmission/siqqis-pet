# -*- coding: utf-8 -*-
"""8099 执行分发与 agent_router gate（Shell SSOT）之间的桥接。

修改前置：变更 gate 解析或阻断策略时同步 tests/platform/test_execution_dispatch_gate.py。
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("king_console.execution_gate")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def parse_gate_json(stdout: str) -> Dict[str, Any]:
    """从 gate 标准输出解析 JSON（取最后一行可解析对象）。"""
    text = (stdout or "").strip()
    if not text:
        raise ValueError("empty gate stdout")
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    raise ValueError("no json object in gate stdout")


def _run_router_cmd(cmd: list, timeout_sec: float, cwd: Optional[Path] = None) -> Dict[str, Any]:
    """同步执行 agent_router 子命令并解析 JSON 输出（gate/route/return 共用）。"""
    root = cwd or _PROJECT_ROOT
    kwargs: Dict[str, Any] = {
        "cwd": str(root),
        "capture_output": True,
        "text": True,
        "timeout": timeout_sec,
    }
    if os.name == "nt":
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if creation:
            kwargs["creationflags"] = creation
    proc = subprocess.run(cmd, **kwargs)
    out = proc.stdout or ""
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        raise RuntimeError(
            f"router exit {proc.returncode}: {err[:500] if err else out[:500]}")
    return parse_gate_json(out)


def run_agent_router_gate(
    *,
    cwd: Optional[Path] = None,
    timeout_sec: float = 120.0,
) -> Dict[str, Any]:
    """同步执行 ``python scripts/agent/agent_router.py gate``，返回解析后的 JSON。"""
    root = cwd or _PROJECT_ROOT
    cmd = [sys.executable, str(root / "scripts" / "agent" / "agent_router.py"), "gate"]
    return _run_router_cmd(cmd, timeout_sec, root)


def run_agent_router_route(
    agent_id: str,
    *,
    context: str = "",
    cwd: Optional[Path] = None,
    timeout_sec: float = 120.0,
) -> Dict[str, Any]:
    """W11（ADR-0388 契约 §四）：执行手三拍之 route——激活 cursor-driver 并取 activation/trace。

    gate 拒绝执行的条件为“须先 route 成功并使专工进入 agent_active”——故 route 必须先于 gate 复核。
    """
    root = cwd or _PROJECT_ROOT
    cmd = [sys.executable, str(root / "scripts" / "agent" / "agent_router.py"),
           "route", "--agent", str(agent_id or "cursor-driver")]
    ctx = str(context or "").strip()
    if ctx:
        cmd.extend(["--context", ctx[:200]])
    return _run_router_cmd(cmd, timeout_sec, root)


def run_agent_router_return(
    status: str,
    *,
    activation_id: str = "",
    cwd: Optional[Path] = None,
    timeout_sec: float = 60.0,
) -> Dict[str, Any]:
    """W11（契约 §四）：执行手三拍之 return——按执行结果归航（带 activation）。

    status 三态：success / failed / partial。
    """
    root = cwd or _PROJECT_ROOT
    st = status if status in ("success", "failed", "partial") else "failed"
    cmd = [sys.executable, str(root / "scripts" / "agent" / "agent_router.py"),
           "return", "--status", st]
    act = str(activation_id or "").strip()
    if act:
        cmd.extend(["--activation-id", act])
    return _run_router_cmd(cmd, timeout_sec, root)


def dispatch_allowed_by_gate(gate_data: Dict[str, Any]) -> Tuple[bool, str]:
    """若 execution_guard.allow_execute 为 False，则 HTTP 分发应拒绝（与 thinking_loop 对齐）。"""
    guard = gate_data.get("execution_guard")
    if not isinstance(guard, dict):
        return True, ""
    if guard.get("allow_execute") is False:
        reason = str(guard.get("reason") or "execution_not_allowed")
        return False, reason
    return True, ""


def gate_enforcement_enabled() -> bool:
    v = (os.environ.get("SIQQIS_8099_DISPATCH_GATE_ENFORCED") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")
