"""
受控 Shell 执行工具 — 白名单命令族 + 超时 + 输出截断。

安全设计：只允许预定义的命令前缀，拒绝任意命令执行。
"""
from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

from .sandbox import BASE_DIR

TIMEOUT_SECONDS = 30
MAX_STDOUT = 8000
MAX_STDERR = 2000

# 允许的命令前缀白名单
ALLOWED_PREFIXES = [
    "python ",
    "pip ",
    "npm ",
    "node ",
    "git ",
    "rg ",
    "curl ",
    "dir ",
    "type ",
    "echo ",
    "mkdir ",
    "copy ",
    "move ",
    "del ",
    "ren ",
    # 项目特定脚本
    "python scripts/",
    "python king_console/",
    "python api_gateway/",
    "python services/",
    "python tests/",
]

# 绝对禁止的危险模式
BLOCKED_PATTERNS = [
    "rm -rf /",
    "format ",
    "shutdown",
    "taskkill",
    "> /dev/null",
    "| rm ",
    "&& rm ",
    "powershell -enc",
    "Invoke-WebRequest",
    "Start-Process",
    ".cursor/rules",
    ".git/",
]


def shell_exec(command: str, working_dir: str = "") -> Dict[str, Any]:
    """执行受控的 Shell 命令。

    Args:
        command: 要执行的命令（必须匹配白名单前缀）
        working_dir: 工作目录（相对于项目根，为空则使用项目根）
    """
    if not command or not command.strip():
        return {"ok": False, "error": "命令不能为空"}

    command = command.strip()

    for blocked in BLOCKED_PATTERNS:
        if blocked.lower() in command.lower():
            return {"ok": False, "error": f"命令包含禁止模式: {blocked}"}

    if not any(command.lower().startswith(prefix.lower()) for prefix in ALLOWED_PREFIXES):
        return {
            "ok": False,
            "error": f"命令不在白名单中。允许的前缀: {', '.join(p.strip() for p in ALLOWED_PREFIXES[:8])}...",
        }

    cwd = BASE_DIR
    if working_dir:
        cwd = BASE_DIR / working_dir.strip().lstrip("/")
        if not cwd.exists():
            return {"ok": False, "error": f"工作目录不存在: {working_dir}"}

    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            cwd=str(cwd), shell=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        stdout = result.stdout
        stderr = result.stderr
        stdout_truncated = len(stdout) > MAX_STDOUT
        stderr_truncated = len(stderr) > MAX_STDERR
        if stdout_truncated:
            stdout = stdout[:MAX_STDOUT] + f"\n... [截断，原始 {len(result.stdout)} 字符]"
        if stderr_truncated:
            stderr = stderr[:MAX_STDERR] + f"\n... [截断]"

        return {
            "ok": result.returncode == 0,
            "command": command,
            "returncode": result.returncode,
            "stdout": stdout,
            "stderr": stderr.strip() if stderr.strip() else "",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"命令超时（>{TIMEOUT_SECONDS}秒）", "command": command}
    except Exception as e:
        return {"ok": False, "error": f"执行失败: {e}", "command": command}
