"""
audit_dashboard_static_ownership — 扫 human_review/web_ui/static/ 资源引用情况
输出候选独占清单（仅被 dashboard 域引用 → 可搬至 dashboard_center/web_ui/static/）
和风险清单（被 ≥2 域引用 → 留主域共享）。

用法：
    python scripts/governance/audit_dashboard_static_ownership.py [--json]
    --json 可选，只输出 JSON 到 stdout（供其他工具消费）
    默认会把完整报告写入 data/governance/static_ownership_audit.json
"""

import json
import os
import re
from collections import defaultdict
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

# 待扫描的主域 static 目录
_MAIN_STATIC = _BASE / "human_review" / "web_ui" / "static"
# 各域模板目录
_TEMPLATE_DIRS = {
    "dashboard": _BASE / "dashboard_center" / "web_ui" / "templates",
    "human_review": _BASE / "human_review" / "web_ui" / "templates",
    "settings": _BASE / "settings_center" / "web_ui" / "templates",
    "editing": _BASE / "editing_center" / "templates",
}

# 扫描的文件后缀
_ASSET_EXTS = {".css", ".js", ".woff", ".woff2", ".ttf", ".eot", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}
# 模板后缀
_TEMPLATE_EXTS = {".html", ".jinja", ".j2", ".jinja2"}


def _scan_static_assets(static_dir: Path) -> list[dict]:
    """扫描 static_dir 下所有资源文件，返回 [{rel_path, ext, size}]"""
    assets = []
    for root, _dirs, files in os.walk(str(static_dir)):
        for fname in files:
            ext = Path(fname).suffix.lower()
            if ext not in _ASSET_EXTS:
                continue
            full = Path(root) / fname
            rel = full.relative_to(static_dir).as_posix()
            assets.append({
                "rel_path": rel,
                "ext": ext,
                "size": full.stat().st_size,
            })
    return assets


def _scan_template_references(template_dir: Path) -> set[str]:
    """扫模板目录下所有模板文件，提取引用的 static 资源相对路径"""
    refs = set()
    if not template_dir.is_dir():
        return refs
    for root, _dirs, files in os.walk(str(template_dir)):
        for fname in files:
            ext = Path(fname).suffix.lower()
            if ext not in _TEMPLATE_EXTS:
                continue
            fp = Path(root) / fname
            try:
                text = fp.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            # 匹配 static_url('...') / dashboard_static('...') 等 Jinja helper
            for m in re.finditer(r"""(?:static_url|dashboard_static|editing_static|settings_static)\s*\(\s*['"]([^'"]+)['"]""", text):
                refs.add(m.group(1))
            # 匹配 hard-code 字面量 /static/...
            for m in re.finditer(r"""(?:src|href)\s*=\s*['"]/(?:static|dashboard/static|editing/static|settings/static)/([^'"]+)""", text, re.IGNORECASE):
                refs.add(m.group(1))
            # 匹配 JS/CSS 中的 url(/static/...)
            for m in re.finditer(r"""url\(\s*['"]?/(?:static|dashboard/static|editing/static|settings/static)/([^'")\s]+)""", text):
                refs.add(m.group(1))
    return refs


def _match_asset_to_ref(asset_rel: str, refs: set[str]) -> bool:
    """判断 asset_rel 是否被 refs 中的任意条目引用（支持子路径匹配）"""
    for ref in refs:
        # 精确匹配 asset_rel 整体或作为前缀
        if asset_rel == ref or asset_rel.startswith(ref.rstrip("/") + "/"):
            return True
        # ref 可能只包含文件名部分
        if asset_rel.endswith("/" + ref) or asset_rel == ref:
            return True
    return False


