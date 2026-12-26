#!/usr/bin/env python3
"""growth_trigger.py — 奴家成长迭代的 do 触发器（骨架）

SSOT: docs/platform/NV_YAO_GROWTH_ITERATION_SSOT.md §6

用法（大王或 daemon 调用）：
    python scripts/agent/growth_trigger.py do
    python scripts/agent/growth_trigger.py do inspect
    python scripts/agent/growth_trigger.py do plan --topic proprioception
    python scripts/agent/growth_trigger.py do upgrade
    python scripts/agent/growth_trigger.py do reflect
    python scripts/agent/growth_trigger.py do status
    python scripts/agent/growth_trigger.py do new
    python scripts/agent/growth_trigger.py do rollback

语义：
    `do` 单独 = 推进当前迭代到下一拍
    `do <beat>` = 强制跳到指定拍（由 growth_iteration.py 决定是否允许）
    `do status` / `do new` / `do rollback` = 管理命令

本脚本仅做路由；实际执行下放给 growth_iteration.py。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
ITER_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "iterations"
GROWTH_SCRIPT = ROOT / "scripts" / "agent" / "growth_iteration.py"


def _current_beat() -> str | None:
    if not ITER_DIR.exists():
        return None
    iters = sorted(p for p in ITER_DIR.iterdir() if p.is_dir() and p.name.startswith("iter-"))
    if not iters:
        return None
    state_f = iters[-1] / "state.json"
    if not state_f.exists():
        return None
    try:
        data = json.loads(state_f.read_text(encoding="utf-8"))
        return data.get("current_beat")
    except (json.JSONDecodeError, OSError):
        return None


def _run(subcmd: list[str]) -> int:
    cmd = [sys.executable, str(GROWTH_SCRIPT), *subcmd]
    return subprocess.call(cmd)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("verb", choices=["do"])
    ap.add_argument("sub", nargs="?", default=None)
    ap.add_argument("--topic", default=None)
    args = ap.parse_args()

    sub = args.sub

    if sub is None:
        cur = _current_beat()
        if not cur or cur == "done":
            return _run(["new"] + (["--topic", args.topic] if args.topic else []))
        return _run([cur])

    if sub in ("inspect", "plan", "upgrade", "reflect"):
        call = [sub]
        if args.topic:
            call += ["--topic", args.topic]
        return _run(call)

    if sub == "status":
        return _run(["status"])

    if sub == "new":
        call = ["new"]
        if args.topic:
            call += ["--topic", args.topic]
        return _run(call)

    if sub == "rollback":
        return _run(["rollback"])

    print(json.dumps({"ok": False, "msg": f"unknown sub: {sub}"}, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
