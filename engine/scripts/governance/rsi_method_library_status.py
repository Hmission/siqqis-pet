"""ADR-0424 W4：RSI 方法库节律状态（只读）。

读 `data/sharingan/external_refs/external_refs.jsonl` + `patterns/patterns.jsonl`：
- 最新外部范式年龄 / 到期提醒（默认期望每 7 天有新吸收，env/--interval-days 可调）；
- 每 ref 按 ttl_days 判过期计数；patterns 总数/成熟数/已 promoted；
- 状态：ok（未到期）/ due（到期该吸收新范式）/ unknown（无 refs）。
只读报告，不改台账；落 data/governance/rsi_method_library_cadence.json。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_REFS = PROJECT_ROOT / "data" / "sharingan" / "external_refs" / "external_refs.jsonl"
DEFAULT_PATTERNS = PROJECT_ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
DEFAULT_OUT = PROJECT_ROOT / "data" / "governance" / "rsi_method_library_cadence.json"
DEFAULT_INTERVAL_DAYS = 7.0
SCHEMA = "siqqis.rsi_method_library_cadence.v1"


def _now_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(ts: Any) -> datetime | None:
    raw = str(ts or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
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
        if isinstance(obj, dict):
            out.append(obj)
    return out


def evaluate_status(
    refs: List[Dict[str, Any]],
    patterns: List[Dict[str, Any]],
    *,
    now: datetime | None = None,
    interval_days: float = DEFAULT_INTERVAL_DAYS,
) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    valid_refs = [r for r in refs or [] if isinstance(r, dict)]
    latest_dt: datetime | None = None
    expired = 0
    for r in valid_refs:
        dt = _parse_iso(r.get("fetched_at"))
        if dt is None:
            continue
        if latest_dt is None or dt > latest_dt:
            latest_dt = dt
        try:
            ttl = float(r.get("ttl_days") or 180)
        except (TypeError, ValueError):
            ttl = 180.0
        if dt + timedelta(days=ttl) < now:
            expired += 1
    pats = [p for p in (patterns or []) if isinstance(p, dict)]
    mature = sum(1 for p in pats if int(p.get("evidence_count") or 0) >= 2)
    promoted = sum(1 for p in pats if p.get("promoted_to"))
    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": _now_iso(now),
        "interval_days": float(interval_days),
        "refs_total": len(valid_refs),
        "refs_expired": expired,
        "patterns_total": len(pats),
        "patterns_mature": mature,
        "patterns_promoted": promoted,
        "latest_ref_at": _now_iso(latest_dt) if latest_dt else None,
        "latest_ref_age_days": round((now - latest_dt).total_seconds() / 86400.0, 2) if latest_dt else None,
        "next_due_at": None,
        "overdue": None,
        "status": "unknown",
    }
    if not valid_refs or latest_dt is None:
        report["status"] = "unknown"
        return report
    due = latest_dt + timedelta(days=float(interval_days))
    report["next_due_at"] = _now_iso(due)
    report["overdue"] = bool(now > due)
    report["status"] = "due" if report["overdue"] else "ok"
    return report


DEDUP_KEY = "rsi_method_library_due"


def emit_cadence_alert(report: Dict[str, Any]) -> Dict[str, Any]:
    """节律提醒接线：due → 写收件箱（dedup_key 防重复）；ok → 恢复即消警；unknown → 不动。"""
    status = str((report or {}).get("status") or "")
    if status == "due":
        try:
            from scripts.agent.agent_inbox_utils import write_message

            body = (
                f"方法库节律到期：最新 ref 年龄 {report.get('latest_ref_age_days')} 天；"
                f"next_due={report.get('next_due_at')}；refs_total={report.get('refs_total')}。"
                "请做一轮外部范式扫描并用 sharingan_absorb add 入库。"
            )
            written = write_message(
                source="rsi_method_cadence",
                title="方法库到期：该吸收新外部范式了",
                body=body,
                priority="normal",
                action_required="absorb_new_paradigm",
                expires_hours=72,
                dedup_key=DEDUP_KEY,
            )
            return {"action": "alerted", "written": bool(written), "dedup_key": DEDUP_KEY}
        except Exception as exc:  # noqa: BLE001
            return {"action": "error", "error": f"{type(exc).__name__}: {exc}"}
    if status == "ok":
        try:
            from scripts.agent.agent_inbox_utils import resolve_by_dedup_key

            n = resolve_by_dedup_key(DEDUP_KEY)
            return {"action": "resolved", "resolved_count": int(n or 0), "dedup_key": DEDUP_KEY}
        except Exception as exc:  # noqa: BLE001
            return {"action": "resolved_error", "error": f"{type(exc).__name__}: {exc}"}
    return {"action": "none"}


def run(
    *,
    refs_path: Path = DEFAULT_REFS,
    patterns_path: Path = DEFAULT_PATTERNS,
    out_path: Path | None = DEFAULT_OUT,
    interval_days: float = DEFAULT_INTERVAL_DAYS,
) -> Dict[str, Any]:
    rep = evaluate_status(_load_jsonl(refs_path), _load_jsonl(patterns_path), interval_days=interval_days)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, out_path)
    return rep


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RSI 方法库节律状态（只读）")
    ap.add_argument("--refs", default=str(DEFAULT_REFS))
    ap.add_argument("--patterns", default=str(DEFAULT_PATTERNS))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--interval-days", type=float, default=DEFAULT_INTERVAL_DAYS)
    args = ap.parse_args(argv)
    rep = run(
        refs_path=Path(args.refs),
        patterns_path=Path(args.patterns),
        out_path=Path(args.out),
        interval_days=args.interval_days,
    )
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
