#!/usr/bin/env python3
"""
fix_port_8000_references.py — 批量修复端口 8000→目标端口引用

背景: ADR-0195 将 review-server 从 8000 退役，流量迁移到 8001 (prod-api)。
此前 P0 紧急修复已处理 4 个 runtime 文件 + SSOT 文档，本工具负责
Phase 2: 全库批量扫描并替换剩余 ~180 处残留。

设计: 白名单模式——只扫描 WHITELIST_DIRS 中指定的源码目录，按端口映射表替换。
      docs/（ADRs/提案/历史复盘）、out/、reports/、lab/ 等非源码目录被豁免。

用法:
    python scripts/governance/fix_port_8000_references.py            # dry-run 预览
    python scripts/governance/fix_port_8000_references.py --dry-run  # 同上
    python scripts/governance/fix_port_8000_references.py --apply    # 执行替换
    python scripts/governance/fix_port_8000_references.py --apply --verbose  # 详细输出

端口映射规则（SSOT: docs/sop/PORT_8000_RESIDUAL_RISK_REMEDIATION_PLAN.md）:
    scripts/testing/*.py      → 8001  (prod-api 通用后端)
    tests/**/*.py             → 8001  (同上)
    tests/**/*.spec.ts        → 8001  (Playwright E2E)
    scripts/archive/*.py      → 8001  (客户端脚本 → prod-api)
    scripts/browser/*         → 8001  (通用后端)
    scripts/browser_debug/*   → 8001  (通用后端)
    scripts/governance/*      → 8001  (运行时默认)
    scripts/diagnostics/*     → 8001  (诊断工具)
    scripts/qa/*.js           → 8001  (QA 脚本)
    scripts/ops/*.{ps1,bat}   → 8001  (运维脚本)
    .github/workflows/*.yml   → 8001  (CI 配置)
    config/*.json             → 8001  (工具配置)
    docs/**/*.md              → 8001  (文档)
    *.mdc                     → 8001  (AI 规则)
    operations/**/*           → 8001  (部署脚本)
    api/openapi.yaml          → 8001  (API 规范)
    *.bat (根目录)             → 8001  (启动脚本)
    *.ps1 (根目录)             → 8001  (运维脚本)

豁免目录（不修改）:
    scripts/_archive/
    scripts/_deprecated/
    scripts/ops/_deprecated/
    temp_backup/
    data/archive/tmp_diagnostics_*/

豁免文件:
    king_console/context_711.py  (8000 = token count, 非端口)
"""

import argparse
import os
import re
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# ── 豁免规则 ──────────────────────────────────────────────

EXEMPT_DIR_FRAGMENTS = [
    "scripts\\_archive",
    "scripts/_archive",
    "scripts\\_deprecated",
    "scripts/_deprecated",
    "scripts\\ops\\_deprecated",
    "scripts/ops/_deprecated",
    "temp_backup",
    "data\\archive\\tmp_diagnostics",
    "data/archive/tmp_diagnostics",
    "data\\",
    "data/",
    "backups\\",
    "backups/",
    "docs\\adr",
    "docs/adr",
    "docs\\proposals",
    "docs/proposals",
    "docs\\creative",
    "docs/creative",
    "docs\\pipeline\\evidence",
    "docs/pipeline/evidence",
    "docs\\platform\\retro_runs",
    "docs/platform/retro_runs",
    "docs\\platform\\waves",
    "docs/platform/waves",
    "out\\",
    "out/",
    "reports\\",
    "reports/",
    "lab\\",
    "lab/",
    "node_modules",
    ".venv",
    "__pycache__",
    ".git",
    ".qoder",
]

EXEMPT_FILES = {
    "king_console/context_711.py",                                   # 8000 是 token count, 非端口
    "king_console\\context_711.py",
    "scripts/governance/fix_port_8000_references.py",                # 工具自身，docstring 记录历史
    "scripts\\governance\\fix_port_8000_references.py",
}

