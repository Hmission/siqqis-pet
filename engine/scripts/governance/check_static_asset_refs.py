#!/usr/bin/env python3
"""
静态资源引用一致性检查 · ADR-0204 防退化门禁

检查项:
  扫描所有 staged 的 .html 模板文件，提取以下引用:
    - static_url('js/xxx.js')     → human_review/web_ui/static/js/xxx.js
    - shared_static('js/xxx.js')  → shared/static/js/xxx.js
    - dashboard_static('js/xxx.js') → dashboard_center/web_ui/static/js/xxx.js
    - static_url('css/xxx.css')   → human_review/web_ui/static/css/xxx.css
  验证物理文件存在。

用法:
  python scripts/governance/check_static_asset_refs.py          # 检查 staged 文件
  python scripts/governance/check_static_asset_refs.py --all    # 检查全部模板
  python scripts/governance/check_static_asset_refs.py path/to/template.html  # 检查单文件

SSOT: AGENTS.md §5.8 前端源码目录写入防护
ADR:  docs/adr/ADR-0204-domain-scoped-static-assets.md
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple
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

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

EXIT_OK = 0
EXIT_ERROR = 1

# 引用模式: static_url('js/xxx.js') 或 shared_static('js/xxx.js') 等
# 匹配: {{ helper_name('path/to/asset.js') }}
PATTERN = re.compile(
    r"""\{\{\s*(static_url|shared_static|dashboard_static)\s*\(\s*['"]([^'"]+)['"]\s*\)\s*\}\}""",
    re.DOTALL,
)

# Helper → 物理目录映射
HELPER_TO_DIR = {
    "static_url": REPO_ROOT / "human_review" / "web_ui" / "static",
    "shared_static": REPO_ROOT / "shared" / "static",
    "dashboard_static": REPO_ROOT / "dashboard_center" / "web_ui" / "static",
}

# 仅检查 .js/.css 资源（忽略 images/fonts/textures 等）
CHECK_EXTENSIONS = {".js", ".css"}


def get_staged_files() -> List[Path]:
    """获取 git staged 的 .html 文件列表。"""
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            timeout=10, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            return []
        files = []
        for line in result.stdout.strip().split("\n"):
            if line.endswith(".html"):
                files.append(REPO_ROOT / line)
        return [f for f in files if f.exists()]
    except (subprocess.TimeoutExpired, Exception):
        return []


def get_all_templates() -> List[Path]:
    """获取仓库中所有 .html 模板文件。"""
    patterns = [
        "**/templates/**/*.html",
        "**/web_ui/templates/**/*.html",
    ]
    files = []
    for pat in patterns:
        files.extend(REPO_ROOT.glob(pat))
    return sorted(set(files))


def check_file(filepath: Path) -> List[Tuple[str, str, str, str]]:
    """
    检查单个模板文件中的静态资源引用。

    Returns:
        违规列表: [(helper, ref_path, expected_file, error_msg)]
    """
    violations = []
    try:
        content = filepath.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return [("READ_ERROR", str(filepath), "", str(e))]

    for match in PATTERN.finditer(content):
        helper = match.group(1)
        ref_path = match.group(2).strip()

        # 仅检查 .js/.css
        ext = Path(ref_path).suffix.lower()
        if ext not in CHECK_EXTENSIONS:
            continue

        base_dir = HELPER_TO_DIR.get(helper)
        if not base_dir:
            continue  # 未映射的 helper 跳过

        expected_file = base_dir / ref_path
        if not expected_file.exists():
            rel_path = expected_file.relative_to(REPO_ROOT)
            violations.append((
                helper,
                ref_path,
                str(rel_path),
                f"文件不存在: {rel_path}",
            ))

    return violations


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="静态资源引用一致性检查")
    parser.add_argument("--all", action="store_true", help="检查全部模板（而非仅 staged）")
    parser.add_argument("files", nargs="*", help="指定检查的文件路径")
    args = parser.parse_args()

    if args.files:
        files = [REPO_ROOT / f for f in args.files]
    elif args.all:
        files = get_all_templates()
    else:
        files = get_staged_files()

    if not files:
        return EXIT_OK

    total_violations = 0
    checked = 0

    for filepath in files:
        violations = check_file(filepath)
        if violations:
            rel = filepath.relative_to(REPO_ROOT)
            print(f"  ❌ {rel}")
            for helper, ref_path, expected, msg in violations:
                print(f"     {helper}('{ref_path}') → {msg}")
                total_violations += 1
        checked += 1

    if total_violations > 0:
        print(f"\n[static-asset-refs] ❌ {total_violations} 个静态资源引用不一致（{checked} 个模板已检查）")
        print("  修复:")
        print("    1) 确认文件已迁移到正确目录（shared/static/ 或 域目录）")
        print("    2) 更新模板中的 helper: static_url() / shared_static() / dashboard_static()")
        print("    3) 应急逃生: 环境变量 SIQQIS_SKIP_STATIC_REFS=1")
        return EXIT_ERROR

    if checked > 0:
        print(f"[static-asset-refs] ✅ {checked} 个模板引用一致性检查通过")

    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
