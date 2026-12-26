#!/usr/bin/env python3
"""
全仓 'from data import DATA_ROOT' 违规扫描脚本。

SSOT: docs/storage/DATA_STORAGE_STANDARD.md §AP-01
故障复盘: docs/pipeline/DISPATCH_REVIEW_BOARD_LOAD_FAILURE_RECON_20260523.md §R2 + §六

根目录 data/ 没有 __init__.py（PEP 420 namespace package），且从未定义过
DATA_ROOT 变量。from data import DATA_ROOT 要么直接抛 ImportError，要么
（namespace package 子模块内部）推迟到属性查询时抛。所有 DATA_ROOT 必须通过
utils.storage_roots.get_data_root() 获取。

Usage:
    python scripts/governance/lint_data_root_imports.py          # 人读模式
    python scripts/governance/lint_data_root_imports.py --json   # JSON 输出
    python scripts/governance/lint_data_root_imports.py --exit-code  # CI 模式
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Dict, List

from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix


EXCLUDE_DIRS = {
    ".venv",
    "node_modules",
    "_archive_",
    ".git",
    "__pycache__",
    ".cursor",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}

EXCLUDE_FILE_PREFIXES = {
    "docs/",
    "data/knowledge_graph/",
    "data/governance/",
    "data/artifacts/",
    "scripts/search/builders/kg_",
    "scripts/search/kg_",
}

# After phase-2 fix, expected count should be 0
# Keep this for regression detection
EXPECTED_OFFENDERS_AFTER_FIX = 0


def _load_project_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _should_skip(path: Path, project_root: Path) -> bool:
    """Skip excluded directories and file patterns."""
    try:
        rel = path.relative_to(project_root).as_posix()
    except ValueError:
        return True

    for pfx in EXCLUDE_FILE_PREFIXES:
        if rel.startswith(pfx):
            return True

    for part in path.parts:
        if part in EXCLUDE_DIRS:
            return True

    return False


def _find_py_files(project_root: Path) -> List[Path]:
    """Recursively find all .py files in project root."""
    return sorted(project_root.rglob("*.py"))


def _scan_file_for_data_root_import(filepath: Path) -> List[Dict]:
    """AST-scan a single .py file for 'from data import DATA_ROOT'."""
    offenders: List[Dict] = []
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            source = f.read()
    except (OSError, UnicodeDecodeError):
        return offenders

    try:
        tree = ast.parse(source, filename=str(filepath))
    except SyntaxError:
        return offenders

    lines = source.splitlines()

    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.module != "data":
            continue
        if not any(alias.name == "DATA_ROOT" for alias in node.names):
            continue

        line_no = node.lineno
        line_text = lines[line_no - 1].strip() if line_no <= len(lines) else ""
        offenders.append(
            {
                "file": str(filepath),
                "line": line_no,
                "statement": line_text,
                "suggestion": "from utils.storage_roots import get_data_root; DATA_ROOT = get_data_root()",
            }
        )

    return offenders


def scan(project_root: Path) -> List[Dict]:
    """Scan entire project for violations."""
    all_offenders: List[Dict] = []
    for py_file in _find_py_files(project_root):
        if _should_skip(py_file, project_root):
            continue
        offenders = _scan_file_for_data_root_import(py_file)
        all_offenders.extend(offenders)
    return all_offenders


def _human_report(offenders: List[Dict], project_root: Path) -> str:
    if not offenders:
        return (
            "[OK] 全仓 'from data import DATA_ROOT' 违规清零。"
            f" 参见 {project_root.as_posix()}/docs/storage/DATA_STORAGE_STANDARD.md §AP-01"
        )

    lines = [f"[FAIL] 发现 {len(offenders)} 处 'from data import DATA_ROOT' 违规:"]
    for o in offenders:
        rel = Path(o["file"]).relative_to(project_root).as_posix()
        lines.append(f"  {rel}:{o['line']}  {o['statement']}")
        lines.append(f"        建议: {o['suggestion']}")
    lines.append("")
    lines.append("参见 docs/storage/DATA_STORAGE_STANDARD.md §AP-01")
    lines.append("    docs/pipeline/DISPATCH_REVIEW_BOARD_LOAD_FAILURE_RECON_20260523.md §R2")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Lint 'from data import DATA_ROOT' in the project."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output as JSON array (no exit code).",
    )
    parser.add_argument(
        "--exit-code",
        action="store_true",
        help="Exit with code 1 if any violation found (CI mode).",
    )
    args = parser.parse_args()

    project_root = _load_project_root()
    offenders = scan(project_root)

    if args.json:
        import json

        json.dump(offenders, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0

    report = _human_report(offenders, project_root)
    print(report)

    if args.exit_code and offenders:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
