# -*- coding: utf-8 -*-
"""Read-only Windows probe for newly visible top-level console windows."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timezone

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
TH32CS_SNAPPROCESS = 0x00000002
CONSOLE_PROCESS_NAMES = {"conhost.exe", "openconsole.exe", "windowsterminal.exe"}


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _result(status: str, exit_code: int, **payload) -> dict:
    return {"status": status, "exit_code": exit_code, "generated_at": _utc_now(), **payload}


class WindowProbe:
    def __init__(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        self._user32 = user32
        self._kernel32 = kernel32
        self._enum_proc = enum_proc

    def visible_windows(self) -> dict[int, dict]:
        windows: dict[int, dict] = {}

        @self._enum_proc
        def callback(hwnd, _lparam):
            if not self._user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            length = self._user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(max(length + 1, 1))
            self._user32.GetWindowTextW(hwnd, buffer, len(buffer))
            windows[int(hwnd)] = {"hwnd": int(hwnd), "title": buffer.value, "pid": int(pid.value)}
            return True

        if not self._user32.EnumWindows(callback, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return windows

    def processes(self) -> dict[int, dict]:
        snapshot = self._kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snapshot == INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        processes: dict[int, dict] = {}
        try:
            ok = self._kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                pid = int(entry.th32ProcessID)
                processes[pid] = {
                    "pid": pid,
                    "parent_pid": int(entry.th32ParentProcessID),
                    "name": entry.szExeFile,
                }
                entry.dwSize = ctypes.sizeof(entry)
                ok = self._kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            self._kernel32.CloseHandle(snapshot)
        return processes


def _process_chain(pid: int, processes: dict[int, dict]) -> list[dict]:
    chain: list[dict] = []
    seen: set[int] = set()
    while pid in processes and pid not in seen:
        seen.add(pid)
        record = processes[pid]
        chain.append(record)
        pid = record["parent_pid"]
    return chain


def capture(probe: WindowProbe, seconds: float, interval: float) -> dict:
    baseline_windows = probe.visible_windows()
    baseline_processes = probe.processes()
    started_at = _utc_now()
    started = time.monotonic()
    new_windows: dict[int, dict] = {}
    new_processes: dict[int, dict] = {}
    latest_processes = baseline_processes
    while time.monotonic() - started < seconds:
        latest_processes = probe.processes()
        for hwnd, window in probe.visible_windows().items():
            if hwnd not in baseline_windows and hwnd not in new_windows:
                new_windows[hwnd] = {
                    **window,
                    "first_seen_at": _utc_now(),
                    "process_chain": _process_chain(window["pid"], latest_processes),
                }
        for pid, process in latest_processes.items():
            if pid not in baseline_processes and process["name"].lower() in CONSOLE_PROCESS_NAMES:
                new_processes[pid] = {
                    **process,
                    "first_seen_at": _utc_now(),
                    "parent_chain": _process_chain(process["parent_pid"], latest_processes),
                }
        remaining = seconds - (time.monotonic() - started)
        if remaining > 0:
            time.sleep(min(interval, remaining))
    count = len(new_windows)
    return _result(
        "PASS" if count == 0 else "FAIL",
        0 if count == 0 else 1,
        mode="idle_observation",
        seconds=seconds,
        interval=interval,
        started_at=started_at,
        finished_at=_utc_now(),
        baseline_visible_window_count=len(baseline_windows),
        new_window_count=count,
        new_windows=list(new_windows.values()),
        new_console_process_count=len(new_processes),
        new_console_processes=list(new_processes.values()),
    )


def _fixture(probe: WindowProbe, with_flag: bool) -> dict:
    baseline_windows = probe.visible_windows()
    baseline_processes = probe.processes()
    python_exe = Path(sys.executable).with_name("python.exe")
    command = [str(python_exe), "-c", "import time; print(1); time.sleep(1.5)"]
    kwargs = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if with_flag else {}
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
    started = time.monotonic()
    seen: dict[int, dict] = {}
    new_console: dict[int, dict] = {}
    while time.monotonic() - started < 3.0:
        latest_processes = probe.processes()
        for hwnd, window in probe.visible_windows().items():
            if hwnd not in baseline_windows and hwnd not in seen:
                seen[hwnd] = {
                    **window,
                    "first_seen_at": _utc_now(),
                    "process_chain": _process_chain(window["pid"], latest_processes),
                }
        for pid, record in latest_processes.items():
            if pid not in baseline_processes and record["name"].lower() in CONSOLE_PROCESS_NAMES:
                new_console[pid] = {
                    **record,
                    "first_seen_at": _utc_now(),
                    "parent_chain": _process_chain(record["parent_pid"], latest_processes),
                }
        time.sleep(0.1)
    returncode = process.wait(timeout=5)
    fixture_owned_windows = [
        window for window in seen.values() if window["pid"] == process.pid
    ]
    return {
        "name": "negative_create_no_window" if with_flag else "positive_without_flag",
        "expected": "zero" if with_flag else "positive",
        "fixture_pid": process.pid,
        "fixture_owned_new_window_count": len(fixture_owned_windows),
        "new_window_count": len(seen),
        "new_windows": list(seen.values()),
        "new_console_processes": list(new_console.values()),
        "fixture_returncode": returncode,
        "pass": len(seen) == 0 if with_flag else bool(fixture_owned_windows),
    }


def self_test(probe: WindowProbe) -> dict:
    positive = _fixture(probe, with_flag=False)
    negative = _fixture(probe, with_flag=True)
    passed = positive["pass"] and negative["pass"]
    return _result(
        "PASS" if passed else "FAIL",
        0 if passed else 1,
        mode="self_test",
        positive=positive,
        negative=negative,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--interval", type=float, default=0.35)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if os.name != "nt":
        result = _result("INPUT_BAD", 2, reason="Windows API probe requires Windows")
    elif not args.self_test and (args.seconds <= 0 or args.interval <= 0):
        result = _result("INPUT_BAD", 2, reason="seconds and interval must be positive")
    else:
        try:
            probe = WindowProbe()
            result = self_test(probe) if args.self_test else capture(probe, args.seconds, args.interval)
        except Exception as exc:
            result = _result("INPUT_BAD", 2, reason=f"{type(exc).__name__}: {exc}")
    result["probe_executable"] = sys.executable
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    if sys.stdout is not None:
        print(rendered)
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
