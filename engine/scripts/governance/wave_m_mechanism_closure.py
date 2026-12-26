#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
机制治理波次闭环入口（不以拓扑风格为门槛）。

门槛项：
1) DO2/DO5 数据层回归
2) DO3 SSOT 接口回归
3) DO4 前端自动刷新回归
4) 浏览器侧画布自动化回归
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(cmd: list[str], *, cwd: Path | None = None) -> int:
    print("[wave_m_mechanism] " + " ".join(cmd), flush=True)
    return int(subprocess.run(cmd, cwd=str(cwd or ROOT)).returncode)


def main() -> int:
    steps: list[tuple[list[str], Path | None]] = [
        (
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "tests/database/test_storage_bridge.py",
                "-k",
                "force_is_blocked_by_default or force_can_be_enabled_with_explicit_env or patch_name_increments_revision or patch_edge_increments_revision",
            ],
            None,
        ),
        ([sys.executable, "-m", "pytest", "-q", "--tb=short", "tests/api/test_agent_node_endpoints.py"], None),
        (
            [
                "cmd",
                "/c",
                "npm",
                "run",
                "test",
                "--",
                "src/features/canvas-bootstrap/__tests__/canvasBootstrap.test.ts",
            ],
            ROOT / "human_review" / "web_ui",
        ),
        (
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "tests/e2e/test_canvas_auto_test_e2e.py",
            ],
            None,
        ),
    ]

    for cmd, cwd in steps:
        rc = _run(cmd, cwd=cwd)
        if rc != 0:
            print(f"[wave_m_mechanism] FAIL exit={rc}", flush=True)
            return rc

    print("[wave_m_mechanism] CLOSURE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
