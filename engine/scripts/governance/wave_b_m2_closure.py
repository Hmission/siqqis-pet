#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
波次 B · M2 切片1（节点工厂 canonical 入口）闭环验证。

1) Vitest：`nodeFactory` 冒烟 + `customNode` 既有单测（实现仍在 feature）

用法：
    python scripts/governance/wave_b_m2_closure.py
    python scripts/governance/wave_b_m2_closure.py --skip-vitest
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB_UI = ROOT / "human_review" / "web_ui"


def _run_vitest(cwd: Path, test_paths: list[str]) -> int:
    # Windows：无 shell 时 often 找不到 npx.cmd
    cmd_str = "npx vitest run " + " ".join(test_paths)
    print("[wave_b_m2] " + cmd_str, flush=True)
    return int(subprocess.run(cmd_str, cwd=str(cwd), shell=True).returncode)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-vitest", action="store_true")
    args = ap.parse_args()

    if not WEB_UI.is_dir():
        print("[wave_b_m2] FAIL web_ui missing", flush=True)
        return 2

    if not args.skip_vitest:
        r = _run_vitest(
            WEB_UI,
            [
                "src/core/components/nodes/__tests__/nodeFactory.test.ts",
                "src/core/components/nodes/customNode/__tests__/customNode.test.tsx",
            ],
        )
        if r != 0:
            print(f"[wave_b_m2] FAIL vitest exit={r}", flush=True)
            return r

    print("[wave_b_m2] CLOSURE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
