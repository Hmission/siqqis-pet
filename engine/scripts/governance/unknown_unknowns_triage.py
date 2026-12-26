#!/usr/bin/env python3
"""Unknown-unknowns triage.

Turn drift/orphan/blind-spot probe output into a Pareto queue. The goal is not
to hide the debt behind a single total number, but to expose the next executable
bucket and its owner signal.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import dual_write_data_json, get_data_root

    DATA_ROOT = get_data_root()
except Exception:
    dual_write_data_json = None  # type: ignore[assignment]
    DATA_ROOT = ROOT / "data"

REPORT_REL = "governance/unknown_unknowns_triage.json"

ISSUE_COUNT_FIELDS = (
    "missing_count",
    "broken_count",
    "unregistered_count",
    "undeclared_count",
    "blind_spot_count",
    "gap_count",
    "missing_parent_count",
    "phantom_recent_count",
    "orphan_count",
    "deprecated_count",
    "stalled_count",
)

ITEM_FIELDS = (
    "missing",
    "broken",
    "unregistered",
    "undeclared",
    "blind_spots",
    "gaps",
    "orphans",
    "stalled",
)

BUCKET_ACTIONS = {
    "drift:path_references": "修正失效路径引用；历史/模板/样例引用应降级为 snapshot 规则。",
    "drift:api_references": "核对端点是否真实注册；设计态端点进入 snapshot allowlist，真实端点补注册/文档。",
    "drift:rule_cross_refs": "修 rule 引用语法与目标路径，新增规则必须同步测试锚点。",
    "blind:undeclared_capabilities": "按 source 文件分组补 capability manifest，或把内部/聚合路由降级为非能力 surface。",
    "blind:rule_version_entropy": "给无版本规则补 RULE_VERSION；废弃规则移出 alwaysApply。",
    "blind:kg_completeness": "将真实新文件纳入 KG；运行态 retro/snapshot 文件应加入探针豁免。",
    "blind:data_path_existence": "补缺失父目录或修硬编码 data path helper。",
    "orphan:code_orphans": "确认入口脚本是否被 CLI/文档调用；无人消费则归档或登记。",
    "orphan:doc_orphans": "给有效文档补索引入口；运行态自动报告加入 orphan 豁免。",
    "orphan:lineage_stalls": "accepted lineage 必须 applied/closed/deferred 三态收口。",
}


def _issue_count(check: dict[str, Any]) -> int:
    if check.get("status") == "pass":
        return 0
    total = 0
    for field in ISSUE_COUNT_FIELDS:
        value = check.get(field)
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            total += value
    if check.get("degenerated"):
        total += 1
    return total


def _path_bucket(path: str) -> str:
    norm = path.replace("\\", "/").lstrip("./")
    parts = [p for p in norm.split("/") if p]
    if not parts:
        return "(unknown)"
    if parts[0] in {"docs", "scripts", "api", "services", "tests", "data", ".cursor"} and len(parts) >= 2:
        return "/".join(parts[:2])
    return parts[0]


def _iter_items(check: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for field in ITEM_FIELDS:
        value = check.get(field)
        if not isinstance(value, list):
            continue
        for item in value:
            if isinstance(item, dict):
                items.append(item)
            else:
                items.append({"path": str(item)})
    return items


def _item_owner(item: dict[str, Any]) -> str:
    source = item.get("source")
    if isinstance(source, str) and source:
        return _path_bucket(source)
    path = item.get("path") or item.get("ref") or item.get("endpoint") or item.get("route")
    if isinstance(path, str) and path:
        return _path_bucket(path)
    refs = item.get("referenced_by")
    if isinstance(refs, list) and refs:
        return _path_bucket(str(refs[0]))
    return "(unknown)"


def _summarize_engine(engine_name: str, report: dict[str, Any]) -> tuple[list[dict[str, Any]], Counter[str]]:
    buckets: list[dict[str, Any]] = []
    owners: Counter[str] = Counter()
    prefix = {
        "cross_validator": "drift",
        "orphan_detector": "orphan",
        "blind_spot_probe": "blind",
    }.get(engine_name, engine_name)

    for check in report.get("checks") or []:
        if not isinstance(check, dict):
            continue
        check_name = str(check.get("check") or "unknown")
        count = _issue_count(check)
        items = _iter_items(check)
        item_owners = Counter(_item_owner(item) for item in items)
        owners.update(item_owners)
        key = f"{prefix}:{check_name}"
        buckets.append(
            {
                "bucket": key,
                "engine": engine_name,
                "check": check_name,
                "status": check.get("status", "unknown"),
                "issues": count,
                "sample_count": len(items),
                "top_owners": [{"owner": owner, "count": n} for owner, n in item_owners.most_common(8)],
                "next_action": BUCKET_ACTIONS.get(key, "按样本来源分组，先修最大 owner 桶。"),
            }
        )
    return buckets, owners


def summarize_reports(
    cross_validation: dict[str, Any],
    orphan_detection: dict[str, Any],
    blind_spot_probe: dict[str, Any],
) -> dict[str, Any]:
    all_buckets: list[dict[str, Any]] = []
    all_owners: Counter[str] = Counter()
    for name, report in (
        ("cross_validator", cross_validation),
        ("orphan_detector", orphan_detection),
        ("blind_spot_probe", blind_spot_probe),
    ):
        buckets, owners = _summarize_engine(name, report)
        all_buckets.extend(buckets)
        all_owners.update(owners)

    all_buckets.sort(key=lambda row: int(row.get("issues") or 0), reverse=True)
    total = sum(int(row.get("issues") or 0) for row in all_buckets)
    return {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "engine": "unknown_unknowns_triage",
        "total_issues": total,
        "top_buckets": all_buckets[:12],
        "top_owners": [{"owner": owner, "count": n} for owner, n in all_owners.most_common(12)],
        "recommended_next_bucket": all_buckets[0] if all_buckets else None,
    }


def run_triage() -> dict[str, Any]:
    from scripts.governance.cross_validator import run_cross_validation
    from scripts.governance.orphan_detector import run_orphan_detection
    from scripts.governance.blind_spot_probe import run_blind_spot_probe

    report = summarize_reports(
        run_cross_validation(),
        run_orphan_detection(),
        run_blind_spot_probe(),
    )
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if dual_write_data_json:
        dual_write_data_json(REPORT_REL, payload)
    else:
        path = DATA_ROOT / REPORT_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload, encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Unknown-unknowns triage Pareto queue")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    report = run_triage()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        top = report.get("recommended_next_bucket") or {}
        print(
            f"Unknown unknowns triage: total={report['total_issues']} "
            f"next={top.get('bucket', '(none)')} issues={top.get('issues', 0)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
