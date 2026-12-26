#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
波次 B · M6 切片1（context-menus barrel 收口）闭环验证。

Vitest：barrel 冒烟 + ContextMenu 组件测

用法：
    python scripts/governance/wave_b_m6_closure.py
    python scripts/governance/wave_b_m6_closure.py --skip-vitest
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB_UI = ROOT / "human_review" / "web_ui"


def _run_vitest(cwd: Path, test_paths: list[str]) -> int:
    cmd_str = "npx vitest run " + " ".join(test_paths)
    print("[wave_b_m6] " + cmd_str, flush=True)
    return int(subprocess.run(cmd_str, cwd=str(cwd), shell=True).returncode)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-vitest", action="store_true")
    args = ap.parse_args()

    if not WEB_UI.is_dir():
        print("[wave_b_m6] FAIL web_ui missing", flush=True)
        return 2

    if not args.skip_vitest:
        r = _run_vitest(
            WEB_UI,
            [
                "src/features/context-menus/__tests__/contextMenusBarrel.test.ts",
                "src/features/context-menus/__tests__/ContextMenu.test.tsx",
            ],
        )
        if r != 0:
            print(f"[wave_b_m6] FAIL vitest exit={r}", flush=True)
            return r

    print("[wave_b_m6] CLOSURE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