# ── 白名单目录（仅扫描这些目录下的文件，避免 docs/ out/ reports/ lab/ 等非源码目录）──
# 每项: (目录路径, 包含子目录, 文件后缀白名单)
WHITELIST_DIRS = [
    # 核心业务脚本
    ("scripts/testing",          True,  {".py"}),
    ("tests",                    True,  {".py", ".spec.ts", ".ts", ".js"}),
    ("scripts/archive",          True,  {".py"}),
    ("scripts/browser",          True,  {".ps1", ".bat", ".sh", ".py", ".js"}),
    ("scripts/browser_debug",    True,  {".ps1", ".bat", ".py"}),
    ("scripts/governance",       True,  {".py", ".ps1"}),
    ("scripts/diagnostics",      True,  {".ps1", ".py", ".bat"}),
    ("scripts/qa",               True,  {".js", ".py"}),
    ("scripts/ops",              True,  {".ps1", ".bat", ".py"}),
    ("scripts",                  False, {".ps1", ".bat"}),  # 根目录下的 .bat/.ps1
    # CI/CD
    (".github/workflows",        True,  {".yml", ".yaml"}),
    # 配置文件
    ("config",                   True,  {".json", ".yml", ".yaml", ".py", ".js"}),
    # 部署脚本
    ("operations",               True,  {".sh", ".py", ".yml", ".yaml", ".json"}),
    # API 规范 & 认证
    ("api",                      True,  {".yaml", ".yml", ".py"}),
    ("auth",                     True,  {".py"}),
    # 根目录脚本
    (".",                        False, {".bat", ".ps1", ".py", ".sh", ".mdc"}),
]

# ── 端口映射表（有序：优先匹配） ────────────────────────────
# (path_fragment_win, path_fragment_posix, target_port, label)

PORT_RULES = [
    (r"scripts\\testing",                 r"scripts/testing",                 8001, "测试脚本 → prod-api"),
    (r"tests\\",                          r"tests/",                          8001, "单元/集成测试 → prod-api"),
    (r"scripts\\archive",                 r"scripts/archive",                 8001, "归档运维脚本 → prod-api"),
    (r"scripts\\browser_debug",           r"scripts/browser_debug",           8001, "浏览器调试 → prod-api"),
    (r"scripts\\browser\\",               r"scripts/browser/",                8001, "浏览器工具 → prod-api"),
    (r"scripts\\governance",              r"scripts/governance",              8001, "治理工具 → prod-api"),
    (r"scripts\\diagnostics",             r"scripts/diagnostics",             8001, "诊断工具 → prod-api"),
    (r"scripts\\qa",                      r"scripts/qa",                      8001, "QA 脚本 → prod-api"),
    (r"scripts\\ops\\",                   r"scripts/ops/",                    8001, "运维脚本 → prod-api"),
    (r"\.github\\workflows",              r".github/workflows",               8001, "CI/CD → prod-api"),
    (r"config\\",                         r"config/",                         8001, "配置文件 → prod-api"),
    (r"operations\\",                     r"operations/",                     8001, "部署脚本"),
]

# 精确文件名匹配
EXACT_FILE_MAP = {
    "api/openapi.yaml":    8001,
    "api\\openapi.yaml":   8001,
}

# 后缀匹配（用于路径不在上述规则中的文件）
SUFFIX_DEFAULT_PORT = {
    ".py": 8001,
    ".js": 8001,
    ".ts": 8001,
    ".ps1": 8001,
    ".bat": 8001,
    ".sh": 8001,
    ".yml": 8001,
    ".yaml": 8001,
    ".json": 8001,
    ".md": 8001,
    ".mdc": 8001,
    ".html": 8001,
    ".spec.ts": 8001,
}

# ── 匹配模式 ──────────────────────────────────────────────

PORT_PATTERNS = [
    (re.compile(r'localhost:8000'),  "localhost"),
    (re.compile(r'127\.0\.0\.1:8000'), "127.0.0.1"),
]


def is_exempt(file_path: str) -> bool:
    """检查文件是否在豁免列表中"""
    # 检查豁免目录片段
    for frag in EXEMPT_DIR_FRAGMENTS:
        if frag in file_path:
            return True
    # 检查豁免文件名
    for exempt in EXEMPT_FILES:
        if file_path.endswith(exempt):
            return True
    return False


def get_target_port(file_path: str, rel_path: str) -> Optional[int]:
    """根据相对路径确定目标端口，返回 None 表示跳过"""
    if is_exempt(file_path):
        return None

    # 1. 精确文件名匹配
    for name, port in EXACT_FILE_MAP.items():
        if rel_path.endswith(name):
            return port

    # 2. 路径片段匹配（优先）
    for win_pat, posix_pat, port, _ in PORT_RULES:
        if win_pat in file_path or posix_pat in file_path:
            return port

    # 3. 后缀兜底
    p = Path(file_path)
    for suffix, port in SUFFIX_DEFAULT_PORT.items():
        if p.suffix == suffix or p.name.endswith(suffix):
            return port

    return None


