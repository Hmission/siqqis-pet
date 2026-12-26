"""
只读门禁快照：运行 agent_router gate，解析 JSON，返回摘要字段（不执行 session_init）。
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger("king_console.tools.gate_snapshot")

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _parse_router_stdout(raw: str) -> Dict[str, Any]:
    """解析 agent_router 输出，容忍前置日志行（与 thinking_loop 同源策略）。"""
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty router output")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if not line.startswith("{"):
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])

    raise ValueError("router output does not contain valid JSON")


def agent_router_gate_snapshot() -> Dict[str, Any]:
    """子进程只读调用 gate；返回 announcement / session_contract 等，供问答引用。"""
    script = BASE_DIR / "scripts" / "agent" / "agent_router.py"
    if not script.is_file():
        return {"ok": False, "error": f"agent_router 不存在: {script}"}

    try:
        proc = subprocess.run(
            [sys.executable, str(script), "gate"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=45,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "gate 调用超时(>45s)"}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}

    raw = (proc.stdout or "").strip()
    if not raw:
        err = (proc.stderr or "").strip()[:500]
        return {"ok": False, "error": "gate 无 stdout", "stderr_preview": err}

    try:
        full = _parse_router_stdout(raw)
    except Exception as e:
        logger.warning("gate_snapshot parse: %s", e)
        return {
            "ok": False,
            "error": f"解析 gate JSON 失败: {e}",
            "raw_preview": raw[:400],
        }

    slim: Dict[str, Any] = {
        "ok": True,
        "gate": full.get("gate"),
        "announcement": full.get("announcement"),
        "observability_identity": full.get("observability_identity"),
        "session_contract": full.get("session_contract"),
        "next_action": full.get("next_action"),
        "specialist_decision": full.get("specialist_decision"),
        "note": "此为观测快照，不替代 Cursor 内 Shell gate；不自动执行 session_init.env_cmd",
    }
    return slim


