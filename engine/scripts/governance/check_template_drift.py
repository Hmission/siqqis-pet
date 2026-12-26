#!/usr/bin/env python
"""
模板双源漂移检查 · ADR-0129 防退化门禁

检查项:
  1. 各域 app 的 _TEMPLATES_DIR 指向正确的域目录（非 human_review）
  2. human_review 中不应存在已迁移域的前缀模板（dashboard_*, monitor_*, governance_*, etc.）
  3. human_review 中剩余域前缀模板的迁移提醒

用法:
  python scripts/governance/check_template_drift.py          # 检查全部
  python scripts/governance/check_template_drift.py --fix    # 输出修复建议

SSOT: docs/platform/SERVICE_PORT_TOPOLOGY_SSOT.md
ADR:  docs/adr/ADR-0129-kg-cockpit-template-merge-settings-vs-human-review.md
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

EXIT_OK = 0
EXIT_WARN = 1
EXIT_ERROR = 2

# 域 → (app 文件, 目标模板目录, 模板前缀列表)
DOMAIN_REGISTRY = {
    "settings": {
        "app_file": "api/settings_app.py",
        "target_dir": "settings_center/web_ui/templates",
        "prefixes": ["settings_"],
    },
    "monitor": {
        "app_file": "api/monitor_endpoints.py",
        "target_dir": "settings_center/web_ui/templates",
        "prefixes": ["monitor_"],
    },
    "governance": {
        "app_file": "api/settings_router.py",
        "target_dir": "settings_center/web_ui/templates",
        "prefixes": ["governance_"],
    },
    "dashboard": {
        "app_file": "api/dashboard_app.py",
        "target_dir": "dashboard_center/web_ui/templates",
        "prefixes": ["dashboard_", "task_trace"],
    },
    "editing": {
        "app_file": "editing_center/app.py",
        "target_dir": "editing_center/templates",
        "prefixes": ["review_", "review_editing_", "review_collaboration_"],
    },
    "archive": {
        "app_file": "human_review/api/archive_app.py",
        "target_dir": "archive/templates",
        "prefixes": ["archive-"],
    },
    "meiyu": {
        "app_file": "start_meiyu_server.py",
        "target_dir": "meiyu/templates",
        "prefixes": ["meiyu-"],
    },
    "creative": {
        "app_file": "start_creative_server.py",
        "target_dir": "creative/templates",
        "prefixes": ["creative-"],
    },
    "course": {
        "app_file": "start_course_server.py",
        "target_dir": "courses/templates",
        "prefixes": ["course-", "course_"],
    },
    "lab": {
        "app_file": "start_lab_server.py",
        "target_dir": "lab/templates",
        "prefixes": ["lab_", "debug_"],
    },
    "dispatch": {
        "app_file": "start_dispatch_server.py",
        "target_dir": "dispatch/templates",
        "prefixes": ["dispatch"],
    },
    "video": {
        "app_file": "start_production_server.py",
        "target_dir": "video_center/templates",
        "prefixes": ["video_"],
    },
    "system_mgmt": {
        "app_file": "api/settings_router.py",
        "target_dir": "settings_center/web_ui/templates",
        "prefixes": ["system_management"],
    },
}


def check_app_template_dirs() -> list[str]:
    """检查各域 app 的主模板目录是否指向正确的域目录（非 human_review）。
    
    注意：_SHARED_TEMPLATES_DIR / _shared_tpl_dir 指向 human_review 是正确的（共享基础设施模板）。
    仅检查主模板变量。
    """
    errors = []

    # (app_file, primary_var_name, expected_target, domain)
    app_checks = [
        ("api/settings_app.py", "_TEMPLATES_DIR", "settings_center", "settings"),
        ("api/monitor_endpoints.py", "templates_dir", "settings_center", "monitor"),
        ("api/settings_router.py", "templates_dir", "settings_center", "governance"),
        ("api/dashboard_app.py", "_tpl_dir", "dashboard_center", "dashboard"),
        ("editing_center/app.py", "_TEMPLATES_DIR", "editing_center", "editing"),
    ]

    for app_file, var_name, expected_target, domain in app_checks:
        app_path = REPO_ROOT / app_file
        if not app_path.exists():
            errors.append(f"WARNING: {app_file} not found (domain: {domain})")
            continue

        source = app_path.read_text(encoding="utf-8")

        # Find the primary variable assignment
        # Match: var_name = <expression containing "human_review">
        # Exclude lines where the variable name contains SHARED/shared
        pattern = rf'^(?!.*_SHARED)(?!.*_shared_).*?{re.escape(var_name)}\s*=\s*(.*"human_review".*)$'
        match = re.search(pattern, source, re.MULTILINE)
        if match:
            errors.append(
                f"ERROR: {app_file} {var_name} points to human_review. "
                f"Must point to {expected_target} (domain: {domain})"
            )

    return errors


def check_human_review_residuals() -> list[str]:
    """检查 human_review 中是否有已迁移域的残留模板。"""
    errors = []
    hr_templates = REPO_ROOT / "human_review" / "web_ui" / "templates"

    if not hr_templates.exists():
        errors.append(f"ERROR: {hr_templates} not found")
        return errors

    # Collect all migrated prefixes
    migrated_prefixes = {}
    for domain, info in DOMAIN_REGISTRY.items():
        for prefix in info["prefixes"]:
            migrated_prefixes[prefix] = (domain, info["target_dir"])

    # Check for residual files
    for prefix, (domain, target_dir) in migrated_prefixes.items():
        for fpath in sorted(hr_templates.glob(f"{prefix}*.html")):
            rel = fpath.relative_to(REPO_ROOT)
            errors.append(
                f"ERROR: {rel} should have been migrated to {target_dir} "
                f"(domain: {domain}, prefix: {prefix})"
            )

    return errors


def check_unmigrated_domain_templates() -> list[str]:
    """提醒 human_review 中尚未迁移的域模板。"""
    warnings = []
    hr_templates = REPO_ROOT / "human_review" / "web_ui" / "templates"

    if not hr_templates.exists():
        return warnings

    # Known migrated prefixes (should NOT exist in human_review)
    migrated = set()
    for info in DOMAIN_REGISTRY.values():
        for prefix in info["prefixes"]:
            migrated.add(prefix)

    # Shared infrastructure (OK to remain)
    shared_patterns = {
        "base.html", "login.html", "register.html", "product-shell-base.html",
        "admin_info.html", "aisy_management.html",
    }

    # Scan for domain-prefixed files that haven't been migrated
    for fpath in sorted(hr_templates.glob("*.html")):
        name = fpath.name

        # Skip shared infrastructure (including underscore-prefixed partials)
        if name in shared_patterns or name.startswith("_"):
            continue

        # Check if file matches any migrated prefix
        is_migrated = False
        for prefix in migrated:
            if name.startswith(prefix):
                is_migrated = True
                break

        if not is_migrated:
            # This is an unmigrated domain template - issue a warning
            # Extract prefix for categorization
            m = re.match(r'^([a-z]+(?:[_-][a-z]+)*)[_-]', name)
            prefix_hint = m.group(1) if m else "unknown"
            warnings.append(
                f"INFO: {name} in human_review (prefix: {prefix_hint}) — "
                f"pending migration analysis"
            )

    return warnings


def main() -> int:
    fix_mode = "--fix" in sys.argv

    all_errors = []
    all_errors.extend(check_app_template_dirs())
    all_errors.extend(check_human_review_residuals())
    unmigrated = check_unmigrated_domain_templates()

    if fix_mode and all_errors:
        print("=== 修复建议 ===")
        for err in all_errors:
            print(f"  {err}")
        print("\n请按照 ADR-0129 模式手动修复上述问题。")
        return EXIT_WARN

    if all_errors:
        has_errors = any("ERROR:" in e for e in all_errors)
        print(f"=== 模板双源漂移检查: {len(all_errors)} 项错误 ===")
        for err in all_errors:
            print(f"  {err}")
        if unmigrated:
            print(f"\n=== 待迁移提醒: {len(unmigrated)} 项 ===")
            for w in unmigrated[:10]:
                print(f"  {w}")
            if len(unmigrated) > 10:
                print(f"  ... +{len(unmigrated) - 10} more")
        print(f"\n检查结果: {'FAILED' if has_errors else 'WARNING'}")
        return EXIT_ERROR if has_errors else EXIT_WARN

    # No errors, but show unmigrated info
    if unmigrated:
        print(f"=== 模板双源漂移检查: PASSED (with {len(unmigrated)} pending migrations) ===")
        for w in unmigrated[:5]:
            print(f"  {w}")
        if len(unmigrated) > 5:
            print(f"  ... +{len(unmigrated) - 5} more")
        return EXIT_WARN

    print("=== 模板双源漂移检查: PASSED ===")
    print("  All domain templates migrated to SSOT directories.")
    print("  No drift detected.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
