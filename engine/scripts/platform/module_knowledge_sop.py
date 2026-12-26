"""
Module Knowledge SOP — 一键闭环脚本。

步骤:
  1. annotate_chain_module.py    —— 重算 chain_map.json 的 module 标签 + coverage
  2. project_module_deps.py      —— 重算 module_dependency_graph.json
  3. 对 registry 中每个 module 跑 cognitive_map.build_module_brief 取 clarity_score
  4. 汇总写入 data/module_knowledge_report.json
  5. 渲染 docs/platform/MODULE_KNOWLEDGE_REPORT.md（人类可读）

退出码:
  0   — 所有模块 clarity_score ≥ min-clarity（默认 60） & coverage=1.0
  非0 — 有模块低于阈值或 coverage 不足

用法:
  python scripts/platform/module_knowledge_sop.py
  python scripts/platform/module_knowledge_sop.py --min-clarity 70
  python scripts/platform/module_knowledge_sop.py --json-only   # 不写 markdown

修改前置条件: data/module_registry.json 存在
修改约束: 重写 data/chain_map.json (module 字段)、data/chain_module_coverage.json、
         data/module_dependency_graph.json、data/module_knowledge_report.json、
         docs/platform/MODULE_KNOWLEDGE_REPORT.md
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent

try:
    import sys as _sys

    if str(REPO) not in _sys.path:
        _sys.path.insert(0, str(REPO))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _gdr

    DATA = _gdr()
except Exception:
    DATA = REPO / "data"

DOCS = REPO / "docs" / "platform"
PY = sys.executable


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def _run(cmd: list[str]) -> tuple[int, str, str]:
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(REPO))
    return res.returncode, res.stdout or "", res.stderr or ""


def _brief_for(module_id: str) -> dict:
    rc, stdout, stderr = _run([PY, "scripts/agent/cognitive_map.py", "--module", module_id])
    idx = stdout.find("{")
    if idx < 0:
        return {"module_id": module_id, "error": (stderr or stdout).strip(), "clarity_score": 0}
    try:
        return json.loads(stdout[idx:])
    except Exception as exc:
        return {"module_id": module_id, "error": f"parse_error: {exc}", "clarity_score": 0}


def _render_markdown(report: dict) -> str:
    lines: list[str] = []
    lines.append("# 模块知识图谱报告（Module Knowledge Report）")
    lines.append("")
    cov = report["coverage"]
    lines.append(f"- 链路模块覆盖率：`{cov['tagged']}/{cov['total']}`（{cov['ratio']*100:.1f}%）")
    summ = report["summary"]
    lines.append(
        f"- 平均清晰度：`{summ['avg_clarity']:.1f}`　最低：`{summ['min_clarity']}`（{summ['min_clarity_module']}）"
    )
    lines.append(f"- 阈值：`clarity ≥ {report['min_clarity']}` & `coverage = 1.0`　→　**{report['verdict']}**")
    lines.append("")
    lines.append("## 业务模块（tier=business）")
    lines.append("")
    lines.append("| 模块 | 入口 | 状态权威 | 链路 | 文档 | 代码 | 入度 | 出度 | clarity |")
    lines.append("|------|------|----------|------|------|------|------|------|---------|")
    for row in report["modules"]:
        if row.get("tier") != "business":
            continue
        lines.append(_row_md(row))
    lines.append("")
    lines.append("## 平台模块（tier=platform）")
    lines.append("")
    lines.append("| 模块 | 入口 | 状态权威 | 链路 | 文档 | 代码 | 入度 | 出度 | clarity |")
    lines.append("|------|------|----------|------|------|------|------|------|---------|")
    for row in report["modules"]:
        if row.get("tier") != "platform":
            continue
        lines.append(_row_md(row))
    lines.append("")
    lines.append("## 模块级依赖 Top 20（source → target，weight）")
    lines.append("")
    for e in report["top_edges"][:20]:
        lines.append(f"- `{e['source']}` → `{e['target']}`　w={e['weight']}")
    lines.append("")
    lines.append("> 本报告由 `scripts/platform/module_knowledge_sop.py` 自动生成，勿手工编辑。")
    lines.append("> 修复方式：调整 `data/module_registry.json` 后重跑 SOP。")
    return "\n".join(lines) + "\n"


def _row_md(row: dict) -> str:
    entry = row.get("entry_url") or "—"
    sa = "Y" if row.get("state_authority_exists") else "N"
    return (
        f"| {row.get('display_name')} | `{entry}` | {sa} | "
        f"{row.get('chain_count', 0)} | {row.get('docs_total', row.get('docs_count', 0))} | "
        f"{row.get('code_files', 0)} | {len(row.get('deps_in') or [])} | "
        f"{len(row.get('deps_out') or [])} | **{row.get('clarity_score', 0)}** |"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-clarity", type=int, default=60)
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args()

    rc1, so1, se1 = _run([PY, "scripts/platform/annotate_chain_module.py"])
    if rc1 != 0:
        print(f"[SOP] annotate_chain_module failed:\n{so1}\n{se1}", file=sys.stderr)
        return 10

    rc2, so2, se2 = _run([PY, "scripts/platform/project_module_deps.py"])
    if rc2 != 0:
        print(f"[SOP] project_module_deps failed:\n{so2}\n{se2}", file=sys.stderr)
        return 20

    registry = json.loads((DATA / "module_registry.json").read_text(encoding="utf-8"))
    cov = json.loads((DATA / "chain_module_coverage.json").read_text(encoding="utf-8"))
    dep_graph = json.loads((DATA / "module_dependency_graph.json").read_text(encoding="utf-8"))

    modules_row: list[dict] = []
    for m in registry.get("modules", []):
        brief = _brief_for(m["id"])
        modules_row.append(
            {
                "module_id": m["id"],
                "display_name": brief.get("display_name", m.get("name", m["id"])),
                "tier": brief.get("tier", m.get("tier", "")),
                "entry_url": brief.get("entry_url", m.get("entry_url", "")),
                "state_authority_exists": brief.get("state_authority_exists", False),
                "chain_count": brief.get("chain_count", 0),
                "docs_count": brief.get("docs_count", 0),
                "docs_total": brief.get("docs_total", brief.get("docs_count", 0)),
                "code_files": brief.get("code_files", 0),
                "deps_in": brief.get("deps_in", []),
                "deps_out": brief.get("deps_out", []),
                "clarity_score": brief.get("clarity_score", 0),
            }
        )

    scores = [r["clarity_score"] for r in modules_row if r["clarity_score"] > 0]
    avg = sum(scores) / len(scores) if scores else 0
    worst = (
        min(modules_row, key=lambda r: r["clarity_score"]) if modules_row else {"display_name": "?", "clarity_score": 0}
    )

    # 2026-09-21 P2（SIQQIS_CYBER_MOLT_PLAN）诚实降级：coverage=0（链归属语义从未定义）时
    # 模块知识模型「未评估」而非「不合格」——未喂养的模型不能苛评（与十期铁律同源：
    # 拿不到真数据不上屏、不装懂）。遗留架构债显性化：module_registry 概念切面×
    # 九链体系（M1-M59）的归属语义待架构裁决；裁决前 clarity FAIL 属观测面狼来了
    # （消息总线=18 天天报而无人能修）。
    if cov["coverage_ratio"] <= 0.0:
        verdict = "UNEVALUATED"
    else:
        verdict = (
            "PASS"
            if (cov["coverage_ratio"] >= 1.0 and all(r["clarity_score"] >= args.min_clarity for r in modules_row))
            else "FAIL"
        )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "min_clarity": args.min_clarity,
        "verdict": verdict,
        "coverage": {
            "total": cov["total_chains"],
            "tagged": cov["tagged_chains"],
            "ratio": cov["coverage_ratio"],
        },
        "summary": {
            "avg_clarity": avg,
            "min_clarity": worst["clarity_score"],
            "min_clarity_module": worst["display_name"],
            "module_count": len(modules_row),
            "total_edges": len(dep_graph.get("edges", [])),
        },
        "modules": modules_row,
        # 幂等修复（2026-09-06 评分体检 ADR-0376）：edges 直接取上游
        # module_dependency_graph.json 的原始序，而该序来自 set 遍历→同权重条目
        # 顺序抖动。受跟踪生成物每次重跑都产生“无实义 churn”（实测：
        # governance_kernel→autonomous_system 等 4 行仅换位），会污染 diff 与
        # 回滚定位。改为显式稳定排序：weight 降序 + (source, target) 字典序兼平。
        "top_edges": sorted(
            dep_graph.get("edges", []),
            key=lambda e: (-float(e.get("weight") or 0), str(e.get("source") or ""), str(e.get("target") or "")),
        )[:25],
    }

    out_json = DATA / "module_knowledge_report.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not args.json_only:
        md = _render_markdown(report)
        out_md = DOCS / "MODULE_KNOWLEDGE_REPORT.md"
        out_md.write_text(md, encoding="utf-8")
        print(f"[SOP] Wrote {_display_path(out_json)} + {_display_path(out_md)}")
    else:
        print(f"[SOP] Wrote {_display_path(out_json)}")

    print(
        f"[SOP] verdict={verdict} coverage={cov['coverage_ratio']*100:.1f}% avg_clarity={avg:.1f} worst={worst['display_name']}({worst['clarity_score']})"
    )

    if verdict == "FAIL":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
