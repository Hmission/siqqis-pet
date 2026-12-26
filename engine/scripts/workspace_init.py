"""
workspace_init.py — 初始化工作区运行态脚手架（供 siqqis-siqqis_core install/reset/smoke 调用）

约定：
- 工作区根目录须含 bundle_manifest.json（由安装器复制）
- --reset-state：按 manifest 清理 runtime_state_roots 并重建 empty_dirs
- --smoke-test：运行 agent_router gate 作为最小烟测
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

# 子进程关闭 stdin，避免 gate 等链路误读控制台而阻塞（无人值守初始化不得等待输入）
_SUBPROC_KW = {"stdin": subprocess.DEVNULL}

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "bundle_manifest.json"


def _load_manifest() -> dict:
    if not MANIFEST.exists():
        return {}
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def cmd_reset_state() -> None:
    m = _load_manifest()
    for rel in m.get("runtime_state_roots") or []:
        p = ROOT / rel
        if p.exists():
            shutil.rmtree(p)
    for rel in m.get("empty_dirs") or []:
        (ROOT / rel).mkdir(parents=True, exist_ok=True)
    print("[workspace_init] reset-state ok", flush=True)


def cmd_smoke_test() -> int:
    gate = ROOT / "scripts" / "agent" / "agent_router.py"
    if not gate.exists():
        print("[workspace_init] smoke-test skip: scripts/agent/agent_router.py missing", file=sys.stderr)
        return 0
    r = subprocess.run(
        [sys.executable, str(gate), "gate"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        **_SUBPROC_KW, encoding="utf-8", errors="replace",
    )
    if r.stdout:
        print(r.stdout, end="")
    if r.stderr:
        print(r.stderr, end="", file=sys.stderr)
    return int(r.returncode)


def main() -> int:
    p = argparse.ArgumentParser(description="Workspace runtime scaffold (siqqis-siqqis_core)")
    p.add_argument("--reset-state", action="store_true")
    p.add_argument("--smoke-test", action="store_true")
    args = p.parse_args()
    code = 0
    if args.reset_state:
        cmd_reset_state()
    if args.smoke_test:
        code = cmd_smoke_test()
    if not args.reset_state and not args.smoke_test:
        p.error("specify --reset-state and/or --smoke-test")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
