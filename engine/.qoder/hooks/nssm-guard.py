#!/usr/bin/env python
"""Qoder PreToolUse hook - NSSM bare-call guard (ADR-0226 extension).

Prevents AI agents from calling nssm.exe directly in the terminal, which causes:
  1. 0xc0000142 popup blocking (STATUS_DLL_INIT_FAILED intermittent)
  2. UTF-16LE stdout pollution (null bytes in pipeline)

All nssm operations MUST go through the Python toolchain:
  - Read ops (status/get/list)     -> scripts/ops/nssm_reg.py (zero nssm.exe)
  - Write ops (start/stop/restart) -> scripts/ops/nssm_path.py:run_nssm()
  - Config ops (set/AppExit/etc)   -> scripts/ops/nssm_config_apply.py

Enforcement logic:
  - nssm status|get|list NAME     -> BLOCK with rewriting guidance
  - nssm start|stop|restart NAME  -> BLOCK with rewriting guidance
  - nssm remove|install NAME      -> BLOCK + extra warning (destructive)
  - nssm set|reset NAME ...       -> BLOCK with rewriting guidance
  - python.*run_nssm|.*nssm_reg   -> ALLOW (already safe path)
  - Bypass: SIQQIS_SKIP_NSSM_GUARD=1 env var

Exit codes:
  0 = allow (tool call proceeds)
  2 = block (tool call denied with guidance + safe rewrite command)

Design principle: fail-open on any exception (hook never crash-blocks LLM).
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_guard_sys
    for _siqqis_guard_s in (_siqqis_guard_sys.stdout, _siqqis_guard_sys.stderr):
        if hasattr(_siqqis_guard_s, "reconfigure"):
            _siqqis_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
LOG_PATH = BASE_DIR / "logs" / "nssm_guard_audit.jsonl"
BYPASS_ENV = "SIQQIS_SKIP_NSSM_GUARD"

# ── Patterns for bare nssm invocations ──
# These trigger BLOCK because they bypass the Python toolchain

_NSSM_DESTRUCTIVE_PATTERNS = [
    # Service removal/install - DESTRUCTIVE, extra loud warning
    re.compile(r"\bnssm\s+(remove|install)\b", re.IGNORECASE),
]

_NSSM_WRITE_PATTERNS = [
    # Service lifecycle - must go through run_nssm for CREATE_NO_WINDOW
    re.compile(r"\bnssm\s+(start|stop|restart|continue|pause)\b", re.IGNORECASE),
    # Config write/revert
    re.compile(r"\bnssm\s+(set|reset)\b", re.IGNORECASE),
]

_NSSM_READ_PATTERNS = [
    # Read-only ops - should use nssm_reg (zero nssm.exe)
    re.compile(r"\bnssm\s+(status|get|list|dump)\b", re.IGNORECASE),
]

# ── Patterns that indicate SAFE toolchain usage ──
_SAFE_TOOLCHAIN_PATTERNS = [
    re.compile(r"run_nssm\(", re.IGNORECASE),
    re.compile(r"nssm_reg\.?py", re.IGNORECASE),
    re.compile(r"nssm_config_apply\.?py", re.IGNORECASE),
    re.compile(r"from\s+scripts\.ops\.nssm_", re.IGNORECASE),
    re.compile(r"import\s+scripts\.ops\.nssm_", re.IGNORECASE),
    re.compile(r"nssm_popup_killer", re.IGNORECASE),
    re.compile(r"nssm_path\.py", re.IGNORECASE),
    re.compile(r"nssm_path_isolation", re.IGNORECASE),
]


def _extract_tool_name(payload: dict) -> str | None:
    """Extract tool name from Qoder hook stdin event JSON."""
    for k in ("tool_name", "toolName", "name", "tool", "tool_use_id"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    nested = payload.get("tool") if isinstance(payload.get("tool"), dict) else None
    if isinstance(nested, dict):
        for k in ("name", "tool_name", "id"):
            v = nested.get(k)
            if isinstance(v, str) and v:
                return v
    return None


def _extract_command(payload: dict) -> str:
    """Extract bash command string from hook event payload."""
    tool_input = None
    for k in ("tool_input", "toolInput", "input", "arguments", "params"):
        v = payload.get(k)
        if isinstance(v, (dict, str)):
            tool_input = v
            break

    if isinstance(tool_input, dict):
        return str(tool_input.get("command", ""))
    elif isinstance(tool_input, str):
        return tool_input
    return ""


def _log_event(action: str, reason: str, cmd: str = "") -> None:
    """Append guard event to JSONL audit log."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "pid": os.getpid(),
            "action": action,
            "reason": reason,
            "cmd_snippet": cmd[:200] if cmd else "",
        }
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError:
        pass


def _allow(reason: str) -> None:
    """Exit 0 = allow tool call to proceed."""
    sys.exit(0)


