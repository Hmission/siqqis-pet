"""SIQQIS_CORE 自描述文件头覆盖率检查。

扫描核心 Python 文件，检查是否包含自描述文件头（模块 docstring 或 SELF_DESCRIPTION 块）。
供 governance_health_check 与 daemon OBS-WRITER 调用，也可独立运行。

产数契约（2026-09-19）：默认写盘 data/governance/self_description_coverage.json，
对"调度方忘带 --json 参数"免疫；--dry 只打印不写盘；--json 写盘并输出 JSON 到 stdout。

用法：
  python scripts/governance/check_self_description_coverage.py           # 写盘 + 摘要
  python scripts/governance/check_self_description_coverage.py --json    # 写盘 + JSON 输出
  python scripts/governance/check_self_description_coverage.py --dry     # 只打印，不写盘
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

CORE_DIRS = [
    "agents",
    "api",
    "api_gateway",
    "core",
    "contracts",
    "database",
    "pipeline",
    "quality_control",
    "services",
    "utils",
    "scripts/agent",
    "scripts/governance",
    "siqqis_core/src/siqqis_core",
]

SKIP_PATTERNS = {"__pycache__", "node_modules", ".git", "__init__.py"}

OUTPUT_FILE = BASE_DIR / "data" / "governance" / "self_description_coverage.json"


def has_self_description(filepath: Path) -> dict:
    """Check if a Python file has a meaningful self-description header."""
    try:
        source = filepath.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return {"has_docstring": False, "has_self_desc_block": False, "score": 0}

    has_docstring = False
    has_self_desc_block = False
    has_pre_read = False

    try:
        tree = ast.parse(source)
        docstring = ast.get_docstring(tree)
        if docstring and len(docstring.strip()) >= 10:
            has_docstring = True
    except SyntaxError:
        pass

    if "SELF_DESCRIPTION" in source or "self_description:" in source:
        has_self_desc_block = True
    if "pre_read_requirements" in source or "PRE_READ" in source:
        has_pre_read = True

    score = 0
    if has_docstring:
        score += 1
    if has_self_desc_block:
        score += 1
    if has_pre_read:
        score += 1

    return {
        "has_docstring": has_docstring,
        "has_self_desc_block": has_self_desc_block,
        "has_pre_read": has_pre_read,
        "score": score,
    }


def scan_directory(dir_path: Path) -> list[dict]:
    results = []
    if not dir_path.exists():
        return results

    for py_file in sorted(dir_path.rglob("*.py")):
        if any(skip in py_file.parts for skip in SKIP_PATTERNS):
            continue
        if py_file.name == "__init__.py":
            continue

        rel = py_file.relative_to(BASE_DIR)
        info = has_self_description(py_file)
        info["file"] = str(rel).replace("\\", "/")
        results.append(info)

    return results


def run_check() -> dict:
    all_files = []
    for d in CORE_DIRS:
        dir_path = BASE_DIR / d
        all_files.extend(scan_directory(dir_path))

    total = len(all_files)
    with_docstring = sum(1 for f in all_files if f["has_docstring"])
    with_self_desc = sum(1 for f in all_files if f["has_self_desc_block"])

    docstring_pct = round(with_docstring / total * 100, 1) if total > 0 else 0
    self_desc_pct = round(with_self_desc / total * 100, 1) if total > 0 else 0

    missing = [f["file"] for f in all_files if not f["has_docstring"]]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_files": total,
        "with_docstring": with_docstring,
        "with_self_description_block": with_self_desc,
        "docstring_coverage_pct": docstring_pct,
        "self_description_coverage_pct": self_desc_pct,
        "missing_docstring_files": missing[:50],
        "missing_count": len(missing),
    }


def main():
    parser = argparse.ArgumentParser(description="自描述文件头覆盖率检查")
    parser.add_argument("--json", action="store_true", help="写盘并在 stdout 输出 JSON 报告")
    parser.add_argument("--dry", action="store_true", help="只打印摘要，不写盘（调试用）")
    args = parser.parse_args()

    report = run_check()

    if not args.dry:
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    print(f"\n自描述覆盖率报告")
    print(f"  总文件数: {report['total_files']}")
    print(f"  有 docstring: {report['with_docstring']} ({report['docstring_coverage_pct']}%)")
    print(
        f"  有 SELF_DESCRIPTION 块: {report['with_self_description_block']} ({report['self_description_coverage_pct']}%)"
    )
    print(f"  缺失 docstring: {report['missing_count']} 个文件")

    if report["missing_docstring_files"][:10]:
        print(f"\n  缺失样例（前 10）:")
        for f in report["missing_docstring_files"][:10]:
            print(f"    - {f}")

    if not args.dry:
        print(f"\n  报告已写入: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
