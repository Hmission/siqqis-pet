#!/usr/bin/env python3
"""
R7 CIP 护栏 — 本地 pyflakes F821 扫描

用法:
  python scripts/governance/cip_pyflakes_gate.py          # 扫描引擎目录
  python scripts/governance/cip_pyflakes_gate.py --strict # 包含 unused import 硬阻断

在 CI 中由 .github/workflows/taiji-cip-gate.yml 调用。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent.parent

ENGINE_PATHS = [
    "services/workflow_flatten_execution_impl",
    "services/workflow_flatten_resume_impl",
    "services/workflow_flatten_fanout_impl",
    "services/workflow_flatten_execution_policy",
    "services/execution_event_bus_hooks.py",
    "services/execution_manager.py",
    "services/fanout_parent_continue.py",
    "services/workflow_review_session_bridge.py",
]


def main() -> int:
    strict = "--strict" in sys.argv

    cmd = [sys.executable, "-m", "pyflakes"] + [str(ROOT / p) for p in ENGINE_PATHS]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")

    output = (result.stdout + result.stderr).strip()

    # 统计 F821 (undefined name) 的数量
    f821_lines = [line for line in output.split("\n") if "undefined name" in line]
    f821_count = len(f821_lines)

    # 统计其他告警
    other_lines = [
        line
        for line in output.split("\n")
        if line.strip() and "undefined name" not in line
    ]

    print(f"=== CIP Pyflakes Gate ===\n")
    print(f"F821 (undefined name): {f821_count}")
    print(f"Other warnings:        {len(other_lines)}")
    print()

    if f821_count > 0:
        print("❌ F821 HARD BLOCK — 发现未定义名称引用:")
        for line in f821_lines:
            print(f"  {line.strip()}")
        return 1

    if strict and other_lines:
        print("❌ STRICT MODE — 发现其他告警:")
        for line in other_lines[:20]:
            print(f"  {line.strip()}")
        return 1

    print("✅ CIP Pyflakes Gate: PASSED")
    if other_lines:
        print(f"   ({len(other_lines)} non-blocking warnings suppressed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