def categorize_path(rel_path: str) -> str:
    """对路径做粗粒度分类，用于汇总统计"""
    p = rel_path.replace("\\", "/")
    for prefix, label in [
        ("scripts/testing", "scripts/testing"),
        ("tests/", "tests"),
        ("scripts/archive", "scripts/archive"),
        ("scripts/browser_debug", "scripts/browser_debug"),
        ("scripts/browser/", "scripts/browser"),
        ("scripts/governance", "scripts/governance"),
        ("scripts/diagnostics", "scripts/diagnostics"),
        ("scripts/qa", "scripts/qa"),
        ("scripts/ops/", "scripts/ops"),
        (".github/workflows", "CI workflows"),
        ("config/", "config"),
        ("operations/", "operations"),
        ("api/openapi.yaml", "api spec"),
    ]:
        if p.startswith(prefix):
            return label
    return "other"


def find_port_8000_refs(file_path: str) -> List[Tuple[int, str, str, int]]:
    """
    查找文件中所有 8000 端口引用
    返回: [(行号, 原文本, 替换后文本, 目标端口), ...]
    """
    results: List[Tuple[int, str, str, int]] = []
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception as e:
        print(f"  [WARN] 读取失败: {file_path}: {e}")
        return results

    target_port = get_target_port(file_path, file_path)
    if target_port is None:
        return results

    for i, line in enumerate(lines, 1):
        for pattern, host_type in PORT_PATTERNS:
            if pattern.search(line):
                new_line = pattern.sub(f"{host_type}:{target_port}", line)
                if new_line != line:
                    results.append((i, line.rstrip("\n"), new_line.rstrip("\n"), target_port))

    return results


def apply_fix(file_path: str, changes: List[Tuple[int, str, str, int]]) -> int:
    """应用修复到文件，返回修改行数。以文件为单位原子替换。"""
    if not changes:
        return 0

    target_port = changes[0][3]  # 同文件同目标端口

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        print(f"  [ERROR] 读取失败: {file_path}: {e}")
        return 0

    new_content = content.replace("localhost:8000", f"localhost:{target_port}")
    new_content = new_content.replace(f"127.0.0.1:8000", f"127.0.0.1:{target_port}")

    if new_content == content:
        return 0

    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(new_content)
        return len(changes)
    except Exception as e:
        print(f"  [ERROR] 写入失败: {file_path}: {e}")
        return 0


def collect_all_files(base_dir: str) -> List[str]:
    """白名单模式收集需要扫描的文件——只扫描指定目录下的指定文件类型"""
    base_path = Path(base_dir).resolve()
    files = []
    seen = set()  # 防重复

    for rel_subdir, recursive, suffix_set in WHITELIST_DIRS:
        target_dir = (base_path / rel_subdir).resolve()

        if not target_dir.exists():
            continue

        if recursive:
            for root, dirs, names in os.walk(str(target_dir)):
                # 跳过标准排除目录
                dirs[:] = [d for d in dirs
                           if d not in {".git", "__pycache__", "node_modules", ".venv", ".qoder"}
                           and not d.startswith(".")]

                for name in names:
                    file_path = os.path.join(root, name)
                    ext = os.path.splitext(name)[1].lower()
                    name_lower = name.lower()
                    if ext in suffix_set or any(name_lower.endswith(s.lower()) for s in suffix_set):
                        norm_path = os.path.normpath(file_path)
                        if norm_path not in seen:
                            seen.add(norm_path)
                            files.append(file_path)
        else:
            # 非递归：只扫描当前目录下的文件
            if target_dir.is_dir():
                for name in os.listdir(str(target_dir)):
                    file_path = os.path.join(str(target_dir), name)
                    if os.path.isfile(file_path):
                        ext = os.path.splitext(name)[1].lower()
                        name_lower = name.lower()
                        if ext in suffix_set or any(name_lower.endswith(s.lower()) for s in suffix_set):
                            norm_path = os.path.normpath(file_path)
                            if norm_path not in seen:
                                seen.add(norm_path)
                                files.append(file_path)

    return files


