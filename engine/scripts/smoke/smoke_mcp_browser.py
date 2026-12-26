#!/usr/bin/env python3
"""
Smoke: MCP browser toolchain readiness for release bundle.

Checks:
1) Node/npm availability
2) .cursor/mcp.json and config/browser_session_pool.json slot consistency
3) Chrome CDP /json/version on 9223-9230 (unless --skip-live)
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=4) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description="Smoke MCP browser readiness")
    ap.add_argument("--bundle-root", default=".", help="Bundle root path")
    ap.add_argument("--skip-live", action="store_true", help="Skip live /json/version checks")
    args = ap.parse_args()

    root = Path(args.bundle_root).resolve()
    mcp_path = root / ".cursor" / "mcp.json"
    pool_path = root / "config" / "browser_session_pool.json"

    failures: list[str] = []

    if shutil.which("node") is None:
        failures.append("node not found in PATH")
    if shutil.which("npm") is None:
        failures.append("npm not found in PATH")
    if not mcp_path.exists():
        failures.append(f"missing {mcp_path}")
    if not pool_path.exists():
        failures.append(f"missing {pool_path}")
    if failures:
        for item in failures:
            print(f"FAIL: {item}")
        return 1

    mcp = _load_json(mcp_path).get("mcpServers", {})
    pool = _load_json(pool_path).get("slots", [])

    expected = {}
    for slot in pool:
        server = slot.get("mcp_server")
        port = int(slot.get("port"))
        expected[server] = port

    for server, port in expected.items():
        cfg = mcp.get(server)
        if not cfg:
            failures.append(f"mcp server missing: {server}")
            continue
        args_list = cfg.get("args") or []
        browser_url = next((x for x in args_list if str(x).startswith("--browserUrl=")), "")
        want = f"--browserUrl=http://127.0.0.1:{port}"
        if browser_url != want:
            failures.append(f"{server} browserUrl mismatch: {browser_url!r} != {want!r}")

    if "windows-desktop" in mcp:
        cmd = str(mcp["windows-desktop"].get("command", "")).strip()
        if cmd:
            exe = root / cmd
            if not exe.exists():
                failures.append(f"windows-desktop configured but missing executable: {exe}")

    if not args.skip_live:
        for server, port in expected.items():
            try:
                payload = _fetch_json(f"http://127.0.0.1:{port}/json/version")
                if "Browser" not in payload:
                    failures.append(f"{server} live check missing Browser field")
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as e:
                failures.append(f"{server} live check failed: {e}")

    if failures:
        print("MCP browser smoke FAIL")
        for item in failures:
            print(f"- {item}")
        return 1

    print("MCP browser smoke PASS")
    print(f"slots={len(expected)} live={'off' if args.skip_live else 'on'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
