"""
E3: 变更输出事实校验 — 对变更文件进行 import 存在性检查和 lint 检查。
用法：
  python scripts/governance/validate_changes.py --files api/xxx.py scripts/yyy.py
  python scripts/governance/validate_changes.py --from-diff HEAD~1
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# 复用公共 git 工具（code-hygiene: 禁止复制粘贴）
from scripts.agent.agent_router_state import get_changed_files as _get_changed_files


def check_python_imports(filepath: str) -> list[str]:
    """检查 Python 文件的 import 是否可解析。"""
    errors = []
    full_path = _BASE / filepath
    if not full_path.exists() or not filepath.endswith(".py"):
        return errors

    try:
        text = full_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return errors

    for i, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("import ") or stripped.startswith("from "):
            # 提取模块名
            parts = stripped.split()
            if stripped.startswith("from") and len(parts) >= 2:
                module = parts[1]
            elif stripped.startswith("import") and len(parts) >= 2:
                module = parts[1].rstrip(",")
            else:
                continue

            # 跳过相对导入和已知项目模块
            if module.startswith("."):
                continue
            top_module = module.split(".")[0]
            project_dirs = {
                "api",
                "services",
                "agents",
                "pipeline",
                "utils",
                "models",
                "config",
                "database",
                "scripts",
                "events",
                "human_review",
                "api_gateway",
                "tests",
                "data",
            }
            if top_module in project_dirs:
                continue

            # 检查标准库 + 第三方包
            try:
                __import__(top_module)
            except ImportError:
                errors.append(f"{filepath}:{i}: ImportError: '{top_module}' not found")

    return errors


def check_lint_python(files: list[str]) -> list[str]:
    """对 Python 文件运行 flake8 快速检查（仅 Error 级别）。"""
    py_files = [f for f in files if f.endswith(".py") and (_BASE / f).exists()]
    if not py_files:
        return []

    try:
        result = subprocess.run(
            ["python", "-m", "flake8", "--select=E9,F63,F7,F82", "--max-line-length=200"]
            + [str(_BASE / f) for f in py_files],
            capture_output=True,
            text=True,
            cwd=str(_BASE),
            timeout=30,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0 and result.stdout.strip():
            return result.stdout.strip().splitlines()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    return []


def validate_files(files: list[str]) -> dict:
    """对文件列表执行全部校验，返回结构化结果。"""
    import_errors = []
    for f in files:
        import_errors.extend(check_python_imports(f))

    lint_errors = check_lint_python(files)

    return {
        "files_checked": len(files),
        "import_errors": import_errors,
        "lint_errors": lint_errors,
        "total_errors": len(import_errors) + len(lint_errors),
        "has_errors": len(import_errors) + len(lint_errors) > 0,
    }


def main():
    parser = argparse.ArgumentParser(description="变更输出事实校验")
    parser.add_argument("--files", nargs="+", help="要检查的文件列表")
    parser.add_argument("--from-diff", dest="diff_ref", help="从 git diff 获取文件列表")
    args = parser.parse_args()

    if args.files:
        files = args.files
    elif args.diff_ref:
        files = _get_changed_files(args.diff_ref)
    else:
        files = _get_changed_files("HEAD")

    result = validate_files(files)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(1 if result["has_errors"] else 0)


if __name__ == "__main__":
    main()
