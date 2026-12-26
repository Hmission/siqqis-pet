"""
lint_static_url_helper — 扫所有产品域模板，发现 hard-code 字面量 static URL。

检测模式：
- 模板中 hard-code `/static/...`、`/dashboard/static/...`、`/editing/static/...` 等字面量
- JS/CSS 中 `url(/static/...)` 等引用
- 例外白名单：base.html 的 `<link rel="icon" href="/favicon.ico">`、JS navigator API 引用等

用法：
    python scripts/governance/lint_static_url_helper.py [--fix] [--json]
    --fix  可选，输出修复建议（不自动修改文件）
    --json 可选，输出 JSON 报告
"""

import json
import os
import re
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

_BASE = Path(__file__).resolve().parent.parent.parent

# 待扫描的模板目录
_SCAN_DIRS = [
    _BASE / "human_review" / "web_ui" / "templates",
    _BASE / "dashboard_center" / "web_ui" / "templates",
    _BASE / "settings_center" / "web_ui" / "templates",
    _BASE / "editing_center" / "templates",
]

# 例外白名单 — 条目含义：src/href/url 等于以下值时，不视为违规
_ALLOWED_HARDCODE = {
    # base.html favicon
    '/favicon.ico',
    # 可能是外部 CDN 引用
}

# 例外后缀 — 只检查这些文件
_TEMPLATE_EXTS = {".html", ".jinja", ".j2", ".jinja2", ".js", ".css"}

# 检测模式：HTML 中的 src/href、CSS 中的 url()
_PATTERNS = [
    # HTML src/href 中的 /static/... 字面量
    (r"""(?:src|href)\s*=\s*['"](/static/[^'"]+)['"]""", "html_attr"),
    # HTML src/href 中的 /dashboard/static/... 字面量
    (r"""(?:src|href)\s*=\s*['"](/dashboard/static/[^'"]+)['"]""", "html_attr"),
    # HTML src/href 中的 /editing/static/... 字面量
    (r"""(?:src|href)\s*=\s*['"](/editing/static/[^'"]+)['"]""", "html_attr"),
    # HTML src/href 中的 /settings/static/... 字面量
    (r"""(?:src|href)\s*=\s*['"](/settings/static/[^'"]+)['"]""", "html_attr"),
    # CSS/JS 中的 url(/static/...)
    (r"""url\(\s*['"]?(/static/[^'")\s]+)['"]?\s*\)""", "css_url"),
    # CSS/JS 中的 url(/dashboard/static/...)
    (r"""url\(\s*['"]?(/dashboard/static/[^'")\s]+)['"]?\s*\)""", "css_url"),
    # CSS/JS 中的 url(/editing/static/...)
    (r"""url\(\s*['"]?(/editing/static/[^'")\s]+)['"]?\s*\)""", "css_url"),
    # CSS/JS 中的 url(/settings/static/...)
    (r"""url\(\s*['"]?(/settings/static/[^'")\s]+)['"]?\s*\)""", "css_url"),
]


def _is_allowed(match_str: str) -> bool:
    """是否在白名单内"""
    for allowed in _ALLOWED_HARDCODE:
        if match_str == allowed or match_str.endswith(allowed):
            return True
    # 允许 JS 中的 navigator API 引用
    if "navigator" in match_str.lower():
        return True
    return False


def _infer_correct_helper(match_str: str) -> str | None:
    """推测正确的 helper 调用"""
    if match_str.startswith("/dashboard/static/"):
        rel = match_str[len("/dashboard/static/"):]
        return f"{{{{ dashboard_static('{rel}') }}}}"
    elif match_str.startswith("/editing/static/"):
        rel = match_str[len("/editing/static/"):]
        return f"{{{{ editing_static('{rel}') }}}}"
    elif match_str.startswith("/static/"):
        rel = match_str[len("/static/"):]
        return f"{{{{ static_url('{rel}') }}}}"
    elif match_str.startswith("/settings/static/"):
        rel = match_str[len("/settings/static/"):]
        return f"{{{{ static_url('{rel}') }}}}（settings 无域专属，走主域共享）"
    return None


def run_lint() -> dict:
    """执行 lint，返回违规清单"""
    violations = []

    for scan_dir in _SCAN_DIRS:
        if not scan_dir.is_dir():
            continue
        for root, _dirs, files in os.walk(str(scan_dir)):
            for fname in files:
                ext = Path(fname).suffix.lower()
                if ext not in _TEMPLATE_EXTS:
                    continue
                fp = Path(root) / fname
                rel_fp = fp.relative_to(_BASE).as_posix()
                try:
                    text = fp.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue

                for line_no, line in enumerate(text.splitlines(), 1):
                    for pattern, match_type in _PATTERNS:
                        for m in re.finditer(pattern, line, re.IGNORECASE):
                            matched_url = m.group(1)
                            if _is_allowed(matched_url):
                                continue

                            col = line.index(m.group(0)) + 1
                            violations.append({
                                "file": rel_fp,
                                "line": line_no,
                                "column": col,
                                "matched_url": matched_url,
                                "match_type": match_type,
                                "suggestion": _infer_correct_helper(matched_url) or "使用对应的 Jinja helper 替代 hard-code 字面量",
                            })

    report = {
        "summary": {
            "total_violations": len(violations),
            "scanned_dirs": [str(d) for d in _SCAN_DIRS if d.is_dir()],
        },
        "violations": sorted(violations, key=lambda x: (x["file"], x["line"], x["column"])),
    }

    return report


def main():
    import argparse
    parser = argparse.ArgumentParser(description="扫模板 hard-code static URL 字面量")
    parser.add_argument("--fix", action="store_true", help="输出修复建议")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args()

    report = run_lint()

    # 写入数据文件
    out_dir = _BASE / "data" / "governance"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "static_lint_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    s = report["summary"]
    print(f"=== Static URL 字面量 Lint ===")
    print(f"违规总数: {s['total_violations']}")
    print(f"")

    if not report["violations"]:
        print("✅ 未发现 hard-code 字面量违规")
        return

    print(f"📋 违规清单:")
    for v in report["violations"]:
        print(f"  {v['file']}:{v['line']}:{v['column']}  {v['matched_url']}")
        if args.fix and v["suggestion"]:
            print(f"    → 建议: {v['suggestion']}")

    print(f"\n完整报告已写入: {out_path}")


if __name__ == "__main__":
    main()
