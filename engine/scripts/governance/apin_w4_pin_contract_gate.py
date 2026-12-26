#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APIN-W4 画布 API 引脚合同准入门禁（短链可执行）。

做什么：
1) 跑与「resolved pin contract / enrich / 母链 build / 加载与智能体调试中心 schema」相关的 pytest 子集（失败即非零退出）。
2) 跑画布前端 Vitest 子集（API 引脚合同相关，失败即非零退出；无 Node 时用 --skip-vitest）。
3) 只读运行 `audit_api_pin_contracts.py` 生成最新审计报告（不写库；审计失败亦使门禁非零）。

大王 / CI 用法：
    python scripts/governance/apin_w4_pin_contract_gate.py
    python scripts/governance/apin_w4_pin_contract_gate.py --skip-audit
    python scripts/governance/apin_w4_pin_contract_gate.py --skip-vitest

新增 provider 或改 service_type 模板前，建议再跑：
    python scripts/governance/audit_api_pin_contracts.py --strict

修改前置条件: 已读本文件头与 docs/workflow_studio/API_NODE_PIN_CONTRACT_FULL_UPGRADE_SPEC.md §8.6
修改约束: 门禁子集须与 APIN 回归一致；勿在此脚本写库或 --apply
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 与 APIN-W1~W3 画布合同链路易碎点一致；扩大集合时同步更新规格 §九验收矩阵
PYTEST_TARGETS = (
    "tests/services/test_api_pin_contract_resolution.py",
    "tests/workflow_studio/test_api_config_mother_chain.py",
    "tests/workflow_studio/test_apin_multi_entry_integration.py",
)

WEB_UI = ROOT / "human_review" / "web_ui"
VITEST_TARGETS = (
    "src/core/services/__tests__/apiConfigPins.test.ts",
    "src/core/services/__tests__/apiConfigPinAudit.test.ts",
    "src/core/utils/__tests__/apiConfigPinBuilder.test.ts",
    "src/core/utils/__tests__/apiPinEdgeMigration.test.ts",
    "src/core/utils/__tests__/pinSystem.test.ts",
    "src/core/utils/__tests__/pinValidation.test.ts",
    "src/features/context-menus/__tests__/menuCreationNodes.test.ts",
    "src/features/canvas-bootstrap/__tests__/nodeCreation.test.ts",
    "src/features/execution/__tests__/keyboardShortcuts.test.ts",
)


def _run_pytest() -> int:
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", *PYTEST_TARGETS]
    print("[apin_w4_gate] " + " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=str(ROOT))
    return int(r.returncode)


def _run_audit_readonly() -> int:
    audit = ROOT / "scripts" / "governance" / "audit_api_pin_contracts.py"
    cmd = [sys.executable, str(audit)]
    print("[apin_w4_gate] " + " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=str(ROOT))
    return int(r.returncode)


def _run_vitest() -> int:
    if not WEB_UI.is_dir():
        print("[apin_w4_gate] SKIP vitest (human_review/web_ui 不存在)", flush=True)
        return 0
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        print("[apin_w4_gate] FAIL vitest: npx 不在 PATH，请安装 Node 或使用 --skip-vitest", flush=True)
        return 1
    cmd = [npx, "vitest", "run", *VITEST_TARGETS]
    print("[apin_w4_gate] cwd=" + str(WEB_UI) + " " + " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=str(WEB_UI), shell=False)
    return int(r.returncode)


def main() -> int:
    p = argparse.ArgumentParser(description="APIN-W4 pin contract gate (pytest + vitest + read-only audit)")
    p.add_argument("--skip-audit", action="store_true", help="跳过配置仓审计")
    p.add_argument("--skip-vitest", action="store_true", help="跳过前端 Vitest（无 Node/CI 精简时）")
    args = p.parse_args()

    rc = _run_pytest()
    if rc != 0:
        print(f"[apin_w4_gate] FAIL pytest exit={rc}")
        return rc

    if not args.skip_vitest:
        vrc = _run_vitest()
        if vrc != 0:
            print(f"[apin_w4_gate] FAIL vitest exit={vrc}")
            return vrc

    if not args.skip_audit:
        arc = _run_audit_readonly()
        if arc != 0:
            print(f"[apin_w4_gate] FAIL audit exit={arc}")
            return arc

    print("[apin_w4_gate] OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
