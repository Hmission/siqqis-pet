#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地治理流水线 —— 替代 CI/CD 的全量治理检查。

用法：
    python scripts/governance/run_governance_pipeline.py --quick   # 快速模式（代码规范 + 文档一致性，秒级）
    python scripts/governance/run_governance_pipeline.py --full    # 全量模式（含测试 + 覆盖率 + 度量汇总）
    python scripts/governance/run_governance_pipeline.py           # 默认 = --full

触发方式：
    1. 双击「一键治理检查.bat」（大王用）
    2. pre-commit 自动运行 --quick（提交时）
    3. 命令行手动运行（奴家用）

输出：
    - 控制台人话摘要
    - output/governance_report_YYYYMMDD_HHMMSS.json（结构化报告）
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = ROOT / "scripts"
OUTPUT_DIR = ROOT / "output"

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

try:  # ADR-0007.2 L1
    from siqqis_core import binds
except Exception:  # pragma: no cover

    def binds(**_kwargs):
        def _identity(fn):
            return fn

        return _identity


# ── 阶段定义 ──────────────────────────────────────────────


class Stage:
    """治理检查阶段"""

    def __init__(self, name: str, description: str, command: List[str], quick: bool = True, fail_blocks: bool = False):
        self.name = name
        self.description = description
        self.command = command
        self.quick = quick  # --quick 模式是否包含
        self.fail_blocks = fail_blocks  # 失败是否阻止后续（目前都不阻止）
        self.status = "pending"  # pending / passed / failed / skipped / error
        self.duration_s = 0.0
        self.output = ""
        self.error = ""
        self.return_code = -1


def _build_stages() -> List[Stage]:
    """构建所有检查阶段"""
    py = sys.executable
    return [
        Stage(
            name="code_norms",
            description="代码规范检查",
            command=[py, str(SCRIPTS / "check_code_norms.py")],
            quick=True,
        ),
        Stage(
            name="doc_consistency",
            description="文档-代码一致性",
            command=[py, str(SCRIPTS / "check_doc_code_consistency.py")],
            quick=True,
        ),
        Stage(
            name="node_fullstack",
            description="节点全栈检查",
            command=[py, str(SCRIPTS / "check_node_fullstack.py")],
            quick=True,
        ),
        Stage(
            name="chain_map",
            description="链路一致性",
            command=[py, str(SCRIPTS / "chain_map_checker.py")],
            quick=True,
        ),
        Stage(
            name="test_suite",
            description="测试套件",
            command=[py, "-m", "pytest", "tests/", "--tb=short", "-q"],
            quick=False,
        ),
        Stage(
            name="test_coverage",
            description="测试覆盖率",
            command=[
                py,
                "-m",
                "pytest",
                "tests/",
                "--tb=short",
                "-q",
                "--cov=services",
                "--cov=agents",
                "--cov=api",
                "--cov=api_gateway",
                "--cov=pipeline",
                "--cov-report=term-missing:skip-covered",
                "--no-header",
            ],
            quick=False,
        ),
        Stage(
            name="ghost_templates",
            description="幽灵模板扫描",
            command=[py, str(SCRIPTS / "scan_ghost_templates.py")],
            quick=False,
        ),
        Stage(
            name="kg_freshness",
            description="KG 新鲜度检查",
            command=[py, str(SCRIPTS / "governance" / "check_kg_freshness.py")],
            quick=True,
        ),
        Stage(
            name="metrics",
            description="度量汇总",
            command=[py, str(SCRIPTS / "collect_governance_metrics.py")],
            quick=False,
        ),
    ]


# ── 执行引擎 ──────────────────────────────────────────────


def _run_stage(stage: Stage) -> None:
    """执行单个阶段"""
    # 检查脚本是否存在（pytest 类命令跳过此检查）
    if stage.command[1] != "-m":
        script_path = Path(stage.command[1])
        if not script_path.exists():
            stage.status = "skipped"
            stage.output = f"script not found: {script_path.name}"
            return

    t0 = time.time()
    try:
        result = subprocess.run(
            stage.command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,  # 10 分钟超时
            creationflags=_NO_WINDOW,
        )
        stage.return_code = result.returncode
        stage.output = result.stdout or ""
        stage.error = result.stderr or ""
        stage.status = "passed" if result.returncode == 0 else "failed"
    except subprocess.TimeoutExpired:
        stage.status = "error"
        stage.error = "timeout (>600s)"
    except Exception as e:
        stage.status = "error"
        stage.error = str(e)
    finally:
        stage.duration_s = round(time.time() - t0, 2)


def run_pipeline(quick: bool = False) -> Dict:
    """运行治理流水线"""
    stages = _build_stages()
    if quick:
        stages = [s for s in stages if s.quick]

    total_start = time.time()
    print()
    print("=" * 60)
    print(f"  OneTake VACE governance pipeline ({'QUICK' if quick else 'FULL'})")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    for i, stage in enumerate(stages, 1):
        label = f"[{i}/{len(stages)}] {stage.description}"
        print(f"\n  {label} ...", end="", flush=True)
        _run_stage(stage)

        icon = {"passed": " PASS", "failed": " FAIL", "skipped": " SKIP", "error": " ERR "}
        print(f" {icon.get(stage.status, '????')} ({stage.duration_s}s)")

    total_s = round(time.time() - total_start, 2)

    # ── 构建报告 ──
    report = _build_report(stages, quick, total_s)

    # ── 输出人话摘要 ──
    _print_summary(report)

    # ── 保存 JSON 报告 ──
    _save_report(report)

    return report


