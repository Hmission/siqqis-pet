"""
ADR-0218 模板加载模式检测脚本
检测 SSR 注册文件中 Jinja2Templates(directory=...) 直接构造模式。
替代 Semgrep 规则 (data/rules/semgrep/ssr-jinja2-templates-directory.yaml)。
Semgrep 评估结论: 不引入，Python ast 模块零依赖替代。详见 docs/semgrep-assessment.md。

用法:
  python scripts/governance/check_adr0218_template_pattern.py              # 全量检查
  python scripts/governance/check_adr0218_template_pattern.py --quick       # 仅检查 git 暂存文件
  python scripts/governance/check_adr0218_template_pattern.py --json        # JSON 输出
"""

import ast
import io
import json
import subprocess
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# 目标文件 glob 模式 — 匹配 Semgrep 规则的 paths.include
TARGET_PATTERNS = [
    "*/web/ssr_pages.py",
    "*/web/ssr_product_pages.py",
    "*/web/entry_routes.py",
]


def _find_target_files(root: Path) -> list[Path]:
    """查找所有匹配 TARGET_PATTERNS 的文件。"""
    files = []
    for pattern in TARGET_PATTERNS:
        files.extend(root.glob(pattern))
    return sorted(set(files))


def _get_git_staged_files() -> list[Path]:
    """获取 git 暂存区中匹配目标模式的文件。"""
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
            capture_output=True,
            text=True,
            cwd=PROJECT_ROOT,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            return []
        target_names = {Path(p).name for p in TARGET_PATTERNS}
        return sorted(
            PROJECT_ROOT / line.strip()
            for line in result.stdout.splitlines()
            if line.strip().endswith(".py") and Path(line.strip()).name in target_names
        )
    except Exception:
        return []


def _collect_excluded_ranges(tree: ast.AST) -> set[tuple[int, int]]:
    """收集 build_domain_app 函数体的行号范围。
    这些范围内的 Jinja2Templates(directory=...) 调用由工厂函数管理，应排除。
    """
    ranges = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "build_domain_app":
                ranges.add((node.lineno, node.end_lineno or node.lineno))
    return ranges


def _check_file(filepath: Path) -> list[dict]:
    """用 AST 解析检查单个文件，返回违规列表。"""
    try:
        source = filepath.read_text(encoding="utf-8")
    except Exception:
        return []

    try:
        tree = ast.parse(source, filename=str(filepath))
    except SyntaxError:
        return []

    excluded_ranges = _collect_excluded_ranges(tree)

    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        # 解析被调用函数名
        func_name = None
        if isinstance(node.func, ast.Name):
            func_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            func_name = node.func.attr

        if func_name != "Jinja2Templates":
            continue

        # 检查是否有 directory 关键字参数
        if not any(kw.arg == "directory" for kw in node.keywords):
            continue

        # 排除 build_domain_app 函数体内的调用（工厂已自动注入 shared/templates）
        if any(start <= node.lineno <= end for start, end in excluded_ranges):
            continue

        violations.append({
            "file": str(filepath.relative_to(PROJECT_ROOT)),
            "line": node.lineno,
            "col": node.col_offset,
            "message": (
                "ADR-0218: Jinja2Templates(directory=...) 在 SSR 注册文件中的直接构造 "
                "可能导致 shared/templates 全局 fallback 缺失。应使用 build_domain_app() "
                "工厂函数或确保 ChoiceLoader 末尾包含 shared/templates。"
                "详见 docs/adr/ADR-0218-shared-templates-ssot.md"
            ),
        })

    return violations


def run_adr0218_check(quick: bool = False) -> dict:
    """公共入口：供 code_governance.py 等治理工具集成调用。
    返回 {"files_checked": int, "violations": list[dict], "passed": bool}
    """
    candidates = _get_git_staged_files() if quick else _find_target_files(PROJECT_ROOT)
    all_violations = []
    for filepath in candidates:
        all_violations.extend(_check_file(filepath))
    return {
        "files_checked": len(candidates),
        "violations": all_violations,
        "passed": len(all_violations) == 0,
    }


def main():
    import argparse

    parser = argparse.ArgumentParser(description="ADR-0218 模板加载模式检测")
    parser.add_argument("--quick", action="store_true", help="仅检查 git 暂存文件")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args()

    result = run_adr0218_check(quick=args.quick)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if result["passed"]:
            print(f"[ADR-0218] 检查 {result['files_checked']} 个文件，零违规")
        else:
            print(f"[ADR-0218] 发现 {len(result['violations'])} 处违规:")
            for v in result["violations"]:
                print(f"  {v['file']}:{v['line']}:{v['col']} — {v['message']}")

    sys.exit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