def run_audit() -> dict:
    """执行审计，返回完整报告"""
    assets = _scan_static_assets(_MAIN_STATIC)
    total_assets = len(assets)

    # 预扫各域模板引用集
    domain_refs = {}
    for domain, d in _TEMPLATE_DIRS.items():
        domain_refs[domain] = _scan_template_references(d)

    # 逐个资产统计
    exclusive_candidates = []  # 仅被 dashboard 域引用
    shared_assets = []  # 被 ≥2 域引用
    unreferenced = []  # 未被任何域引用
    risk_items = []  # 被非 dashboard 域引用且是强绑定

    for asset in assets:
        matched_domains = []
        for domain, refs in domain_refs.items():
            if _match_asset_to_ref(asset["rel_path"], refs):
                matched_domains.append(domain)

        domains_str = ",".join(matched_domains) if matched_domains else "(none)"
        entry = {
            "rel_path": asset["rel_path"],
            "ext": asset["ext"],
            "size": asset["size"],
            "referenced_by": matched_domains,
        }

        if len(matched_domains) == 0:
            unreferenced.append(entry)
        elif set(matched_domains) == {"dashboard"}:
            exclusive_candidates.append(entry)
        elif len(matched_domains) >= 2:
            shared_assets.append(entry)
        else:
            # 仅被非 dashboard 的单域引用
            risk_items.append(entry)

    report = {
        "meta": {
            "scanned_static_dir": str(_MAIN_STATIC),
            "total_assets": total_assets,
            "scanned_domains": list(_TEMPLATE_DIRS.keys()),
        },
        "summary": {
            "exclusive_dashboard": len(exclusive_candidates),
            "shared_multi_domain": len(shared_assets),
            "unreferenced": len(unreferenced),
            "single_other_domain": len(risk_items),
        },
        "exclusive_candidates": sorted(exclusive_candidates, key=lambda x: x["rel_path"]),
        "shared_assets": sorted(shared_assets, key=lambda x: x["rel_path"]),
        "unreferenced": sorted(unreferenced, key=lambda x: x["rel_path"]),
        "risk_items": sorted(risk_items, key=lambda x: x["rel_path"]),
    }

    return report


def main():
    import argparse
    parser = argparse.ArgumentParser(description="扫描 human_review/web_ui/static/ 资源域所有权")
    parser.add_argument("--json", action="store_true", help="仅输出 JSON 到 stdout")
    args = parser.parse_args()

    report = run_audit()

    # 写入数据文件
    out_dir = _BASE / "data" / "governance"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "static_ownership_audit.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    s = report["summary"]
    print(f"=== Static 资源域所有权审计 ===")
    print(f"扫描目录: {report['meta']['scanned_static_dir']}")
    print(f"总资产数: {report['meta']['total_assets']}")
    print(f"")
    print(f"📊 摘要")
    print(f"  dashboard 域独占候选: {s['exclusive_dashboard']} 个（可搬迁）")
    print(f"  多域共享（留主域）: {s['shared_multi_domain']} 个")
    print(f"  未被引用: {s['unreferenced']} 个")
    print(f"  其他单域引用: {s['risk_items']} 个")
    print(f"")

    if report["exclusive_candidates"]:
        print(f"📋 dashboard 独占候选清单:")
        for a in report["exclusive_candidates"]:
            print(f"  {a['rel_path']} ({a['size']} bytes)")
    if report["shared_assets"]:
        print(f"📋 多域共享资产（禁止搬迁）:")
        for a in report["shared_assets"]:
            print(f"  {a['rel_path']} (引用域: {', '.join(a['referenced_by'])})")
    if report["unreferenced"]:
        print(f"⚠️ 未被引用（可考虑清理）:")
        for a in report["unreferenced"]:
            print(f"  {a['rel_path']}")
    if report["risk_items"]:
        print(f"⚠️ 非 dashboard 单域引用（需手动确认）:")
        for a in report["risk_items"]:
            print(f"  {a['rel_path']} (引用域: {', '.join(a['referenced_by'])})")

    print(f"\n完整报告已写入: {out_path}")


if __name__ == "__main__":
    main()