# ── 报告生成 ──────────────────────────────────────────────


def _build_report(stages: List[Stage], quick: bool, total_s: float) -> Dict:
    passed = sum(1 for s in stages if s.status == "passed")
    failed = sum(1 for s in stages if s.status == "failed")
    skipped = sum(1 for s in stages if s.status == "skipped")
    errors = sum(1 for s in stages if s.status == "error")

    # 从测试覆盖率输出中提取覆盖率百分比
    coverage_pct = None
    for s in stages:
        if s.name == "test_coverage" and s.status == "passed":
            for line in s.output.splitlines():
                if "TOTAL" in line and "%" in line:
                    parts = line.split()
                    for p in parts:
                        if p.endswith("%"):
                            try:
                                coverage_pct = int(p.replace("%", ""))
                            except ValueError:
                                pass

    # 从测试套件输出中提取通过/失败数
    test_passed = test_failed = 0
    for s in stages:
        if s.name == "test_suite":
            for line in s.output.splitlines():
                if "passed" in line:
                    parts = line.split()
                    for j, p in enumerate(parts):
                        if p == "passed" and j > 0:
                            try:
                                test_passed = int(parts[j - 1])
                            except ValueError:
                                pass
                        if p == "failed" and j > 0:
                            try:
                                test_failed = int(parts[j - 1])
                            except ValueError:
                                pass

    return {
        "timestamp": datetime.now().isoformat(),
        "mode": "quick" if quick else "full",
        "total_duration_s": total_s,
        "summary": {
            "total": len(stages),
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "errors": errors,
        },
        "test_stats": {
            "passed": test_passed,
            "failed": test_failed,
        },
        "coverage_pct": coverage_pct,
        "stages": [
            {
                "name": s.name,
                "description": s.description,
                "status": s.status,
                "duration_s": s.duration_s,
                "return_code": s.return_code,
                # 只保留前 2000 字符，避免报告过大
                "output_preview": (s.output[:2000] + "...") if len(s.output) > 2000 else s.output,
                "error_preview": (s.error[:1000] + "...") if len(s.error) > 1000 else s.error,
            }
            for s in stages
        ],
    }


def _print_summary(report: Dict) -> None:
    """输出大王看得懂的人话摘要"""
    print()
    print("=" * 60)
    print(f"  === governance check report {report['timestamp'][:10]} ===")
    print("=" * 60)

    status_icons = {"passed": "  OK ", "failed": " FAIL", "skipped": " SKIP", "error": " ERR "}
    for st in report["stages"]:
        icon = status_icons.get(st["status"], "????")
        extra = ""
        if st["name"] == "test_suite":
            tp = report["test_stats"]["passed"]
            tf = report["test_stats"]["failed"]
            if tp or tf:
                extra = f" ({tp} passed / {tf} failed)"
        elif st["name"] == "test_coverage":
            cov = report.get("coverage_pct")
            if cov is not None:
                extra = f" ({cov}%)"
        print(f"  {icon}  {st['description']}{extra}")

    s = report["summary"]
    print()
    total = s["total"]
    p = s["passed"]
    f_ = s["failed"]
    sk = s["skipped"]
    e = s["errors"]

    if f_ == 0 and e == 0:
        verdict = f"ALL PASSED ({p}/{total})"
        if sk > 0:
            verdict += f", {sk} skipped"
    else:
        parts = []
        if f_ > 0:
            parts.append(f"{f_} failed")
        if e > 0:
            parts.append(f"{e} errors")
        verdict = f"{p}/{total} passed, " + ", ".join(parts)

    print(f"  Result: {verdict}")
    print(f"  Time: {report['total_duration_s']}s")
    print("=" * 60)
    print()


def _save_report(report: Dict) -> None:
    """保存 JSON 报告"""
    OUTPUT_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = OUTPUT_DIR / f"governance_report_{ts}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"  Report saved: {path.relative_to(ROOT)}")


# ── CLI ───────────────────────────────────────────────────


@binds(agent="lao-gui", pipeline="run_governance_pipeline", kg_node="governance_pipeline")
def main():
    parser = argparse.ArgumentParser(description="OneTake VACE governance pipeline")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--quick", action="store_true", help="Quick mode: code norms + doc consistency + node fullstack + chain map"
    )
    mode.add_argument(
        "--full", action="store_true", help="Full mode: all checks + tests + coverage + metrics (default)"
    )
    args = parser.parse_args()

    quick = args.quick  # 默认 full
    report = run_pipeline(quick=quick)

    # 退出码：有 failed 或 error 则非零
    if report["summary"]["failed"] > 0 or report["summary"]["errors"] > 0:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
