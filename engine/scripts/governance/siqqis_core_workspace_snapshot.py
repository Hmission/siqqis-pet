"""
SIQQIS_CORE 工作区一页自省（CCA-7，只读）。

输出：仓库根、主链命令入口、吸收计划 SSOT、专工列表（agent_router list）、
可选常绿规则预算摘要（调用 measure_cursor_rule_budget.py --json）。

用法:
  python scripts/governance/siqqis_core_workspace_snapshot.py
  python scripts/governance/siqqis_core_workspace_snapshot.py --no-budget

修改约束:
  不读密钥、不写状态；子进程失败时仅打印警告。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE 工作区一页自省（只读）")
    ap.add_argument("--no-budget", action="store_true", help="跳过规则预算子进程")
    args = ap.parse_args()

    print("=== SIQQIS_CORE workspace snapshot (read-only) ===")
    print("root:", _BASE)
    print()
    print("--- 主链入口 ---")
    print("  gate/route:  python scripts/agent/agent_router.py gate")
    print("  任务 EPEV:   docs/platform/SIQQIS_TASK_ENTRY_EPEV_AND_SUCCESS_CRITERIA.md")
    print("  吸收计划:    docs/platform/CLAUDE_CODE_ABSORPTION_EXECUTION_PLAN.md")
    print("  实施总表:    docs/platform/IMPLEMENTATION_ORDER.md (§十一 Claude 并行线)")
    print()
    print("--- 会话 / 侦察纪律 ---")
    print("  CCA-4: docs/platform/SIQQIS_SESSION_COMPACT_AND_REOPEN_DISCIPLINE.md")
    print("  CCA-5: docs/platform/SIQQIS_RECON_SUBAGENT_DELEGATION_DISCIPLINE.md")
    print()
    print("--- 守护 / quiet hours ---")
    print("  CCA-6: docs/platform/DAEMON_PATROL_QUIET_HOURS_AND_RESULT_ROUTING.md")
    print("  示例配置: config/daemon_quiet_hours.example.json")
    print()

    router = _BASE / "scripts" / "agent" / "agent_router.py"
    if router.is_file():
        try:
            out = subprocess.run(
                [sys.executable, str(router), "list"],
                cwd=str(_BASE),
                capture_output=True,
                text=True,
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0, encoding="utf-8", errors="replace",
            )
            print("--- agent_router list (excerpt) ---")
            if out.stdout:
                lines = out.stdout.strip().splitlines()
                for line in lines[:24]:
                    print(line)
                if len(lines) > 24:
                    print(f"... ({len(lines) - 24} more lines)")
            if out.returncode != 0 and out.stderr:
                print("stderr:", out.stderr[:500])
        except Exception as e:
            print("agent_router list 跳过:", e)
    print()

    if not args.no_budget:
        meas = _BASE / "scripts" / "governance" / "measure_cursor_rule_budget.py"
        if meas.is_file():
            try:
                out = subprocess.run(
                    [sys.executable, str(meas), "--json"],
                    cwd=str(_BASE),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0, encoding="utf-8", errors="replace",
                )
                if out.returncode == 0 and out.stdout:
                    data = json.loads(out.stdout)
                    print("--- 常绿规则预算 (CCA-2) ---")
                    print("  total_lines:", data.get("total_lines"))
                    print("  total_bytes_utf8:", data.get("total_bytes_utf8"))
                else:
                    print("measure_cursor_rule_budget 非零退出或空输出")
            except Exception as e:
                print("规则预算跳过:", e)

    print()
    print("=== end ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
