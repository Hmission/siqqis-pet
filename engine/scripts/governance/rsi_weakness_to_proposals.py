"""ADR-0424 W4 续：写轮眼成熟弱点 → evolution_lineage 待审候选（不自动 accept/apply）。

输入：data/sharingan/patterns/patterns.jsonl（sharingan_learn 产出，含 deviation 弱点源）
输出：evolution_lineage 记录（source=sharingan_weakness, status=pending）——只进待审队列，
      不自动接受/应用；daemon triage 对非 spot_check_trace 仍 skip（保留人工/后续决策）。

纪律：
- 默认 dry-run；仅 `--apply` 写入；幂等（同 pattern_id 已有候选就不重复写）；
- 阈值 `--min-evidence`（默认 10）+ `--limit`（默认 5）防止刷屏；
- 报告落 data/governance/rsi_weakness_proposals_report.json。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_PATTERNS = PROJECT_ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
DEFAULT_REPORT = PROJECT_ROOT / "data" / "governance" / "rsi_weakness_proposals_report.json"
SOURCE = "sharingan_weakness"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def load_patterns(path: Path = DEFAULT_PATTERNS) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("pattern_id"):
            out.append(obj)
    return out


def _verified_growth_metric_patterns(
    rows: List[Dict[str, Any]], *, min_events: int = 50, reuse_share_threshold: float = 0.10
) -> List[Dict[str, Any]]:
    """把 verified_growth 账本压成一个指标弱点候选：reuse 占比过低。纯函数便于测。"""
    events = [r for r in (rows or []) if isinstance(r, dict)]
    total = len(events)
    if total < int(min_events):
        return []
    reuse = 0
    last_seen = ""
    for r in events:
        cats = r.get("categories") or []
        if isinstance(cats, list) and "reuse" in cats:
            reuse += 1
        ts = str(r.get("ts") or "")
        if ts > last_seen:
            last_seen = ts
    share = reuse / total if total else 0.0
    if share >= float(reuse_share_threshold):
        return []
    return [
        {
            "pattern_id": "vg_reuse_share",
            "topic": f"经验复用率偏低：reuse {reuse}/{total} ({share:.1%})，需把经验沉淀为可复用 pattern",
            "evidence_count": total,
            "last_seen": last_seen,
            "evidence_refs": [f"verified_growth_events total={total} reuse={reuse}"],
        }
    ]


def load_verified_growth_patterns(path: Path | None = None) -> tuple[List[Dict[str, Any]], int]:
    """读取 verified_growth_events.jsonl → 指标弱点 pattern（缺失源则返回空，不编数）。"""
    if path is None:
        try:
            from scripts.agent.verified_growth import default_verified_growth_path

            path = default_verified_growth_path()
        except Exception:
            return [], 0
    if not path.exists():
        return [], 0
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return _verified_growth_metric_patterns(rows), len(rows)


def predict_tasks(topic: str, pattern_id: str = "") -> tuple[List[str], List[str]]:
    """按弱点主题给出可行的预测修复任务与预测回归任务（受控启发式，可审可改）。"""
    t = str(topic or "")
    low = t.lower()
    if str(pattern_id) == "vg_reuse_share":
        return (
            ["复盘 verified_growth reuse 低占比原因，并补一条可复用沉淀路径"],
            ["python scripts/governance/rsi_method_library_status.py", "python scripts/governance/rsi_validator.py"],
        )
    fixes: List[str] = []
    if "无验证数据" in t or "validation" in low:
        fixes.append("补齐 return 校验证据链，使 thinking_chain_audit D3 可测")
    if "governance_hints" in t:
        fixes.append("return trace 携带 governance_hints 消解记录")
    if any(k in t for k in ("findings", "声明", "phase")):
        fixes.append("return trace 补齐结构化字段(phase/findings/摘要声明)")
    if any(k in t for k in ("pitfall_search", "cognitive_map")):
        fixes.append("route 后执行 cognitive_map/pitfall_search 并落面包屑")
    if not fixes:
        fixes.append(f"针对弱点做根因修复：{t[:80]}")
    regression = [
        "pytest tests/governance/test_rsi_validator.py -q",
        "python scripts/governance/governance_health_check.py --quick --json",
    ]
    return fixes, regression


def backfill_predictions(*, apply: bool = False) -> Dict[str, Any]:
    """给存量 sharingan_weakness 条目补齐 predicted_fix/regression_tasks（幂等）。"""
    from scripts.agent import evolution_lineage as el

    rows = el._read_all()
    changed = 0
    for row in rows:
        if not isinstance(row, dict) or str(row.get("source") or "") != SOURCE:
            continue
        snap = row.get("metrics_snapshot")
        if not isinstance(snap, dict):
            continue
        fix = snap.get("predicted_fix_tasks")
        reg = snap.get("predicted_regression_tasks")
        if isinstance(fix, list) and fix and isinstance(reg, list) and reg:
            continue
        f, r = predict_tasks(str(snap.get("topic") or ""), str(snap.get("pattern_id") or ""))
        snap["predicted_fix_tasks"] = f
        snap["predicted_regression_tasks"] = r
        changed += 1
    if apply and changed:
        el._write_all(rows)
    return {"ok": True, "mode": "apply" if apply else "dry_run", "scanned": len(rows), "changed": changed}


def existing_weakness_pattern_ids(lineage_rows: List[Dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for row in lineage_rows or []:
        if not isinstance(row, dict) or str(row.get("source") or "") != SOURCE:
            continue
        snap = row.get("metrics_snapshot") if isinstance(row.get("metrics_snapshot"), dict) else {}
        pid = str(snap.get("pattern_id") or "").strip()
        if pid:
            out.add(pid)
    return out


def build_proposals(
    patterns: List[Dict[str, Any]],
    lineage_rows: List[Dict[str, Any]],
    *,
    min_evidence: int = 10,
    limit: int = 5,
    now_iso: str | None = None,
) -> List[Dict[str, Any]]:
    now = now_iso or _now_iso()
    seen = existing_weakness_pattern_ids(lineage_rows)
    cands = []
    for p in patterns or []:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("pattern_id") or "").strip()
        if not pid or pid in seen:
            continue
        try:
            ev = int(p.get("evidence_count") or 0)
        except (TypeError, ValueError):
            ev = 0
        if ev < int(min_evidence):
            continue
        cands.append((ev, p))
    cands.sort(key=lambda pair: (-pair[0], str(pair[1].get("last_seen") or "")))
    out: List[Dict[str, Any]] = []
    for ev, p in cands[: max(1, int(limit))]:
        topic = str(p.get("topic") or "").strip()[:120]
        refs = p.get("evidence_refs") if isinstance(p.get("evidence_refs"), list) else []
        priority = "high" if ev >= 50 else ("medium" if ev >= 20 else "low")
        pred_fix, pred_reg = predict_tasks(topic, str(p.get("pattern_id") or ""))
        out.append(
            {
                "suggestion_id": str(uuid.uuid4()),
                "parent_id": None,
                "created_at": now,
                "source": SOURCE,
                "metrics_snapshot": {
                    "type": "weakness",
                    "pattern_id": str(p.get("pattern_id") or ""),
                    "topic": topic,
                    "evidence_count": ev,
                    "last_seen": str(p.get("last_seen") or ""),
                    "evidence_refs_sample": refs[:5],
                    "priority": priority,
                    "recommendation": f"排查并消除高频弱点：{topic}",
                    "predicted_fix_tasks": pred_fix,
                    "predicted_regression_tasks": pred_reg,
                },
                "accepted": None,
                "accepted_at": None,
                "rejected_at": None,
                "applied_at": None,
                "metrics_after": None,
                "evaluated_at": None,
                "status": "pending",
            }
        )
    return out


def apply_proposals(proposals: List[Dict[str, Any]], append_fn: Callable[[Dict[str, Any]], None] | None = None) -> int:
    if append_fn is None:
        from scripts.agent.evolution_lineage import _append as append_fn  # type: ignore[no-redef]
    n = 0
    for p in proposals:
        append_fn(p)
        n += 1
    return n


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="写轮眼成熟弱点 → lineage 待审候选（默认 dry-run）")
    ap.add_argument("--apply", action="store_true", help="真正写入 evolution_lineage（默认只 dry-run）")
    ap.add_argument("--min-evidence", type=int, default=10)
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--patterns", default=str(DEFAULT_PATTERNS))
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    ap.add_argument("--no-verified-growth", action="store_true", help="不读 verified_growth 指标源")
    ap.add_argument("--only-verified-growth", action="store_true", help="只处理 verified_growth 指标源")
    ap.add_argument("--backfill-predictions", action="store_true", help="只回填存量 weakness 的 predicted_fix/regression_tasks")
    args = ap.parse_args(argv)

    if args.backfill_predictions:
        res = backfill_predictions(apply=args.apply)
        rep = {"schema": "siqqis.rsi_backfill_predictions.v1", "generated_at": _now_iso(), **res}
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        tmp = rp.with_suffix(rp.suffix + ".tmp")
        tmp.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, rp)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0

    started = time.time()
    patterns = [] if args.only_verified_growth else load_patterns(Path(args.patterns))
    vg_patterns: List[Dict[str, Any]] = []
    vg_total = 0
    if not args.no_verified_growth:
        vg_patterns, vg_total = load_verified_growth_patterns()
        patterns = patterns + vg_patterns
    from scripts.agent import evolution_lineage as el

    rows = el._read_all()
    proposals = build_proposals(patterns, rows, min_evidence=args.min_evidence, limit=args.limit)
    report: Dict[str, Any] = {
        "ok": True,
        "schema": "siqqis.rsi_weakness_proposals.v1",
        "generated_at": _now_iso(),
        "mode": "apply" if args.apply else "dry_run",
        "patterns_total": len(patterns),
        "verified_growth_events": vg_total,
        "verified_growth_candidates": len(vg_patterns),
        "min_evidence": args.min_evidence,
        "limit": args.limit,
        "candidates": len(proposals),
        "applied": 0,
        "proposals": [
            {
                "pattern_id": p["metrics_snapshot"]["pattern_id"],
                "topic": p["metrics_snapshot"]["topic"],
                "evidence_count": p["metrics_snapshot"]["evidence_count"],
                "priority": p["metrics_snapshot"]["priority"],
                "suggestion_id": p["suggestion_id"],
            }
            for p in proposals
        ],
    }
    if args.apply:
        try:
            report["applied"] = apply_proposals(proposals)
        except Exception as exc:  # noqa: BLE001
            report["ok"] = False
            report["error"] = f"{type(exc).__name__}: {exc}"
    report["duration_s"] = round(time.time() - started, 3)

    rp = Path(args.report)
    rp.parent.mkdir(parents=True, exist_ok=True)
    tmp = rp.with_suffix(rp.suffix + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, rp)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
