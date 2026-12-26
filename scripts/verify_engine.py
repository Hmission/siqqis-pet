"""Verify that the public engine snapshot is runnable.

Checks the files that used to be missed by the bundle profile and the daemon
import closure. Does not start any service.
"""

from __future__ import annotations

import os
import py_compile
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
REQUIRED = [
    "king_agent_daemon.py",
    "services/model_usage_observability.py",
    "daemon/dispatch_review_longrun.py",
    "siqqis_core/src/siqqis_core/api/serve.py",
    "siqqis_core/src/siqqis_core/api/siqqis_router.py",
    "siqqis_core/src/siqqis_core/api/siqqis_core_router.py",
    "siqqis_core/src/siqqis_core/services/siqqis/body_projection.py",
    "siqqis_core/src/siqqis_core/services/siqqis/chat_projection.py",
    "siqqis_core/src/siqqis_core/services/siqqis/core_scheduler.py",
    "siqqis_core/src/siqqis_core/services/siqqis/observation_projection.py",
    "scripts/ops/siqqis_core_supervisor.py",
    "scripts/governance/siqqis_core_store_sentinel.py",
    "scripts/governance/product_invariants_probe.py",
    "scripts/governance/rsi_validator.py",
    "database/bridges/feedback_bridge.py",
    "database/bridges/metrics_bridge.py",
    "config/siqqis_product_invariants.json",
    "config/siqqis_resource_budget.json",
    "tools/graph_retriever_tool.py",
    "tools/workflow_graph_tool.py",
    "scripts/service/pid_registry.py",
    "ui/index.html",
    "ui/body.js",
    "ui/chat.js",
]


def main() -> int:
    missing = [rel for rel in REQUIRED if not (ENGINE / rel if not rel.startswith("ui/") else ROOT / rel).is_file()]
    if missing:
        for rel in missing:
            print(f"MISSING: {rel}")
        return 1

    for rel in ("launch.py", "engine/siqqis_core/src/siqqis_core/services/siqqis/chat_projection.py"):
        py_compile.compile(str(ROOT / rel), doraise=True)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ENGINE) + os.pathsep + env.get("PYTHONPATH", "")
    env["SIQQIS_LIFE_PORT"] = env.get("SIQQIS_LIFE_PORT", "18099")
    result = subprocess.run(
        [sys.executable, "king_agent_daemon.py", "--help"],
        cwd=str(ENGINE),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if result.returncode != 0 or "ModuleNotFoundError" in (result.stderr + result.stdout):
        print("DAEMON IMPORT FAILED")
        print((result.stdout + result.stderr)[-2000:])
        return 1

    print("engine ok: required files, launch syntax, daemon import closure")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())