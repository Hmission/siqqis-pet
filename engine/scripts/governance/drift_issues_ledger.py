"""
Drift Issues 台账生成器 (SYSTEM_SELF_HEAL_SOP §I.5 · v0.9.0)

背景
====
`cross_validator` 每日由 daemon `_step_ignorance_probe` 自动跑一遍 · 报告落在
`data/governance/cross_validation_report.json`。但原报告只按 check 分桶
(path_references / api_references / rule_cross_refs / knowledge_freshness) ·
没有按"引用源热点"/"路径前缀桶"/"分档档口"归类 · 下游 L1-L2 治理无抓手。

本脚本复用 §I.v0.8.1 的 ledger 模板语义:
  - 读 cross_validator 原始报告 (不重跑 · 复用 daemon 已产出的数据)
  - 按 dimension 分桶 (path / api)
  - 按 hot source docs (top 10) · 按 prefix 桶统计分布
  - 每条 issue 打档: L0-autopurge / L1-human-review / L2-draft
  - 分档规则简单可审 · 顺序敏感 · 优先 L2 draft 区 → L0 autopurge → 兜底 L1 review
  - 落盘 `data/_governance/drift_issues_<YYYY-MM-DD>.json`

用法
====
    python scripts/governance/drift_issues_ledger.py                # 写默认位置
    python scripts/governance/drift_issues_ledger.py --json         # stdout JSON
    python scripts/governance/drift_issues_ledger.py --out path.json

不重跑 cross_validator 的设计
===========================
daemon 每小时跑一遍 · 报告新鲜度 ≤ 1h。ledger 只是"视图加工" ·
不该重跑（重跑 ~5s · 对监控面板是额外抖动）。若报告陈旧:
  - 手工刷新: `python scripts/governance/cross_validator.py`
  - 等待 daemon 下一轮 (<1h)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from utils.env_bootstrap import bootstrap as _bootstrap  # noqa: E402

_bootstrap(verbose=False)

from utils.storage_roots import get_data_root  # noqa: E402

_DATA_ROOT = get_data_root()
_REPORT_PATH = _DATA_ROOT / "governance" / "cross_validation_report.json"
_OUT_DIR = _DATA_ROOT / "_governance"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ────────────────────────────────────────────────────────────────
# 分档规则 (顺序敏感: 先 L2 draft → 再 L0 autopurge → 兜底 L1 review)
# ────────────────────────────────────────────────────────────────
#
# 档口语义:
#   L2_draft       referenced_by 全部位于草稿/归档区 · 未进入正式文档链
#                  · 优先级低 · 不急修 · 等草稿作者自治
#   L0_autopurge   被引用的目标明确在 _trash / archived / 已删区
#                  · 或 referenced_by 的文档本身在 _trash
#                  · 可安全剪除引用 (autopurge 候选)
#   L1_review      被正式文档 (ADR / SOP / rules / platform) 引用
#                  且引用目标非 trash · 需人审: 删文档段落 or 补代码 or 修引用
#
# 路径前缀判定:
DRAFT_REFERRER_PREFIXES = (
    "docs/proposals/",
    "docs/adr_drafts/",
    "docs/platform/waves/",
    "docs/_drafts/",
    "docs/experimental/",
    "docs/retro/",
)

TRASH_PREFIXES = (
    "data/_trash/",
    "_trash/",
    "scripts/one_off/",
    "archive/",
    "tmp/",
    ".agent-inbox/archived/",
)

FORMAL_REFERRER_PREFIXES = (
    "docs/adr/",
    "docs/sop/",
    "docs/platform/",  # 含绝大多数正式平台文档 · waves 已被 DRAFT 前缀截走
    ".cursor/rules/",
    "AGENTS.md",
    "README.md",
)


def _classify_by_referrers(referenced_by: list[str]) -> str:
    """按 referenced_by 路径前缀判一条 drift 的档次"""
    if not referenced_by:
        return "L1_review"  # 异常情况 · 保守当 review

    norm = [r.replace("\\", "/") for r in referenced_by]

    # 全部在草稿区 → L2
    if all(any(r.startswith(p) for p in DRAFT_REFERRER_PREFIXES) for r in norm):
        return "L2_draft"

    # 全部在 trash / one_off → L0 autopurge (引用源已废弃)
    if all(any(r.startswith(p) for p in TRASH_PREFIXES) for r in norm):
        return "L0_autopurge"

    # 有任一正式文档引用 → L1 review (主力)
    if any(any(r.startswith(p) for p in FORMAL_REFERRER_PREFIXES) for r in norm):
        return "L1_review"

    # 兜底 · 未知引用源 → L1 (安全侧)
    return "L1_review"


def _classify_target_path(path: str) -> str:
    """判引用目标路径的大类 (用于 prefix 桶统计)"""
    n = path.replace("\\", "/")
    for bucket in (
        "tests/",
        "api/",
        "services/",
        "scripts/",
        "siqqis_core/",
        "auth/",
        "docs/",
        "config/",
        "data/",
        ".cursor/rules/",
    ):
        if n.startswith(bucket):
            return bucket.rstrip("/")
    return "other"


def _classify_endpoint(endpoint: str) -> str:
    """API endpoint 前缀桶"""
    n = endpoint.lower()
    for prefix in (
        "/api/admin/",
        "/api/system/",
        "/api/dispatch/",
        "/api/workflow/",
        "/api/siqqis/",
        "/api/siqqis_core/",
        "/api/governance/",
        "/api/auth/",
        "/api/user/",
        "/api/canvas/",
        "/api/review/",
        "/api/meiyu/",
        "/api/oauth/",
    ):
        if n.startswith(prefix):
            return prefix.rstrip("/")
    if n.startswith("/api/"):
        return "/api/other"
    return "other"


# ────────────────────────────────────────────────────────────────
# Ledger builder
# ────────────────────────────────────────────────────────────────
def _build_path_references_section(check: dict) -> dict:
    missing = check.get("missing", [])
    by_tier = Counter()
    by_prefix = Counter()
    referrer_counter = Counter()
    items = []

    for issue in missing:
        target = issue.get("path", "")
        refs = issue.get("referenced_by", []) or []
        tier = _classify_by_referrers(refs)
        prefix = _classify_target_path(target)
        by_tier[tier] += 1
        by_prefix[prefix] += 1
        for r in refs:
            referrer_counter[r.replace("\\", "/")] += 1
        items.append(
            {
                "path": target,
                "tier": tier,
                "target_bucket": prefix,
                "referenced_by": refs,
                "referrer_count": len(refs),
            }
        )

    return {
        "total": check.get("missing_count", len(missing)),
        "status": check.get("status"),
        "by_tier": {
            "L0_autopurge": by_tier.get("L0_autopurge", 0),
            "L1_review": by_tier.get("L1_review", 0),
            "L2_draft": by_tier.get("L2_draft", 0),
        },
        "by_target_prefix": dict(by_prefix.most_common()),
        "hot_referrer_docs_top10": referrer_counter.most_common(10),
        "items": items,
    }


def _build_api_references_section(check: dict) -> dict:
    unregistered = check.get("unregistered", [])
    by_tier = Counter()
    by_prefix = Counter()
    referrer_counter = Counter()
    items = []

    for issue in unregistered:
        endpoint = issue.get("endpoint", "")
        refs = issue.get("referenced_by", []) or []
        tier = _classify_by_referrers(refs)
        prefix = _classify_endpoint(endpoint)
        by_tier[tier] += 1
        by_prefix[prefix] += 1
        for r in refs:
            referrer_counter[r.replace("\\", "/")] += 1
        items.append(
            {
                "endpoint": endpoint,
                "tier": tier,
                "endpoint_bucket": prefix,
                "referenced_by": refs,
                "referrer_count": len(refs),
            }
        )

    return {
        "total": check.get("unregistered_count", len(unregistered)),
        "status": check.get("status"),
        "by_tier": {
            "L0_autopurge": by_tier.get("L0_autopurge", 0),
            "L1_review": by_tier.get("L1_review", 0),
            "L2_draft": by_tier.get("L2_draft", 0),
        },
        "by_endpoint_prefix": dict(by_prefix.most_common()),
        "hot_referrer_docs_top10": referrer_counter.most_common(10),
        "items": items,
    }


def build_ledger(use_report: bool = False) -> dict:
    """产出 drift 分档台账

    参数
    ----
    use_report : False(默认) 重新调用 cross_validator 底层函数拿**全量 missing/unregistered**
                 (绕过 cross_validation_report.json 的 [:50] 截断)
                 True 快路径: 读已有 report · 但受 [:50] 截断限制 · 统计偏低
    """
    if use_report:
        if not _REPORT_PATH.exists():
            raise FileNotFoundError(f"cross_validation_report.json 未产出: {_REPORT_PATH}")
        report = json.loads(_REPORT_PATH.read_text(encoding="utf-8"))
        checks = {c.get("check"): c for c in report.get("checks", [])}
        report_ts = report.get("ts")
        report_total = report.get("total_drift_issues", 0)
        data_source = "cross_validation_report.json (truncated [:50])"
    else:
        # 全量路径: 直接调用底层 · 返回里的 missing/unregistered 只截到 [:50]
        # 但 missing_count / unregistered_count 是真实总数 · 我们同时需要 items 全量
        # → 走 cross_validator 的内部再跑一遍 · 但不经 [:50]
        from scripts.governance import cross_validator as cv

        # 复用 cross_validator 的底层数据拉取 · 绕过截断
        doc_files = cv._collect_doc_files()
        refs = cv._extract_paths_from_docs(doc_files)
        path_missing_active: list[dict] = []
        for path, sources in refs.items():
            resolved_by = None
            try_paths = [path]
            aliased = cv._LEGACY_DOC_ALIASES.get(path)
            if aliased:
                try_paths.append(aliased)
            for try_path in try_paths:
                for src in sources:
                    for c in cv._resolve_ref_candidates(try_path, src):
                        try:
                            if c.exists():
                                resolved_by = src
                                break
                        except OSError:
                            continue
                    if resolved_by:
                        break
                if resolved_by:
                    break
            if resolved_by:
                continue
            if cv._is_template_path(path) or cv._is_runtime_artifact(path):
                continue
            active_sources = [s for s in sources if not cv._is_archive_doc(s)]
            if not active_sources:
                continue
            path_missing_active.append({"path": path, "referenced_by": active_sources})

        api_refs = cv._extract_api_paths_from_docs(doc_files)
        registered = cv._extract_registered_api_routes()

        def _normalize_api_path(path: str) -> str:
            return cv.re.sub(r"\{[^}]+\}", "{param}", path.rstrip("/"))

        registered_norm = {_normalize_api_path(r) for r in registered}
        api_unregistered_active: list[dict] = []
        for ep, sources in api_refs.items():
            norm = _normalize_api_path(ep)
            if norm in registered_norm:
                continue
            if any(norm.startswith(cr) or cr.startswith(norm) for cr in registered_norm):
                continue
            if ep.endswith(".py") or ep.endswith("/") or ep.endswith(".json"):
                continue
            active_sources = [s for s in sources if not cv._is_archive_doc(s)]
            if not active_sources:
                continue
            if all(cv._is_design_doc(s) for s in active_sources):
                continue
            api_unregistered_active.append({"endpoint": ep, "referenced_by": active_sources})

        checks = {
            "path_references": {
                "check": "path_references",
                "status": "pass" if not path_missing_active else ("warn" if len(path_missing_active) < 10 else "fail"),
                "missing_count": len(path_missing_active),
                "missing": path_missing_active,  # 全量
            },
            "api_references": {
                "check": "api_references",
                "status": (
                    "pass" if not api_unregistered_active else ("warn" if len(api_unregistered_active) < 5 else "fail")
                ),
                "unregistered_count": len(api_unregistered_active),
                "unregistered": api_unregistered_active,  # 全量
            },
        }
        report_ts = _now_iso()
        report_total = len(path_missing_active) + len(api_unregistered_active)
        data_source = "cross_validator live re-scan (full)"

    ledger: dict = {
        "generated_at": _now_iso(),
        "engine": "drift_issues_ledger v0.9.0",
        "data_source": data_source,
        "source_report_ts": report_ts,
        "total_drift_issues": report_total,
        "by_dimension": {},
    }

    if "path_references" in checks:
        ledger["by_dimension"]["path_references"] = _build_path_references_section(checks["path_references"])
    if "api_references" in checks:
        ledger["by_dimension"]["api_references"] = _build_api_references_section(checks["api_references"])

    # rule_cross_refs / knowledge_freshness 通常 pass · 只计数
    for name in ("rule_cross_refs", "knowledge_freshness"):
        if name in checks:
            c = checks[name]
            ledger["by_dimension"][name] = {
                "total": c.get("missing_count", 0) + c.get("broken_count", 0) + (1 if c.get("stale") else 0),
                "status": c.get("status"),
            }

    # 三档合计 (跨 dimension)
    total_by_tier = Counter()
    for dim in ("path_references", "api_references"):
        d = ledger["by_dimension"].get(dim, {})
        for tier, count in d.get("by_tier", {}).items():
            total_by_tier[tier] += count
    ledger["by_tier_aggregate"] = {
        "L0_autopurge": total_by_tier.get("L0_autopurge", 0),
        "L1_review": total_by_tier.get("L1_review", 0),
        "L2_draft": total_by_tier.get("L2_draft", 0),
    }

    return ledger


# NOTE(2026-09-07 复查·断链A): 原 _write_kg_drift_edges「KG 边文件生产者」已删。
# 全仓无任何消费者读 data/_governance/_kg_drift_edges_*.json——kg_topology._build_reward_edges
# 只 glob *_return_note.json；洋葱 KG 亦无此节点(kg_query --impact 返回 miss)。写了没人读=假闭环。
# drift→KG 的真实路径由 kg_topology._build_healing_edges 读 drift_issues_full_*.json 完成，与本死生产者无关。


def _default_out_path() -> Path:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return _OUT_DIR / f"drift_issues_{today}.json"


def _main() -> None:
    parser = argparse.ArgumentParser(description="Drift Issues Ledger · v0.9.0")
    parser.add_argument("--json", action="store_true", help="stdout JSON")
    parser.add_argument("--out", type=Path, help="落盘路径 (默认 data/_governance/drift_issues_<date>.json)")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument(
        "--use-report", action="store_true", help="用 cross_validation_report.json 快路径 · 受 [:50] 截断"
    )
    args = parser.parse_args()

    ledger = build_ledger(use_report=args.use_report)

    out = args.out or _default_out_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(ledger, ensure_ascii=False, indent=2))
        return

    if args.quiet:
        return

    print(f"[drift ledger] generated_at={ledger['generated_at']}")
    print(f"[drift ledger] source_report_ts={ledger['source_report_ts']}  total={ledger['total_drift_issues']}")
    print(
        f"[drift ledger] by_tier_aggregate: L0={ledger['by_tier_aggregate']['L0_autopurge']}  "
        f"L1={ledger['by_tier_aggregate']['L1_review']}  L2={ledger['by_tier_aggregate']['L2_draft']}"
    )
    for dim_name, dim in ledger["by_dimension"].items():
        if "by_tier" not in dim:
            continue
        print(f"  [{dim_name}] total={dim['total']} status={dim['status']}")
        print(
            f"    tier: L0={dim['by_tier']['L0_autopurge']}  L1={dim['by_tier']['L1_review']}  L2={dim['by_tier']['L2_draft']}"
        )
        if dim.get("hot_referrer_docs_top10"):
            top5 = dim["hot_referrer_docs_top10"][:5]
            print(f"    hot referrers:")
            for doc, count in top5:
                print(f"      {count:>4}  {doc}")
    print(f"[drift ledger] 落盘: {out}")


if __name__ == "__main__":
    _main()