def _deny(message: str, cmd: str = "") -> None:
    """Exit 2 = block tool call. Print safe alternative guidance to stderr."""
    _log_event("deny", message, cmd)

    # 指南针系统：使用共享库格式化
    sys.path.insert(0, str(BASE_DIR))
    from scripts.hooks.compass import format_compass_point

    note = format_compass_point(
        note_id="CP-046",
        location="裸 nssm 终端调用被拦截 — 存在 0xc0000142 弹窗 + UTF-16LE 污染风险",
        navigation="改用 Python 工具链：nssm_reg.py(读) / run_nssm()(写) / nssm_config_apply.py(配置)",
        deep_dive=[
            "scripts/ops/nssm_reg.py",
            "scripts/ops/nssm_path.py",
            "scripts/ops/nssm_config_apply.py",
            ".qoder/plans/nssm-0xc0000142-prevention-plan.md",
        ],
    )

    # 提取服务名（如果有）
    svc_match = re.search(r"\bnssm\s+\w+\s+(\S+)", cmd, re.IGNORECASE)
    svc_name = svc_match.group(1) if svc_match else "SERVICE_NAME"

    # 检测操作类型
    is_destructive = any(p.search(cmd) for p in _NSSM_DESTRUCTIVE_PATTERNS)
    is_write = any(p.search(cmd) for p in _NSSM_WRITE_PATTERNS)
    is_read = any(p.search(cmd) for p in _NSSM_READ_PATTERNS)

    guidance = (
        "[nssm-guard] BLOCKED: " + message + "\n"
        + note +
        "\n=== NSSM Safe Call Discipline (ADR-0226 extension) ===\n"
        "nssm.exe has known defects: 0xc0000142 popup + UTF-16LE stdout pollution.\n"
        "ALL nssm operations MUST use the Python toolchain.\n\n"
        "Safe alternatives:\n"
    )

    if is_read:
        guidance += (
            "  READ ops (status/get/list) -> nssm_reg.py (ZERO nssm.exe):\n"
            f"    python -c \"from scripts.ops.nssm_reg import nssm_status; print(nssm_status('{svc_name}'))\"\n"
            f"    python -c \"from scripts.ops.nssm_reg import nssm_get; print(nssm_get('{svc_name}','PARAM'))\"\n"
            f"    python -c \"from scripts.ops.nssm_reg import nssm_list; print(nssm_list())\"\n\n"
        )
    elif is_write:
        guidance += (
            "  WRITE ops (start/stop/restart) -> nssm_path.py:run_nssm():\n"
            f"    python -c \"from scripts.ops.nssm_path import run_nssm; r=run_nssm(['{cmd.split()[-2] if len(cmd.split())>=2 else 'start'}','{svc_name}']); print(r.stdout)\"\n\n"
        )
    elif is_destructive:
        guidance += (
            "  DESTRUCTIVE ops (remove/install) -> nssm_path.py:run_nssm() WITH CAUTION:\n"
            f"    python -c \"from scripts.ops.nssm_path import run_nssm; r=run_nssm(['{cmd.split()[-2] if len(cmd.split())>=2 else 'remove'}','{svc_name}']); print(r.stdout)\"\n"
            "  ⚠  DESTRUCTIVE operation! Verify service name and confirm before running.\n\n"
        )

    guidance += (
        "For config changes -> nssm_config_apply.py:\n"
        "  python scripts/ops/nssm_config_apply.py --service " + svc_name + "\n\n"
        "Emergency bypass: set SIQQIS_SKIP_NSSM_GUARD=1\n"
        "SSOT: scripts/ops/nssm_path.py | scripts/ops/nssm_reg.py\n"
        "Audit log: logs/nssm_guard_audit.jsonl\n"
    )

    try:
        sys.stderr.write(guidance)
        sys.stderr.flush()
    except Exception:
        pass
    sys.exit(2)


def main() -> None:
    # ── 0. Bypass check ──
    if os.environ.get(BYPASS_ENV, "").strip() in ("1", "true", "yes"):
        _allow("bypass_env_set")

    # ── 1. Read stdin hook event ──
    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except (json.JSONDecodeError, Exception):
        pass

    tool_name = _extract_tool_name(payload) if payload else None

    # ── 2. Only intercept Bash tool calls ──
    if not tool_name or "Bash" not in tool_name:
        _allow("non_bash_tool")

    cmd = _extract_command(payload)
    if not cmd:
        _allow("empty_command")

    # ── 3. Check safe toolchain patterns first ──
    for pattern in _SAFE_TOOLCHAIN_PATTERNS:
        if pattern.search(cmd):
            _allow(f"safe_toolchain: {pattern.pattern}")

    # ── 4. Block destructive patterns ──
    for pattern in _NSSM_DESTRUCTIVE_PATTERNS:
        if pattern.search(cmd):
            _deny(
                f"DESTRUCTIVE nssm command blocked [{pattern.pattern}], got: {cmd[:150]}",
                cmd,
            )

    # ── 5. Block write patterns ──
    for pattern in _NSSM_WRITE_PATTERNS:
        if pattern.search(cmd):
            _deny(
                f"nssm write command blocked [{pattern.pattern}], got: {cmd[:150]}",
                cmd,
            )

    # ── 6. Block read patterns ──
    for pattern in _NSSM_READ_PATTERNS:
        if pattern.search(cmd):
            _deny(
                f"nssm read command blocked [{pattern.pattern}], got: {cmd[:150]}",
                cmd,
            )

    # ── 7. No nssm match -> allow ──
    _allow("no_nssm_pattern")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open: never crash-block the LLM
