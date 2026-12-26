"""
System Auto-Apply Pilot — 对 decision_level=system + priority=low 的演化建议自动试 apply。

流程：
1. 扫描 pending lineage entries → 筛出 decision_level=system 且 priority!=high
2. 对每条候选执行 spot_check（若有 changed_files）
3. spot_check 通过 → programmatic_accept + programmatic_apply
4. 写入 observation 记录（72h 观察期）
5. 另一个入口 `check_observations()` 在观察期到期后比较治理分，恶化则触发回滚

Usage:
    python scripts/governance/system_auto_apply_pilot.py run
    python scripts/governance/system_auto_apply_pilot.py check-observations
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

OBSERVATION_FILE = _ROOT / "data" / "governance" / "system_auto_apply_observations.jsonl"
OBSERVATION_HOURS = 72
ROLLBACK_SCORE_THRESHOLD = -3

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "system_auto_apply_pilot",
            "type": "script",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "scripts/governance/system_auto_apply_pilot.py"},
            "upstream": ["data/king_evolution/lineage.jsonl", "scripts/governance/spot_check_auto.py"],
            "downstream": ["data/governance/system_auto_apply_observations.jsonl"],
        }
    ],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_governance_score() -> int:
    lc = _ROOT / "data" / "governance" / "latest_check.json"
    if not lc.exists():
        return 0
    try:
        data = json.loads(lc.read_text(encoding="utf-8"))
        return int(data.get("governance_score", 0) or 0)
    except Exception:
        return 0


def _append_observation(entry: Dict[str, Any]) -> None:
    OBSERVATION_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(OBSERVATION_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def start_observation(
    suggestion_id: str,
    *,
    source: str = "",
    type_: str = "",
    governance_score_at_apply: Optional[int] = None,
    hours: Optional[int] = None,
) -> Dict[str, Any]:
    """写一条观察期记录（status=observing），供 check_observations 到期评估。

    单点供三个调用方复用（pilot 自动应用 / evolution_triage 自动应用 / 回填），
    同一 suggestion 若已有 observing 记录则不重复写（幂等）。
    """
    sid = str(suggestion_id or "").strip()
    if not sid:
        return {"ok": False, "error": "missing_suggestion_id"}
    for obs in _read_observations():
        if obs.get("suggestion_id") == sid and obs.get("status") == "observing":
            return {"ok": True, "duplicate": True, "suggestion_id": sid}
    score = _read_governance_score() if governance_score_at_apply is None else int(governance_score_at_apply)
    obs_hours = OBSERVATION_HOURS if hours is None else int(hours)
    entry = {
        "ts": _now_iso(),
        "suggestion_id": sid,
        "governance_score_at_apply": score,
        "observation_expires": (datetime.now(timezone.utc) + timedelta(hours=obs_hours))
        .isoformat()
        .replace("+00:00", "Z"),
        "status": "observing",
        "source": source or "",
        "type": type_ or "",
    }
    _append_observation(entry)
    return {"ok": True, "duplicate": False, "observation": entry}


def _read_observations() -> List[Dict[str, Any]]:
    if not OBSERVATION_FILE.exists():
        return []
    items: List[Dict[str, Any]] = []
    try:
        for line in OBSERVATION_FILE.read_text(encoding="utf-8").strip().splitlines():
            if line.strip():
                try:
                    items.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    except OSError:
        pass
    return items


def _rewrite_observations(items: List[Dict[str, Any]]) -> None:
    OBSERVATION_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(OBSERVATION_FILE, "w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")


def run_auto_apply_pilot(dry_run: bool = False) -> Dict[str, Any]:
    """Scan pending lineage, auto-apply eligible system-level suggestions."""
    from scripts.agent.evolution_lineage import (
        _read_all,
        _infer_decision_level,
        programmatic_accept,
        programmatic_apply,
    )

    entries = _read_all()
    pending = [e for e in entries if e.get("status") == "pending"]
    candidates = []

    for e in pending:
        dl = _infer_decision_level(e)
        if dl != "system":
            continue
        snap = e.get("metrics_snapshot") or {}
        pri = str(snap.get("priority", "medium")).lower()
        if pri == "high":
            continue
        candidates.append(e)

    applied: List[str] = []
    skipped: List[str] = []
    errors: List[str] = []

    for e in candidates:
        sid = e.get("suggestion_id", "")
        snap = e.get("metrics_snapshot") or {}

        spot_ok = True
        changed_files = snap.get("changed_files")
        if isinstance(changed_files, list) and changed_files:
            try:
                from scripts.governance.spot_check_auto import run_auto_checks

                result = run_auto_checks(changed_files=changed_files)
                if result.get("overall") == "fail":
                    spot_ok = False
            except Exception as exc:
                logger.warning("spot_check for %s failed: %s", sid[:8], exc)
                spot_ok = False

        if not spot_ok:
            skipped.append(sid)
            continue

        if dry_run:
            applied.append(sid)
            continue

        try:
            score_before = _read_governance_score()
            acc = programmatic_accept(sid, approved_by="system_auto_apply_pilot")
            if not acc.get("ok"):
                errors.append(f"{sid[:8]}: accept failed: {acc.get('error')}")
                continue
            app = programmatic_apply(sid, execution_note="system auto-apply pilot", channel="system_auto_apply")
            if not app.get("ok"):
                errors.append(f"{sid[:8]}: apply failed: {app.get('error')}")
                continue

            start_observation(
                sid,
                source=e.get("source", ""),
                type_=snap.get("type", ""),
                governance_score_at_apply=score_before,
            )
            applied.append(sid)

            try:
                from utils.reward_signal import record_reward_signal

                record_reward_signal(
                    governance_score=score_before,
                    source="system_auto_apply_pilot",
                    trigger="system_auto_apply",
                    extra={"suggestion_id": sid},
                )
            except Exception:
                pass
        except Exception as exc:
            errors.append(f"{sid[:8]}: {exc}")

    return {
        "candidates": len(candidates),
        "applied": applied,
        "skipped": skipped,
        "errors": errors,
        "dry_run": dry_run,
    }


def check_observations() -> Dict[str, Any]:
    """Check expired observations and trigger rollback if governance degraded."""
    observations = _read_observations()
    now = datetime.now(timezone.utc)
    current_score = _read_governance_score()

    expired: List[str] = []
    rollback_triggered: List[str] = []
    still_observing: List[Dict[str, Any]] = []

    for obs in observations:
        if obs.get("status") != "observing":
            still_observing.append(obs)
            continue

        expires_str = obs.get("observation_expires", "")
        try:
            expires = datetime.fromisoformat(expires_str.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            still_observing.append(obs)
            continue

        if now < expires:
            still_observing.append(obs)
            continue

        sid = obs.get("suggestion_id", "")
        score_at_apply = obs.get("governance_score_at_apply", 0)
        delta = current_score - score_at_apply

        if delta < ROLLBACK_SCORE_THRESHOLD:
            obs["status"] = "rollback_needed"
            obs["governance_score_at_check"] = current_score
            obs["delta"] = delta
            rollback_triggered.append(sid)
            logger.warning(
                "Observation %s: 治理分 %d→%d (delta=%d), 需要回滚",
                sid[:8],
                score_at_apply,
                current_score,
                delta,
            )

            try:
                from scripts.agent.evolution_lineage import _read_all, _find_by_id, _write_all

                entries = _read_all()
                idx, entry = _find_by_id(entries, sid)
                if entry:
                    entry["status"] = "rollback_flagged"
                    entry["rollback_reason"] = f"治理分降幅 {delta} 超阈值 {ROLLBACK_SCORE_THRESHOLD}"
                    entries[idx] = entry
                    _write_all(entries)
            except Exception as exc:
                logger.warning("回滚标记失败 %s: %s", sid[:8], exc)
        else:
            obs["status"] = "observation_passed"
            obs["governance_score_at_check"] = current_score
            obs["delta"] = delta
            expired.append(sid)

        still_observing.append(obs)

    _rewrite_observations(still_observing)

    return {
        "total_observations": len(observations),
        "still_observing": sum(1 for o in still_observing if o.get("status") == "observing"),
        "expired_passed": expired,
        "rollback_triggered": rollback_triggered,
        "current_governance_score": current_score,
    }


def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="System Auto-Apply Pilot")
    parser.add_argument("command", choices=["run", "check-observations"], help="Command to execute")
    parser.add_argument("--dry-run", action="store_true", help="Dry run (no writes)")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.command == "run":
        result = run_auto_apply_pilot(dry_run=args.dry_run)
    else:
        result = check_observations()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for k, v in result.items():
            print(f"  {k}: {v}")


if __name__ == "__main__":
    _main()
