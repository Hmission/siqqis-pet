#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
波次 A（N1 引脚规范化收尾）闭环验证入口。

执行顺序：
1) 集群 YAML 合同：`cluster_pin_yaml_contract.py`
2) pytest：`tests/workflow_studio/test_cluster_pin_yaml_contract.py`（含于全量时重复，此处显式跑一条作证据）
3) 打印 Vitest 最低集命令（需 Node；大王本地执行）

用法：
    python scripts/governance/wave_a_n1_closure.py
    python scripts/governance/wave_a_n1_closure.py --skip-pytest
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(cmd: list[str], cwd: Path | None = None) -> int:
    print("[wave_a_n1] " + " ".join(cmd), flush=True)
    return int(subprocess.run(cmd, cwd=str(cwd or ROOT)).returncode)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-pytest", action="store_true")
    args = ap.parse_args()

    r = _run([sys.executable, str(ROOT / "scripts" / "governance" / "cluster_pin_yaml_contract.py")])
    if r != 0:
        print(f"[wave_a_n1] FAIL cluster yaml exit={r}", flush=True)
        return r

    if not args.skip_pytest:
        r2 = _run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "tests/workflow_studio/test_cluster_pin_yaml_contract.py",
            ],
        )
        if r2 != 0:
            print(f"[wave_a_n1] FAIL pytest exit={r2}", flush=True)
            return r2

    print(
        "[wave_a_n1] 请本地再跑（Node）: "
        "cd human_review/web_ui && npx vitest run "
        "src/core/utils/__tests__/pinHelpers.test.ts "
        "src/core/utils/__tests__/pinSystem.test.ts "
        "src/core/utils/__tests__/pinValidation.test.ts",
        flush=True,
    )
    print("[wave_a_n1] CLOSURE OK (python 段)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
