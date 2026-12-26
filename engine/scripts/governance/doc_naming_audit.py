#!/usr/bin/env python3
"""
文档命名规范审计

用法:
  # 全量检查
  python scripts/governance/doc_naming_audit.py

  # 仅检查 docs/ 根目录
  python scripts/governance/doc_naming_audit.py --root-only

  # 输出 CSV 报告
  python scripts/governance/doc_naming_audit.py --csv report.csv

规范:
  - 文件名格式: {SUBJECT}_{TYPE}.md，UPPER_SNAKE_CASE
  - 例外: README.md, INDEX.md, ADR-NNNN-*.md, CHANGELOG.md
  - 禁止中文文件名
"""

import os
import re
import sys
import csv
from pathlib import Path
from collections import defaultdict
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

DOCS_ROOT = Path(__file__).resolve().parent.parent.parent / "docs"

# 合法的命名模式
VALID_PATTERNS = [
    re.compile(r'^[A-Z][A-Z0-9]*(_[A-Z][A-Z0-9]*)*\.md$'),  # UPPER_SNAKE_CASE
]

# 命名例外（不需要遵守 UPPER_SNAKE_CASE）
NAMING_EXCEPTIONS = {
    "README.md",
    "INDEX.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE.md",
}

# ADR 命名模式（kebab-case 是约定的例外）
ADR_PATTERN = re.compile(r'^ADR-\d{4}.*\.md$')

# 中文检测
CJK_PATTERN = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]')


def is_adr(filename):
    return bool(ADR_PATTERN.match(filename))


def is_exception(filename):
    return filename in NAMING_EXCEPTIONS or is_adr(filename)


def is_upper_snake_case(filename):
    for pat in VALID_PATTERNS:
        if pat.match(filename):
            return True
    return False


def has_chinese(filename):
    return bool(CJK_PATTERN.search(filename))


def audit():
    """全量审计，返回违规列表"""
    violations = {
        "naming": [],      # 命名不规范
        "chinese": [],     # 含中文
        "cjk": [],         # 含 CJK 字符（更广义）
    }

    for root, dirs, files in os.walk(DOCS_ROOT):
        # 跳过非文档目录
        rel_dir = os.path.relpath(root, DOCS_ROOT)
        dirs[:] = [d for d in dirs if not d.startswith('.')]

        for fname in files:
            if not fname.endswith('.md'):
                continue

            if is_exception(fname):
                continue

            rel = os.path.relpath(os.path.join(root, fname), DOCS_ROOT)

            if not is_upper_snake_case(fname):
                violations["naming"].append(rel)

            if has_chinese(fname):
                violations["chinese"].append(rel)

    return violations


def print_report(violations):
    """打印报告"""
    naming = violations["naming"]
    chinese = violations["chinese"]

    print(f"文档命名审计报告")
    print(f"=" * 60)
    print(f"  命名不规范（非 UPPER_SNAKE_CASE）: {len(naming)}")
    print(f"  含中文文件名:                      {len(chinese)}")

    if naming:
        print(f"\n--- 命名不规范（前 30 条）---")
        for v in naming[:30]:
            print(f"  {v}")
        if len(naming) > 30:
            print(f"  ... 共 {len(naming)} 条")

    if chinese:
        print(f"\n--- 中文文件名（全部）---")
        for v in chinese:
            print(f"  {v}")

    ok = len(naming) == 0 and len(chinese) == 0
    if ok:
        print("\n✓ 所有文档命名符合规范")
    else:
        print(f"\n⚠ 共 {len(naming) + len(chinese)} 处违规")

    return 0 if ok else 1


def export_csv(violations, path):
    """导出 CSV 报告"""
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["file", "issue_type"])
        for v in violations["naming"]:
            writer.writerow([v, "naming"])
        for v in violations["chinese"]:
            writer.writerow([v, "chinese"])
    print(f"✓ CSV 报告已导出: {path}")


def main():
    root_only = "--root-only" in sys.argv
    csv_path = None

    for i, arg in enumerate(sys.argv):
        if arg == "--csv" and i + 1 < len(sys.argv):
            csv_path = sys.argv[i + 1]

    violations = audit()

    if csv_path:
        export_csv(violations, csv_path)

    return print_report(violations)


if __name__ == "__main__":
    sys.exit(main())
