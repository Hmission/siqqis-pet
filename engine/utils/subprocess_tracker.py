"""
Subprocess 弹窗追踪器 — 拦截所有 Python subprocess 调用。

功能：
1. Monkey-patch subprocess.Popen，在 Windows 上自动注入 CREATE_NO_WINDOW
2. 如果调用方没带 CREATE_NO_WINDOW，记录调用栈到日志文件
3. 通过 env_bootstrap 自动激活，无需每个文件单独改

日志位置：logs/subprocess_popup_tracker.jsonl
每条记录：{timestamp, command, caller_file, caller_line, caller_func, creationflags_was, action}
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

_ACTIVE = False
_LOG_FILE: Path | None = None
_ORIGINAL_INIT = None

CREATE_NO_WINDOW = 0x08000000


def _find_caller() -> tuple[str, int, str]:
    """Walk stack to find the first frame outside subprocess/tracker modules."""
    for frame_info in traceback.extract_stack():
        fn = frame_info.filename.replace("\\", "/")
        if "subprocess" in fn or "subprocess_tracker" in fn or "subprocess_compat" in fn:
            continue
        if "env_bootstrap" in fn:
            continue
        return frame_info.filename, frame_info.lineno, frame_info.name
    return "<unknown>", 0, "<unknown>"


def _log_event(command, caller_file: str, caller_line: int, caller_func: str,
               old_flags: int, action: str):
    """Append a tracking record to the JSONL log."""
    if not _LOG_FILE:
        return
    try:
        _LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        cmd_str = " ".join(str(c) for c in command) if isinstance(command, (list, tuple)) else str(command)
        if len(cmd_str) > 200:
            cmd_str = cmd_str[:200] + "..."
        record = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "cmd": cmd_str,
            "caller": f"{caller_file}:{caller_line}",
            "func": caller_func,
            "old_flags": old_flags,
            "action": action,
        }
        with open(_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _patched_init(self, args, **kwargs):
    """Patched Popen.__init__ that auto-injects CREATE_NO_WINDOW on Windows."""
    if sys.platform == "win32":
        flags = kwargs.get("creationflags", 0)
        has_no_window = bool(flags & CREATE_NO_WINDOW)
        if not has_no_window:
            caller_file, caller_line, caller_func = _find_caller()
            kwargs["creationflags"] = flags | CREATE_NO_WINDOW
            _log_event(args, caller_file, caller_line, caller_func, flags, "auto_patched")
    _ORIGINAL_INIT(self, args, **kwargs)


def install(project_root: Path | str | None = None):
    """Install the subprocess tracker. Call once at bootstrap time."""
    global _ACTIVE, _LOG_FILE, _ORIGINAL_INIT

    if _ACTIVE or sys.platform != "win32":
        return

    if project_root is None:
        project_root = Path(__file__).resolve().parent.parent
    else:
        project_root = Path(project_root)

    _LOG_FILE = project_root / "logs" / "subprocess_popup_tracker.jsonl"

    _ORIGINAL_INIT = subprocess.Popen.__init__
    subprocess.Popen.__init__ = _patched_init
    _ACTIVE = True


def get_report(last_n: int = 50) -> list[dict]:
    """Read the last N tracking records for analysis."""
    if not _LOG_FILE or not _LOG_FILE.exists():
        return []
    try:
        lines = _LOG_FILE.read_text(encoding="utf-8").strip().split("\n")
        records = []
        for line in lines[-last_n:]:
            if line.strip():
                records.append(json.loads(line))
        return records
    except Exception:
        return []


def print_summary():
    """Print a human-readable summary of tracked popup events."""
    records = get_report(200)
    if not records:
        print("  [subprocess_tracker] 暂无追踪记录")
        return

    from collections import Counter
    callers = Counter()
    for r in records:
        callers[r.get("caller", "?")] += 1

    print(f"  [subprocess_tracker] 共 {len(records)} 条弹窗拦截记录：")
    for caller, count in callers.most_common(20):
        print(f"    {count:4d}x  {caller}")
