"""TEST-COV-1: 覆盖率检查脚本。运行 pytest --cov 并输出各模块覆盖率报告。"""

import json
import subprocess
import sys
from datetime import datetime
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

# 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
OUTPUT_DIR = PROJECT_ROOT / "output"
COVERAGE_JSON = PROJECT_ROOT / "coverage.json"
REPORT_PATH = OUTPUT_DIR / "coverage_report.json"

# 需要度量覆盖率的源码模块（与 711 成熟度模块保持一致）
SOURCE_MODULES = [
    "contracts",
    "database",
    "agents",
    "api",
    "api_gateway",
    "core",
    "pipeline",
    "quality_control",
    "services",
    "utils",
]

LOW_COVERAGE_THRESHOLD = 30  # 与 self_verify 满分阈值对齐


def run_pytest_with_coverage() -> int:
    """运行 pytest --cov 并生成 coverage.json。"""
    source_args = []
    for mod in SOURCE_MODULES:
        mod_path = PROJECT_ROOT / mod
        if mod_path.exists():
            source_args.extend(["--cov", mod])

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(PROJECT_ROOT / "tests"),
        "--tb=short",
        "-q",
        *source_args,
        "--cov-report",
        f"json:{COVERAGE_JSON}",
        "--cov-report",
        "term-missing:skip-covered",
    ]

    print(f"[覆盖率] 执行: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT), creationflags=_NO_WINDOW)
    return result.returncode


def parse_coverage_json() -> dict:
    """解析 coverage.json 并提取各模块覆盖率。"""
    if not COVERAGE_JSON.exists():
        print(f"[覆盖率] 未找到 {COVERAGE_JSON}，跳过解析")
        return {}

    with open(COVERAGE_JSON, "r", encoding="utf-8") as f:
        raw = json.load(f)

    totals = raw.get("totals", {})
    files = raw.get("files", {})

    # 按模块聚合
    module_stats: dict = {}
    for filepath, fdata in files.items():
        # filepath 形如 "core/agent.py" or "quality_control/qc_engine.py"
        parts = Path(filepath).parts
        module = parts[0] if parts else "unknown"
        if module not in module_stats:
            module_stats[module] = {
                "files": 0,
                "total_statements": 0,
                "covered_statements": 0,
                "missing_statements": 0,
            }
        summary = fdata.get("summary", {})
        module_stats[module]["files"] += 1
        module_stats[module]["total_statements"] += summary.get("num_statements", 0)
        covered = summary.get("covered_lines", 0)
        missing = summary.get("missing_lines", 0)
        module_stats[module]["covered_statements"] += covered
        module_stats[module]["missing_statements"] += missing

    # 计算覆盖率百分比
    for mod, stats in module_stats.items():
        total = stats["total_statements"]
        stats["coverage_pct"] = round((stats["covered_statements"] / total * 100) if total > 0 else 0.0, 2)

    return {
        "totals": totals,
        "modules": module_stats,
    }


def print_report(report: dict) -> None:
    """终端输出覆盖率报告。"""
    totals = report.get("totals", {})
    modules = report.get("modules", {})

    print("\n" + "=" * 60)
    print("  覆盖率报告")
    print("=" * 60)

    if totals:
        pct = totals.get("percent_covered", 0)
        print(f"  总覆盖率: {pct:.1f}%")
        print(f"  总语句数: {totals.get('num_statements', '?')}")
        print(f"  已覆盖:   {totals.get('covered_lines', '?')}")
        print(f"  未覆盖:   {totals.get('missing_lines', '?')}")

    print("-" * 60)
    print(f"  {'模块':<25} {'文件数':>6} {'覆盖率':>8}")
    print("-" * 60)

    low_coverage = []
    for mod in sorted(modules.keys()):
        stats = modules[mod]
        pct = stats["coverage_pct"]
        marker = " ⚠️" if pct < LOW_COVERAGE_THRESHOLD else ""
        print(f"  {mod:<25} {stats['files']:>6} {pct:>7.1f}%{marker}")
        if pct < LOW_COVERAGE_THRESHOLD:
            low_coverage.append((mod, pct))

    print("=" * 60)

    if low_coverage:
        print(f"\n  ⚠️  低覆盖率模块 (< {LOW_COVERAGE_THRESHOLD}%):")
        for mod, pct in low_coverage:
            print(f"    - {mod}: {pct:.1f}%")
    else:
        print(f"\n  ✅ 所有模块覆盖率均 >= {LOW_COVERAGE_THRESHOLD}%")


def write_report(report: dict) -> None:
    """将覆盖率报告写入 output/coverage_report.json。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output = {
        "generated_at": datetime.now().isoformat(),
        "low_coverage_threshold_pct": LOW_COVERAGE_THRESHOLD,
        **report,
    }

    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"\n  📄 报告已写入: {REPORT_PATH}")


def main():
    print("[覆盖率] 开始运行测试覆盖率检查...")

    exit_code = run_pytest_with_coverage()

    report = parse_coverage_json()
    if report:
        print_report(report)
        write_report(report)
    else:
        print("[覆盖率] 无覆盖率数据可解析（pytest 可能未生成 coverage.json）")

    # 清理临时文件
    if COVERAGE_JSON.exists():
        COVERAGE_JSON.unlink()

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
