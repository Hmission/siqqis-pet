#!/usr/bin/env python3
"""host_payload_probe.py — 多宿主 hook payload 探针（IDE接管统一方案 W0）

用途：以 hook 身份被宿主调用时，原样落盘 stdin 事件 JSON 与环境指纹，
供「每宿主唯一会话身份机制」定型取证（W0 实证，先证再动）。

挂载示例（W2/W3 波执行时注册）：
  WorkBuddy ~/.workbuddy/settings.json：
    {"type": "command", "command": "python <母仓>/scripts/agent/host_payload_probe.py --host workbuddy", "timeout": 10}
  OpenCode .opencode/hooks.json：
    {"command": "python scripts/agent/host_payload_probe.py --host opencode", "matcher": "", "failClosed": false}

纪律：
  · 纯观察者——永不拦截（恒 exit 0）、不修改任何宿主/仓库状态；
  · payload 截断 20KB，防超大事件撑爆日志；
  · 日志写失败时仅向 stderr 出声，不阻断宿主。
产物：logs/host_payload_probe.jsonl（每事件一行）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG_PATH = ROOT / "logs" / "host_payload_probe.jsonl"
MAX_PAYLOAD_CHARS = 20_000
ENV_KEYS = ("DWS_SESSION", "DSH_SESSION_ID", "SIQQIS_HOST", "SIQQIS_REPO_ROOT")


# ================================================================
# __siqqis_core_manifest__ · 元元治理自登记（pipeline-capability-manifest-discipline §2）
# ================================================================
__siqqis_core_manifest__ = {
    "dimension": "governance",
    "chain": "siqqis_core-ide-host-takeover",
    "description": (
        "多宿主 hook payload 探针（IDE接管统一方案 W0）· 纯观察者恒 exit 0 · "
        "落盘 stdin 事件与环境指纹，供每宿主唯一会话身份机制定型取证"
    ),
    "upstream": ["各宿主 hook 注册面（W2/W3 接入）"],
    "downstream": ["logs/host_payload_probe.jsonl"],
    "capabilities": [
        {
            "id": "host_payload_probe",
            "file": "scripts/agent/host_payload_probe.py",
            "kind": "host_session_forensics",
            "type": "script",
            "tier": "auxiliary",
            "description": "宿主 hook 事件取证探针：payload/截断标记/env 指纹/宿主提示，每事件一行 JSONL",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/host_payload_probe.py"},
            "upstream": ["各宿主 hook 注册面（W2/W3 接入）"],
            "downstream": ["logs/host_payload_probe.jsonl"],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "探针日志为 W0/W2/W3 波次取证材料 · 无服务面。",
            },
        }
    ],
    "relates": ["config/ide_hosts.json", "docs/platform/IDE_HOST_UNIFICATION_SSOT.md"],
}


def _host_hint(cli_host: str | None) -> str:
    if cli_host:
        return cli_host
    env_host = (os.environ.get("SIQQIS_HOST") or "").strip()
    if env_host:
        return env_host
    if os.environ.get("DSH_SESSION_ID"):
        return "dsh"
    if os.environ.get("CODEX_HOME") or (Path.home() / ".codex").is_dir():
        return "codex"
    if (ROOT / ".qoder").is_dir():
        return "qoder"
    return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SIQQIS_CORE host hook payload probe (observer only).")
    parser.add_argument("--host", default=None, help="显式宿主标识（注册时传入，优先于自动探测）")
    args, _unknown = parser.parse_known_args(argv)

    raw = ""
    try:
        if not sys.stdin.isatty():
            raw = sys.stdin.read()
    except Exception as exc:  # 观察者不得因读取失败而拦截宿主
        print(f"[host_payload_probe] stdin read failed: {exc}", file=sys.stderr)
        return 0

    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host_hint": _host_hint(args.host),
        "host_arg": args.host or "",
        "cwd": os.getcwd(),
        "argv_tail": [a for a in (argv or sys.argv[1:])],
        "env_presence": {k: (os.environ.get(k) or "")[:12] for k in ENV_KEYS},
        "payload_len": len(raw),
        "payload_truncated": len(raw) > MAX_PAYLOAD_CHARS,
        "payload": raw[:MAX_PAYLOAD_CHARS],
    }
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:  # 出声不阻塞
        print(f"[host_payload_probe] log write failed: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))