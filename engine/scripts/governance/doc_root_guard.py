#!/usr/bin/env python3
"""
docs/ 根目录文档守卫

用法:
  # pre-commit hook（静默模式，有违规 exit 1）
  python scripts/governance/doc_root_guard.py --hook

  # 全量检查（报告模式）
  python scripts/governance/doc_root_guard.py --check

  # 入口链完整性（风险审计 R5：白名单缺件即非零）
  python scripts/governance/doc_root_guard.py --check-complete

  # 入口链完整性检查（风险审计 R5：白名单 6 件缺件即非零，防 INDEX/总纲被无声删除）
  python scripts/governance/doc_root_guard.py --check-complete

  # 修复模式（自动迁移违规文件到正确目录）
  python scripts/governance/doc_root_guard.py --fix --dry-run   # 预览
  python scripts/governance/doc_root_guard.py --fix              # 执行

白名单（docs/ 根仅允许以下 .md 文件）:
  - DOC_GOVERNANCE_SPEC.md
  - DOC_MANAGEMENT.md
  - DOC_MANAGEMENT_PLANNING.md
  - CURSOR_DOC_USAGE.md
  - INDEX.md
  - DOMAIN_TRACKING_HEALTH.md
"""

import os
import re
import sys
from pathlib import Path

# Windows 控制台默认 GBK 代码页无法输出 ✓ 等非 ASCII 字符（UnicodeEncodeError 崩溃），
# 统一 UTF-8 输出 + errors=replace（先例: scripts/governance/safe_stage.py）。
# 2026-09-06 评分体检坐实：本脚本无 -X utf8 时被 tests/test_smoke_governance.py
# TestEntryChain 以 pipe 方式调用 → rc=1 → 14 断言回归网被编码问题误红。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# --- 配置 ---
DOCS_ROOT = Path(__file__).resolve().parent.parent.parent / "docs"

ROOT_WHITELIST = {
    "DOC_GOVERNANCE_SPEC.md",
    "DOC_MANAGEMENT.md",
    "DOC_MANAGEMENT_PLANNING.md",
    "CURSOR_DOC_USAGE.md",
    "INDEX.md",
    "DOMAIN_TRACKING_HEALTH.md",
}

# 文件名 → 建议模块映射（含迁移目标路径）
MIGRATION_RULES = {
    "AUDIT_SIQQIS_APPS_20260224.md": "docs/governance/",
    "AUDIT_RECENT_CHANGES_20260224.md": "docs/governance/",
    "CODEBASE_INDEX_AND_GOVERNANCE_PLANNING.md": "docs/governance/",
    "QUICK_FIX_LOGIN_401.md": "docs/troubleshooting/",
    "root_cause_fix_plan.md": "docs/troubleshooting/",
    "semgrep-assessment.md": "docs/testing/",
    "测试指南_滚动回归.md": "docs/testing/SCROLL_REGRESSION_TEST_GUIDE.md",
    "致象文化_天宫阙服务号推送稿_v1.md": "docs/operations/TIANGONGQUE_WECHAT_PUSH_V1.md",
}


def find_violations():
    """扫描 docs/ 根目录，返回违规文件列表"""
    violations = []
    for f in sorted(DOCS_ROOT.glob("*.md")):
        if f.name not in ROOT_WHITELIST:
            violations.append(f.name)
    # 也检查非 .md 文件
    non_md_violations = []
    allowed_non_md = set()  # docs/ 根不应有非 .md 文件
    for f in sorted(DOCS_ROOT.iterdir()):
        if f.is_file() and not f.name.endswith(".md"):
            non_md_violations.append(f.name)
    return violations, non_md_violations


def check_mode():
    """报告模式：列出所有违规"""
    md_violations, non_md_violations = find_violations()
    if not md_violations and not non_md_violations:
        print("✓ docs/ 根目录干净，无违规文件")
        return 0

    if md_violations:
        print(f"✗ docs/ 根目录发现 {len(md_violations)} 个违规 .md 文件：")
        for f in md_violations:
            target = MIGRATION_RULES.get(f, "? 未知目标")
            print(f"  {f} → {target}")

    if non_md_violations:
        print(f"✗ docs/ 根目录发现 {len(non_md_violations)} 个非 .md 文件：")
        for f in non_md_violations:
            print(f"  {f} → 应移出 docs/ 目录")

    return 1


