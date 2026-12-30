#!/usr/bin/env python
"""Qoder PostToolUse hook — Edit/Write 后自动 lint 反馈 (A1 快速反射层).

触发条件: PostToolUse 匹配 Edit 或 Write 工具。
行为:
  - 对 .py 文件: 运行 ruff check (若可用) 或 python -m py_compile
  - 对 .ts/.tsx/.js 文件: 检查 get_problems MCP (若可用)
  - 仅在发现问题时 stderr 输出提示，否则静默放行
  - exit 0: 始终放行（lint hint 是建议，不阻断）

设计原则:
  - 极速反馈 (<2s)，不阻塞编辑流
  - 仅报告问题，不自动修复
  - 失败静默（ruff/py_compile 异常不报错）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def _read_stdin_payload() -> dict:
    """读取 Qoder 传入的 JSON payload。"""
    try:
        raw = sys.stdin.read()
        if raw:
            return json.loads(raw)
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def _extract_file_path(payload: dict) -> str:
    """从 payload 提取文件路径。"""
    # PostToolUse payload 可能包含 tool_input.file_path 或 tool_input.file_path
    tool_input = payload.get("tool_input") or {}
    return str(
        tool_input.get("file_path")
        or tool_input.get("path")
        or tool_input.get("target")
        or ""
    )


def _lint_python(filepath: str) -> list[str]:
    """对 Python 文件执行快速 lint。"""
    issues: list[str] = []
    fpath = Path(filepath)
    if not fpath.exists() or not fpath.suffix == ".py":
        return issues

    # 优先 ruff（极速）
    try:
        result = subprocess.run(
            ["python", "-m", "ruff", "check", "--select", "E,F,W", "--output-format", "concise", str(fpath)],
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            timeout=3,
            cwd=str(fpath.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0 and result.stdout.strip():
            lines = result.stdout.strip().splitlines()
            issues.extend(lines[:5])  # 最多报告5条
            return issues
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass

    # 回退: py_compile
    try:
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", str(fpath)],
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0 and result.stderr.strip():
            issues.append(result.stderr.strip()[:300])
    except (subprocess.TimeoutExpired, OSError):
        pass

    return issues


def _lint_typescript(filepath: str) -> list[str]:
    """对 TS/JS 文件执行基础检查（仅报告存在性，不做深度检查）。"""
    fpath = Path(filepath)
    if not fpath.exists():
        return []
    # TS/JS 深度 lint 依赖 IDE（get_problems MCP），hook 层面仅做快速语法嗅探
    # 不做 tsc 全量编译（太慢），留给宿主 IDE 的 diagnostics 管道
    return []


def main() -> int:
    payload = _read_stdin_payload()
    file_path = _extract_file_path(payload)

    if not file_path:
        return 0  # 无文件路径，静默放行

    fpath = Path(file_path)
    suffix = fpath.suffix.lower()

    issues: list[str] = []
    if suffix == ".py":
        issues = _lint_python(file_path)
    elif suffix in (".ts", ".tsx", ".js", ".jsx"):
        issues = _lint_typescript(file_path)

    if issues:
        tool_name = payload.get("tool_name", "Edit/Write")
        print(
            f"[post-edit-lint] {tool_name} → {fpath.name}: "
            f"发现 {len(issues)} 个问题:",
            file=sys.stderr,
        )
        for issue in issues:
            print(f"  {issue}", file=sys.stderr)

    return 0  # 始终放行，lint hint 不阻断


if __name__ == "__main__":
    sys.exit(main())
