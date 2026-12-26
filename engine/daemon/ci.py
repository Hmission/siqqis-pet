"""CI 测试模块。

ADR-0380 W2：原 CI-1「变更触发定向 pytest」随业务分域一并移交 ——
它的四条映射全部指向已迁 onetake-mvp 的测试文件，母仓恒不命中，
失败告警分支永不可达。母仓自动测试执行由 CI-3（每 4h 全量 pytest + 覆盖率）
与 pre-commit 承担，不保留空转壳。
"""
from __future__ import annotations

import json

from . import BASE_DIR, logger


def _ci_governance_pipeline() -> None:
    """CI-2: 定时治理流水线 --quick（代码规范+文档一致性+链路检查）。"""
    try:
        import subprocess
        # ADR-0380 W2：旧写法是两级 `if not script.exists(): return`，把「脚本没了」
        # 与「这轮没什么可治理」压成同一个静默出口。改走域门：本仓自己域里的治理入口
        # 消失属于事故，必须出声；若将来真的分域，则按注册表判 not_owned。
        from .presence import domain_gate

        script = BASE_DIR / "scripts" / "governance" / "run_governance_pipeline.py"
        if not domain_gate(script, label="CI-2"):
            return

        result = subprocess.run(
            ["python", str(script), "--quick"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=60, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.debug("[CI] 治理流水线通过")
        else:
            logger.warning("[CI] 治理流水线发现问题: %s", result.stdout[-200:] if result.stdout else "")
    except Exception as e:
        logger.debug("ci_governance_pipeline: %s", e)


def _ci_coverage_check() -> None:
    """CI-3: 低频覆盖率检查（4小时一次）。"""
    try:
        import subprocess
        # ADR-0380 W2：同 CI-2。母仓唯一的自动测试执行口，静默失效最伤。
        from .presence import domain_gate

        script = BASE_DIR / "scripts" / "governance" / "check_test_coverage.py"
        if not domain_gate(script, label="CI-3"):
            return

        result = subprocess.run(
            ["python", str(script)],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=180, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 0:
            logger.info("[CI] 覆盖率检查完成")
        else:
            logger.info("[CI] 覆盖率不达标（仅记录，不阻塞）: %s", result.stdout[-200:] if result.stdout else "")
    except Exception as e:
        logger.debug("ci_coverage_check: %s", e)
