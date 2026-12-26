#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
波次 C（CO8 编排能力）闭环验证入口。

默认执行：
1) py_compile：编排服务/端点语法校验
2) pytest：编排服务 + 端点测试集

可选执行：
- spot_check_auto（默认仅打印结果，不作为失败门槛）
- --enforce-spot-check 时将 spot_check 结果纳入失败门槛

用法：
    python scripts/governance/wave_c_co8_closure.py
    python scripts/governance/wave_c_co8_closure.py --with-spot-check
    python scripts/governance/wave_c_co8_closure.py --with-spot-check --enforce-spot-check
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(cmd: list[str]) -> int:
    print("[wave_c_co8] " + " ".join(cmd), flush=True)
    return int(subprocess.run(cmd, cwd=str(ROOT)).returncode)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-spot-check", action="store_true")
    ap.add_argument("--enforce-spot-check", action="store_true")
    args = ap.parse_args()

    r1 = _run(
        [
            sys.executable,
            "-m",
            "py_compile",
            "services/canvas_orchestration_service.py",
            "api/workflow_canvas_orchestration_endpoints.py",
        ]
    )
    if r1 != 0:
        print(f"[wave_c_co8] FAIL py_compile exit={r1}", flush=True)
        return r1

    r2 = _run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "tests/api/test_canvas_orchestration_service.py",
            "tests/api/test_workflow_canvas_orchestration_endpoints.py",
        ]
    )
    if r2 != 0:
        print(f"[wave_c_co8] FAIL pytest exit={r2}", flush=True)
        return r2

    if args.with_spot_check:
        r3 = _run(
            [
                sys.executable,
                "scripts/governance/spot_check_auto.py",
                "--changes",
                "services/canvas_orchestration_service.py,api/workflow_canvas_orchestration_endpoints.py,tests/api/test_canvas_orchestration_service.py,tests/api/test_workflow_canvas_orchestration_endpoints.py",
                "--include-t2",
            ]
        )
        if r3 != 0:
            msg = f"[wave_c_co8] WARN spot_check exit={r3}"
            if args.enforce_spot_check:
                print(msg.replace("WARN", "FAIL"), flush=True)
                return r3
            print(msg + "（未开启 enforce，记为提示）", flush=True)

    print("[wave_c_co8] CLOSURE OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
