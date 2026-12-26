"""
Windows subprocess 兼容层 — 防止 cmd 窗口弹出。

Windows 上 subprocess.run/check_output/Popen 默认会弹出一个黑色 cmd 窗口再消失，
本模块提供 NO_WINDOW 常量和 wrapper 函数，自动在 Windows 上设置 CREATE_NO_WINDOW。

用法:
    from utils.subprocess_compat import run, check_output, Popen, NO_WINDOW
    run(["git", "status"], capture_output=True, text=True)
    check_output(["git", "rev-parse", "HEAD"], text=True)
"""
from __future__ import annotations

import subprocess
import sys

NO_WINDOW: int = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _inject_flags(kwargs: dict) -> dict:
    if sys.platform == "win32" and "creationflags" not in kwargs:
        kwargs["creationflags"] = NO_WINDOW
    return kwargs


def run(*args, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(*args, **_inject_flags(kwargs))


def check_output(*args, **kwargs) -> str | bytes:
    return subprocess.check_output(*args, **_inject_flags(kwargs))


def Popen(*args, **kwargs) -> subprocess.Popen:
    return subprocess.Popen(*args, **_inject_flags(kwargs))