def check_complete_mode():
    """R5（风险审计 2026-09-06）：白名单完整性——缺件即 RC=1。

    原病灶：guard 只有「查多余」半边，白名单 6 件被删光也 RC=0，
    入口链完整性实际只靠人工 SOP checkbox。现补全另半边。
    """
    missing = sorted(w for w in ROOT_WHITELIST if not (DOCS_ROOT / w).is_file())
    if missing:
        print(f"✗ docs/ 根白名单缺件 {len(missing)} 个（入口链断裂，须恢复或改判白名单）：")
        for m in missing:
            print(f"  docs/{m} → git checkout -- docs/{m}  或走 ADR 正式废除")
        return 1
    print(f"✓ docs/ 根白名单 {len(ROOT_WHITELIST)} 件齐全")
    return 0


def hook_mode():
    """pre-commit hook 模式：拦暂存区①docs 根违规新增 ②白名单件删除（R5 补全）"""
    import subprocess

    result = subprocess.run(
        ["git", "diff", "--cached", "--name-status", "--diff-filter=AD"],
        capture_output=True, text=True
, encoding="utf-8", errors="replace"    )
    entries = [ln.split("\t") for ln in result.stdout.strip().splitlines() if "\t" in ln]

    violations = []
    delete_violations = []
    for parts in entries:
        status, path = parts[0], parts[-1]
        if not (path.startswith("docs/") and "/" not in path[len("docs/"):] and path.endswith(".md")):
            continue  # 非 docs/ 根 .md 不属本守卫
        basename = path.rsplit("/", 1)[-1]
        if status.startswith("A") and basename not in ROOT_WHITELIST:
            violations.append(path)
        elif status.startswith("D") and basename in ROOT_WHITELIST:
            delete_violations.append(path)

    rc = 0
    if violations:
        print("⛔ 文档守卫：禁止在 docs/ 根目录新增业务文档！")
        for v in violations:
            print(f"  违规文件: {v}")
        print("\n  正确做法：放入 docs/<module>/ 子目录")
        print("  根目录仅允许: " + ", ".join(sorted(ROOT_WHITELIST)))
        rc = 1
    if delete_violations:
        print("⛔ 文档守卫（R5）：白名单入口件正在被删除！")
        for v in delete_violations:
            print(f"  被删件: {v}")
        print("  入口总纲/主索引被删 = 全仓第一读链断裂；如确属废除，需同步修 DOC_MANAGEMENT 白名单与本工具 ROOT_WHITELIST，并走 ADR 留痕。")
        rc = 1
    return rc


def fix_mode(dry_run=False):
    """修复模式：自动迁移违规文件"""
    md_violations, non_md_violations = find_violations()

    if not md_violations and not non_md_violations:
        print("✓ docs/ 根目录已干净")
        return 0

    migrated = 0

    # 迁移 .md 文件
    for fname in md_violations:
        src = DOCS_ROOT / fname
        target_path = MIGRATION_RULES.get(fname)

        if not target_path:
            print(f"⚠ 跳过（无迁移规则）: {fname}")
            continue

        if target_path.endswith(".md"):
            # 重命名+迁移
            dest = Path(target_path)
        else:
            # 迁移到目录
            dest = Path(target_path) / fname

        dest = dest.resolve() if dest.is_absolute() else (Path.cwd() / dest).resolve()

        if dry_run:
            print(f"  [DRY RUN] {src.name} → {dest}")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dest)
            print(f"  ✓ {src.name} → {dest}")
        migrated += 1

    # 报告非 .md 文件（不自动处理）
    if non_md_violations:
        print(f"\n⚠ {len(non_md_violations)} 个非 .md 文件需手动处理：")
        for f in non_md_violations:
            print(f"  {f} → 应移出 docs/ 目录")

    if not dry_run and migrated > 0:
        print(f"\n✓ 已迁移 {migrated} 个文件")
        print("  请运行 build_all_indexes.py 更新索引")

    return 0


def main():
    if "--hook" in sys.argv:
        sys.exit(hook_mode())
    elif "--check-complete" in sys.argv:
        sys.exit(check_complete_mode())
    elif "--fix" in sys.argv:
        dry_run = "--dry-run" in sys.argv
        sys.exit(fix_mode(dry_run=dry_run))
    elif "--check" in sys.argv or len(sys.argv) == 1:
        sys.exit(check_mode())
    else:
        print(__doc__)
        sys.exit(0)


if __name__ == "__main__":
    main()
