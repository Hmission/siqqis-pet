"""
audit_domain_static_misroute — 域级静态资源 Helper 正确性审计

## 扫描对象
全站 5 个域（dashboard/editing/settings/courses/meiyu）的所有 HTML 模板中
`<domain>_static('path')` 引用，对比该 domain 的物理 static 目录：
- 物理在 domain static 目录 → OK
- 物理在 human_review/web_ui/static/（主域）→ MISROUTE_SHARED（模板 helper 误把共享资源当域独占）
- 两处都不在 → MISSING

## 与 audit_dashboard_static_ownership.py 的分工
| 脚本 | 职责 | 维度 |
|---|---|---|
| `audit_dashboard_static_ownership.py` | 扫 human_review 物理文件 → 判哪些被多域引用（共享态）/ 哪些被单域独占（独占候选） | **物理归属** |
| `audit_domain_static_misroute.py`（本脚本） | 扫模板 helper 调用 → 判引用路径与物理归属是否一致 | **Helper 正确性** |

两者正交互补：ownership 审计正确报告了 0 独占候选，但没报告"共享资源被错误地用 dashboard_static() 引用"；
misroute 审计补全了此盲点（Wave I / 2026-05-23）。

## 误判风险
- 若某域存在多个 static 挂载点（如主域 human_review + 域专属同时挂），本脚本只查域专属 static 目录，
  不查主域挂载 → 共享资源会归类为 MISROUTE_SHARED（这是正确的期望行为，非误判）
- 脚本只读模板文件，不执行 Jinja2 渲染 → 动态构造的 helper 调用（如 {{ helper('prefix_' + var) }}）会漏检
- 默认模式 report-only（exit=0）→ 人读 / CI dry-run
- `--strict` 模式：misroute>0 → exit=1，用于 pre-commit / CI 阻断

## 使用
```powershell
# report-only（默认）
python scripts/governance/audit_domain_static_misroute.py

# strict 模式（CI / pre-commit）
python scripts/governance/audit_domain_static_misroute.py --strict
```

落盘：`data/governance/domain_static_misroute_audit.json`
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[2]

# (helper_name, templates_dir, static_dir)
DOMAINS: List[Tuple[str, Path, Path]] = [
    ("dashboard_static", ROOT / "dashboard_center" / "web_ui" / "templates", ROOT / "dashboard_center" / "web_ui" / "static"),
    ("editing_static",   ROOT / "editing_center" / "templates", ROOT / "editing_center" / "static"),
    ("settings_static",  ROOT / "settings_center" / "web_ui" / "templates", ROOT / "settings_center" / "web_ui" / "static"),
    ("courses_static",   ROOT / "courses_center" / "web_ui" / "templates", ROOT / "courses_center" / "web_ui" / "static"),
    ("meiyu_static",     ROOT / "meiyu_creative_center" / "web_ui" / "templates", ROOT / "meiyu_creative_center" / "web_ui" / "static"),
]

MAIN_STATIC = ROOT / "human_review" / "web_ui" / "static"


def scan_domain(helper: str, tpl_dir: Path, static_dir: Path) -> List[Dict]:
    rows: List[Dict] = []
    if not tpl_dir.exists():
        return rows
    pat = re.compile(re.escape(helper) + r"\(\s*['\"]([^'\"]+)['\"]\s*\)")
    for tpl in sorted(tpl_dir.rglob("*.html")):
        try:
            text = tpl.read_text(encoding="utf-8")
        except Exception:
            continue
        for m in pat.finditer(text):
            rel = m.group(1).lstrip("/")
            physical_in_domain = (static_dir / rel.replace("/", "\\")).exists() if sys.platform == "win32" else (static_dir / rel).exists()
            physical_in_main = (MAIN_STATIC / rel.replace("/", "\\")).exists() if sys.platform == "win32" else (MAIN_STATIC / rel).exists()
            status = "OK" if physical_in_domain else ("MISROUTE_SHARED" if physical_in_main else "MISSING")
            rows.append({
                "template": str(tpl.relative_to(ROOT)).replace("\\", "/"),
                "helper": helper,
                "resource": rel,
                "status": status,
                "physical_in_domain": physical_in_domain,
                "physical_in_main": physical_in_main,
            })
    return rows


def main(strict: bool = False) -> int:
    all_rows: List[Dict] = []
    for helper, tpl, st in DOMAINS:
        rows = scan_domain(helper, tpl, st)
        all_rows.extend(rows)

    misroute = [r for r in all_rows if r["status"] == "MISROUTE_SHARED"]
    missing = [r for r in all_rows if r["status"] == "MISSING"]
    ok = [r for r in all_rows if r["status"] == "OK"]

    print(f"[audit_domain_static_misroute] 扫描完成")
    print(f"  total_refs   = {len(all_rows)}")
    print(f"  OK           = {len(ok)}")
    print(f"  MISROUTE     = {len(misroute)}   (引用了 domain_static，但物理在 human_review/static —— 这些会 404)")
    print(f"  MISSING      = {len(missing)}   (两个域 static 都找不到)")
    print()

    if misroute:
        print("=== MISROUTE 明细（按模板分组） ===")
        by_tpl: Dict[str, List[str]] = {}
        for r in misroute:
            by_tpl.setdefault(r["template"], []).append(f"{r['helper']}('{r['resource']}')")
        for tpl, items in sorted(by_tpl.items()):
            print(f"\n  {tpl}")
            for it in items:
                print(f"    - {it}")

    if missing:
        print("\n=== MISSING 明细 ===")
        for r in missing:
            print(f"  {r['template']}  {r['helper']}('{r['resource']}')")

    out = ROOT / "data" / "governance" / "domain_static_misroute_audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "summary": {"total": len(all_rows), "ok": len(ok), "misroute": len(misroute), "missing": len(missing)},
        "misroute": misroute,
        "missing": missing,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n落盘: {out.relative_to(ROOT)}")

    if strict and misroute:
        print(f"\n[FAIL] --strict mode: {len(misroute)} misroute(s) found → exit=1")
        return 1
    if strict:
        print(f"\n[PASS] --strict mode: 0 misroute")
    return 0


if __name__ == "__main__":
    strict = "--strict" in sys.argv
    sys.exit(main(strict=strict))
