"""ADR-0424 W4：应用后实测对照（只读、诚实归因，不补绿）。

输入（均只读）：
- evolution_lineage：`applied_at` / 观察期状态 / `metrics_after` / `evaluated_at` 条目
- system_auto_apply_observations.jsonl：72h 观察期记录（observing / observation_passed / rollback_needed）

输出（report）：
- 每条 applied 样本的 outcome：
    passed（观察期到期且治理分未退化）/ rolled_back（观察期判定需回滚）/ observing（仍在 72h 观察期）/
    no_observation（已应用但无观察记录）/ evaluated（历史已评估，带 metrics_after 证据）/ other(<status>)
- 只把「有治理分 delta 或 metrics_after/evaluated_at 证据」的记为已验证；pending 不冒充成功。
- warnings：孤儿观察记录（观察表有、谱系无 applied 条目）；overdue observing（到期仍处 observing，
  应由 EVO-VERIFY 评估——本工具只读提示，不写库）。

用法：python scripts/governance/rsi_outcome_review.py [--json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_REPORT = PROJECT_ROOT / "data" / "governance" / "rsi_outcome_review_report.json"
OBSERVATION_STATUSES = ("observing", "observation_passed", "rollback_needed")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _is_target(row: Dict[str, Any]) -> bool:
    if row.get("applied_at"):
        return True
    if str(row.get("status") or "") in ("applied", "observing", "observation_passed",
                                        "rollback_flagged", "rolled_back"):
        return True
    if row.get("evaluated_at") or row.get("metrics_after"):
        return True
    return False


def evaluate(
    lineage_rows: List[Dict[str, Any]],
    observation_rows: List[Dict[str, Any]],
    *,
    now: datetime | None = None,
) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    obs_by_sid: Dict[str, Dict[str, Any]] = {}
    for obs in observation_rows or []:
        if isinstance(obs, dict) and obs.get("suggestion_id"):
            obs_by_sid[str(obs["suggestion_id"])] = obs

    targets = [r for r in (lineage_rows or []) if isinstance(r, dict) and _is_target(r)]
    target_ids = {str(r.get("suggestion_id") or "") for r in targets}
    items: List[Dict[str, Any]] = []
    outcomes: Counter[str] = Counter()
    warnings: List[Dict[str, Any]] = []

    for row in targets:
        sid = str(row.get("suggestion_id") or "")
        obs = obs_by_sid.get(sid)
        status = str(row.get("status") or "")
        obs_status = str((obs or {}).get("status") or "")
        if status == "rollback_flagged" or obs_status == "rollback_needed":
            outcome = "rolled_back"
        elif obs_status == "observation_passed" or status == "observation_passed":
            outcome = "passed"
        elif obs_status == "observing" or status == "observing":
            outcome = "observing"
        elif status == "evaluated" or row.get("evaluated_at"):
            outcome = "evaluated"
        elif not obs:
            outcome = "no_observation"
        else:
            outcome = status or "unknown"
        outcomes[outcome] += 1

        delta = (obs or {}).get("delta")
        has_delta = isinstance(delta, (int, float))
        has_after = bool(row.get("metrics_after")) or bool(row.get("evaluated_at"))
        expires = _parse_ts((obs or {}).get("observation_expires"))
        overdue = bool(outcome == "observing" and expires is not None and now >= expires)
        if overdue:
            warnings.append({"kind": "overdue_observing", "suggestion_id": sid,
                             "observation_expires": (obs or {}).get("observation_expires")})
        items.append({
            "suggestion_id": sid,
            "source": str(row.get("source") or ""),
            "status": status,
            "applied_at": row.get("applied_at"),
            "outcome": outcome,
            "observation_status": obs_status or None,
            "observation_expires": (obs or {}).get("observation_expires"),
            "governance_delta": delta if has_delta else None,
            "metrics_after_present": bool(row.get("metrics_after")),
            "evaluated_at": row.get("evaluated_at"),
            "has_after_evidence": bool(has_delta or has_after),
            "overdue_observing": overdue,
        })

    orphan_obs = sorted(sid for sid in obs_by_sid if sid not in target_ids)
    for sid in orphan_obs:
        warnings.append({"kind": "orphan_observation", "suggestion_id": sid})

    total = len(items)
    passed = outcomes.get("passed", 0)
    rolled = outcomes.get("rolled_back", 0)
    evaluated = outcomes.get("evaluated", 0)
    observing = outcomes.get("observing", 0)
    no_obs = outcomes.get("no_observation", 0)
    observed = passed + rolled
    with_evidence = sum(1 for it in items if it["has_after_evidence"])
    return {
        "schema": "siqqis.rsi_outcome_review.v1",
        "generated_at": _now_iso(),
        "total_applied_samples": total,
        "outcomes": dict(outcomes),
        "counts": {
            "total": total,
            "passed": passed,
            "rolled_back": rolled,
            "evaluated": evaluated,
            "observing": observing,
            "no_observation": no_obs,
            "empirically_observed": observed,
            "with_after_evidence": with_evidence,
        },
        "rates": {
            "observed_rate": round(observed / total, 4) if total else None,
            "pending_rate": round(observing / total, 4) if total else None,
        },
        "honest_note": "只把观察期到期通过/回滚(治理分 delta)或 metrics_after/evaluated_at 证据记为已验证；observing/no_observation 如实标 pending，不冒充成功。",
        "warnings": warnings,
        "items": items,
    }


def build_report(*, now: datetime | None = None) -> Dict[str, Any]:
    from scripts.agent import evolution_lineage as el
    from scripts.governance import system_auto_apply_pilot as pilot

    rows = el._read_all()
    observations = pilot._read_observations()
    return evaluate(rows, observations, now=now)


def run(report_path: Path | None = DEFAULT_REPORT) -> Dict[str, Any]:
    report = build_report()
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = report_path.with_suffix(report_path.suffix + ".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, report_path)
    return report


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="W4 应用后实测对照（只读）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    args = ap.parse_args(argv)
    rep = run(report_path=Path(args.report))
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        c = rep["counts"]
        print(
            f"total={c['total']} passed={c['passed']} rolled_back={c['rolled_back']} "
            f"evaluated={c['evaluated']} observing={c['observing']} "
            f"no_observation={c['no_observation']} with_after_evidence={c['with_after_evidence']} "
            f"warnings={len(rep['warnings'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