def scan_and_report(base_dir: str, apply: bool = False, verbose: bool = False) -> Dict:
    """主扫描逻辑"""
    base_path = Path(base_dir).resolve()
    all_files = collect_all_files(str(base_path))

    stats = {
        "scanned": 0,
        "files_with_hits": 0,
        "total_hits": 0,
        "exempt_skipped_files": 0,
        "exempt_skipped_hits": 0,
        "applied_files": 0,
        "applied_hits": 0,
        "by_category": OrderedDict(),
    }

    print(f"\n{'='*60}")
    print(f"  fix_port_8000_references.py — 全库 8000 端口引用扫描")
    print(f"  模式: {'** APPLY **' if apply else 'dry-run (预览，不修改)'}")
    print(f"  仓库: {base_path}")
    print(f"{'='*60}\n")

    file_count = 0
    for file_path in all_files:
        file_count += 1
        rel_path = os.path.relpath(file_path, str(base_path))

        # 检查豁免
        if is_exempt(file_path):
            # 豁免文件也检查一下是否有 8000 引用（仅做统计）
            exempt_hits = find_port_8000_refs(file_path)
            if exempt_hits:
                stats["exempt_skipped_files"] += 1
                stats["exempt_skipped_hits"] += len(exempt_hits)
                if verbose:
                    print(f"  [SKIP] {rel_path} ({len(exempt_hits)} 处豁免跳过)")
            stats["scanned"] += 1
            continue

        changes = find_port_8000_refs(file_path)
        if not changes:
            continue

        stats["scanned"] += 1
        stats["files_with_hits"] += 1
        stats["total_hits"] += len(changes)

        category = categorize_path(rel_path)
        stats["by_category"].setdefault(category, {"files": 0, "hits": 0})
        stats["by_category"][category]["files"] += 1
        stats["by_category"][category]["hits"] += len(changes)

        # 显示变更预览
        if verbose:
            print(f"\n  [{category}] {rel_path} → :{changes[0][3]}")
            for lineno, old, new, port in changes:
                old_clean = old.strip()
                new_clean = new.strip()
                print(f"    L{lineno}: {old_clean}")
                print(f"        → {new_clean}")
        else:
            print(f"  [{category:20s}] {rel_path} → :{changes[0][3]} ({len(changes)} 处)")

        # 应用
        if apply:
            applied = apply_fix(file_path, changes)
            if applied > 0:
                stats["applied_files"] += 1
                stats["applied_hits"] += applied

    # ── 汇总报告 ──
    print(f"\n{'─'*60}")
    print(f"  扫描结果汇总")
    print(f"{'─'*60}")
    print(f"  扫描文件数:      {stats['scanned']}")
    print(f"  命中文件数:      {stats['files_with_hits']}")
    print(f"  总命中数:        {stats['total_hits']}")
    if stats["exempt_skipped_hits"] > 0:
        print(f"  豁免命中 (跳过):  {stats['exempt_skipped_hits']} 处 ({stats['exempt_skipped_files']} 文件)")

    if stats["by_category"]:
        print(f"\n  按类别分布:")
        for cat, info in stats["by_category"].items():
            print(f"    {cat:25s}  {info['files']:3d} 文件  {info['hits']:3d} 处")

    if apply:
        print(f"\n  已应用: {stats['applied_files']} 文件, {stats['applied_hits']} 处替换")
    else:
        print(f"\n  dry-run 模式，未做任何修改。使用 --apply 执行替换。")

    print(f"{'─'*60}\n")

    return stats


def main():
    parser = argparse.ArgumentParser(
        description="批量修复全库 localhost:8000 / 127.0.0.1:8000 端口引用",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例:
  %(prog)s                    # dry-run 预览
  %(prog)s --apply            # 执行替换
  %(prog)s --apply --verbose  # 执行替换并显示每处变更
        """,
    )
    parser.add_argument("--dry-run", action="store_true", default=True,
                        dest="dry_run", help="预览模式（默认）")
    parser.add_argument("--apply", action="store_false",
                        dest="dry_run", help="执行替换")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="显示每处变更详情")
    parser.add_argument("--dir", default=None,
                        help="目标目录（默认：仓库根目录）")

    args = parser.parse_args()

    # 确定仓库根目录
    if args.dir:
        base_dir = os.path.abspath(args.dir)
    else:
        # 从脚本位置推断仓库根目录
        script_dir = Path(__file__).resolve().parent
        base_dir = script_dir.parent.parent  # scripts/governance/ → repo root

    if not os.path.isdir(base_dir):
        print(f"[ERROR] 无效目录: {base_dir}")
        sys.exit(1)

    if args.dry_run:
        print(">>> DRY-RUN 模式 <<< 仅预览，不修改文件")
    else:
        print(">>> APPLY 模式 <<< 将直接修改文件！")
        confirm = input("确认执行替换? (yes/no): ").strip().lower()
        if confirm != "yes":
            print("已取消。")
            sys.exit(0)

    scan_and_report(base_dir, apply=(not args.dry_run), verbose=args.verbose)


if __name__ == "__main__":
    main()
