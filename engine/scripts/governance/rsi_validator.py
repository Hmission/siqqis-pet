"""ADR-0424 W4 续：RSI 独立验证闸（只读、独立于 triage/pilot 写手）。

职责：对 evolution_lineage 的 pending 候选做「结构 + 证据 + 自动应用资格」分层判定：
- source=spot_check_trace：仅 overall=pass / 无 needs_opus_review / results 无 fail / changed_files 为 list
  → tier=auto_apply, verdict=eligible；不合格者 reject 或 king_review（不写库，只出判定）；
- source=sharingan_weakness：永不自动应用 → tier=king_review；校验 pattern_id/topic/evidence_count>0，
  若给了 patterns 账本则校验 pattern 仍存在（缺=stale_pattern → needs_recheck）；
- 其他 source：tier=manual。

边界：本模块纯只读，不 accept/apply/reject；写手仍是 evolution_triage / system_auto_apply_pilot。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_REPORT = PROJECT_ROOT / "data" / "governance" / "rsi_validator_report.json"
DEFAULT_PATTERNS = PROJECT_ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
DEFAULT_EPOCH = PROJECT_ROOT / "config" / "rsi_evaluator_epoch.json"


def load_evaluator_epoch(path: Path | None = None) -> Dict[str, Any]:
    """读评估器 epoch 冻结配置；缺失/非法/未冻结都返回 usable=False（自动应用闸关闭）。"""
    p = path or DEFAULT_EPOCH
    if not p.exists():
        return {"ok": False, "usable": False, "error": f"epoch_config_missing:{p}"}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "usable": False, "error": f"epoch_config_invalid:{type(exc).__name__}"}
    if not isinstance(data, dict) or data.get("schema") != "siqqis.rsi_evaluator_epoch.v1":
        return {"ok": False, "usable": False, "error": "epoch_config_bad_schema"}
    frozen = bool(data.get("frozen"))
    epoch_id = str(data.get("epoch_id") or "")
    if not epoch_id:
        return {"ok": False, "usable": False, "error": "epoch_id_missing"}
    return {
        "ok": True,
        "usable": frozen,
        "epoch_id": epoch_id,
        "evaluator": str(data.get("evaluator") or ""),
        "frozen": frozen,
        "frozen_at": str(data.get("frozen_at") or ""),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def load_patterns_index(path: Path = DEFAULT_PATTERNS) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("pattern_id"):
            out[str(obj["pattern_id"])] = obj
    return out


def validate_spot_check(snap: Dict[str, Any], *, epoch: Dict[str, Any] | None = None) -> Dict[str, str]:
    if not isinstance(snap, dict) or not snap:
        return {"tier": "reject", "verdict": "invalid_empty_snapshot"}
    if snap.get("overall") != "pass":
        return {"tier": "reject", "verdict": "overall_not_pass"}
    if snap.get("needs_opus_review"):
        return {"tier": "king_review", "verdict": "needs_opus_review"}
    results = snap.get("results")
    if not isinstance(results, dict) or not results:
        return {"tier": "reject", "verdict": "results_missing"}
    for k, v in results.items():
        if str(v).lower() == "fail":
            return {"tier": "reject", "verdict": f"result_fail_{k}"}
    cf = snap.get("changed_files")
    if not isinstance(cf, list):
        return {"tier": "reject", "verdict": "changed_files_missing"}
    ep = epoch if isinstance(epoch, dict) else load_evaluator_epoch()
    if not ep.get("usable"):
        return {"tier": "king_review", "verdict": "evaluator_epoch_unfrozen"}
    return {"tier": "auto_apply", "verdict": "eligible"}


def validate_weakness(snap: Dict[str, Any], patterns: Dict[str, Dict[str, Any]] | None = None) -> Dict[str, str]:
    if not isinstance(snap, dict) or not snap:
        return {"tier": "reject", "verdict": "invalid_empty_snapshot"}
    pid = str(snap.get("pattern_id") or "").strip()
    topic = str(snap.get("topic") or "").strip()
    try:
        ev = int(snap.get("evidence_count") or 0)
    except (TypeError, ValueError):
        ev = 0
    if not pid or not topic or ev <= 0:
        return {"tier": "reject", "verdict": "weakness_fields_missing"}
    pred_fix = snap.get("predicted_fix_tasks")
    pred_reg = snap.get("predicted_regression_tasks")
    if not (isinstance(pred_fix, list) and pred_fix and isinstance(pred_reg, list) and pred_reg):
        return {"tier": "king_review", "verdict": "weakness_predictions_missing"}
    if patterns is not None:
        cur = patterns.get(pid)
        if not cur:
            return {"tier": "king_review", "verdict": "stale_pattern_missing"}
        try:
            cur_ev = int(cur.get("evidence_count") or 0)
        except (TypeError, ValueError):
            cur_ev = 0
        if cur_ev < ev:
            return {"tier": "king_review", "verdict": "pattern_evidence_shrank"}
    return {"tier": "king_review", "verdict": "valid_king_review"}


def validate_entry(entry: Dict[str, Any], patterns: Dict[str, Dict[str, Any]] | None = None) -> Dict[str, Any]:
    snap = entry.get("metrics_snapshot") if isinstance(entry.get("metrics_snapshot"), dict) else {}
    source = str(entry.get("source") or "")
    if source == "spot_check_trace":
        res = validate_spot_check(snap)
    elif source == "sharingan_weakness":
        res = validate_weakness(snap, patterns)
    else:
        res = {"tier": "manual", "verdict": "valid_manual" if entry.get("suggestion_id") else "invalid_no_id"}
    return {
        "suggestion_id": str(entry.get("suggestion_id") or ""),
        "source": source,
        "created_at": entry.get("created_at"),
        **res,
    }


def validate_entries(entries: List[Dict[str, Any]], patterns: Dict[str, Dict[str, Any]] | None = None) -> List[Dict[str, Any]]:
    return [validate_entry(e, patterns) for e in entries if isinstance(e, dict)]


def run(*, pending_only: bool = True, report_path: Path | None = DEFAULT_REPORT) -> Dict[str, Any]:
    from scripts.agent import evolution_lineage as el

    rows = el._read_all()
    targets = [r for r in rows if isinstance(r, dict) and (not pending_only or r.get("status") == "pending")]
    patterns = load_patterns_index()
    # verified_growth 指标候选（vg_*）由 rsi_weakness_to_proposals 动态生成，不在 patterns.jsonl 里，
    # 这里并入同一索引再校验，避免把合法指标候选误判成 stale_pattern_missing。
    try:
        from scripts.governance.rsi_weakness_to_proposals import load_verified_growth_patterns

        vg_pats, _vg_total = load_verified_growth_patterns()
        for p in vg_pats or []:
            pid = str(p.get("pattern_id") or "")
            if pid:
                patterns.setdefault(pid, p)
    except Exception:
        pass
    verdicts = validate_entries(targets, patterns)
    tiers: Dict[str, int] = {}
    for v in verdicts:
        tiers[v["tier"]] = tiers.get(v["tier"], 0) + 1
    epoch = load_evaluator_epoch()
    report = {
        "ok": True,
        "schema": "siqqis.rsi_validator.v1",
        "generated_at": _now_iso(),
        "pending_only": pending_only,
        "evaluator_epoch": epoch,
        "total": len(verdicts),
        "tiers": tiers,
        "verdicts": verdicts,
    }
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = report_path.with_suffix(report_path.suffix + ".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, report_path)
    return report


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RSI 独立只读验证闸（分层/证据校验，不写库）")
    ap.add_argument("--all", action="store_true", help="校验全部 lineage 条目（默认只看 pending）")
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    args = ap.parse_args(argv)
    rep = run(pending_only=not args.all, report_path=Path(args.report))
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
