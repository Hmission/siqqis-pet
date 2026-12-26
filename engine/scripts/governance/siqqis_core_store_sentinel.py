"""ADR-0424 W1 尾段：双写=0 哨兵（镜像期只读一致性哨兵）。

背景：当前 `data/siqqis_core.db` 是迁移镜像（PG 4 表 + Core 3 域表），现役读写仍走
PG/JSON，不应有任何进程再写这个 SQLite。若表行数与迁移报告记录不一致 → 说明有
旁路写/双写发生 → 报警（drift）。

只读：以 SQLite URI mode=ro 打开（绝不写库）。
不补绿：缺库/缺报告/未验证的迁移报告 → 明确 error/unknown，而非 clean。
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_DB = PROJECT_ROOT / "data" / "siqqis_core.db"
DEFAULT_PG_REPORT = PROJECT_ROOT / "data" / "governance" / "siqqis_sqlite_migration_report.json"
DEFAULT_DOMAIN_REPORT = PROJECT_ROOT / "data" / "governance" / "siqqis_domain_migration_report.json"
DEFAULT_OUT = PROJECT_ROOT / "data" / "governance" / "siqqis_core_store_sentinel.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _load_json(path: Path) -> Tuple[Dict[str, Any] | None, str]:
    if not path.exists():
        return None, f"missing:{path}"
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(obj, dict):
            return None, f"invalid_root:{path}"
        return obj, ""
    except (OSError, ValueError) as exc:
        return None, f"invalid_json:{path}:{type(exc).__name__}"


def expected_counts(pg_report: Dict[str, Any], domain_report: Dict[str, Any]) -> Tuple[Dict[str, int], List[str]]:
    """从两份迁移报告提取期望 SQLite 表行数；未 verified 的报告视为不可用。"""
    expected: Dict[str, int] = {}
    errors: List[str] = []
    if not pg_report.get("ok"):
        errors.append("pg_report_not_ok")
    for key, item in (pg_report.get("tables") or {}).items():
        if not isinstance(item, dict):
            continue
        if not item.get("verified"):
            errors.append(f"pg_unverified:{key}")
            continue
        t = str(item.get("sqlite_table") or "")
        if not t:
            errors.append(f"pg_missing_sqlite_table_name:{key}")
            continue
        expected[t] = int(item.get("sqlite_rows", item.get("pg_rows", 0)) or 0)
    if not domain_report.get("ok"):
        errors.append("domain_report_not_ok")
    for t, item in (domain_report.get("tables") or {}).items():
        if not isinstance(item, dict):
            continue
        if not item.get("verified"):
            errors.append(f"domain_unverified:{t}")
            continue
        expected[str(t)] = int(item.get("sqlite_rows", item.get("rows", 0)) or 0)
    return expected, errors


def actual_counts(db_path: Path, tables: List[str]) -> Tuple[Dict[str, Any], str]:
    if not db_path.exists():
        return {}, f"missing_db:{db_path}"
    try:
        uri = f"file:{db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    except Exception as exc:  # noqa: BLE001
        return {}, f"open_failed:{type(exc).__name__}"
    out: Dict[str, Any] = {}
    try:
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for t in tables:
            if t not in existing:
                out[t] = None
                continue
            out[t] = int(conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
    finally:
        conn.close()
    return out, ""


def evaluate(
    *,
    db_path: Path = DEFAULT_DB,
    pg_report_path: Path = DEFAULT_PG_REPORT,
    domain_report_path: Path = DEFAULT_DOMAIN_REPORT,
    now_iso: str | None = None,
    live_mode: bool = False,
) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "schema": "siqqis.core_store_sentinel.v1",
        "generated_at": now_iso or _now_iso(),
        "db": str(db_path),
        "mode": "live" if live_mode else "mirror",
        "status": "unknown",
        "clean": False,
        "errors": [],
        "expected": {},
        "actual": {},
        "drift": [],
    }
    pg, err_pg = _load_json(pg_report_path)
    dom, err_dom = _load_json(domain_report_path)
    if err_pg:
        report["errors"].append(err_pg)
    if err_dom:
        report["errors"].append(err_dom)
    if pg is None or dom is None:
        report["status"] = "unknown"
        return report
    expected, perrs = expected_counts(pg, dom)
    report["expected"] = expected
    report["errors"].extend(perrs)
    if perrs or not expected:
        report["status"] = "unknown"
        return report
    actual, aerr = actual_counts(db_path, sorted(expected.keys()))
    report["actual"] = actual
    if aerr:
        report["errors"].append(aerr)
        report["status"] = "unknown"
        return report
    drift = []
    growth = []
    for t, exp in expected.items():
        act = actual.get(t)
        if live_mode:
            # 切流后（live）：SQLite 是现役写库，行数只增不减；增长不算漂移，行数少于迁移基线=丢数才 drift
            if act is not None and act < exp:
                drift.append({"table": t, "expected": exp, "actual": act, "kind": "shortfall"})
            elif act is not None and act > exp:
                growth.append({"table": t, "expected": exp, "actual": act, "delta": act - exp})
        elif act != exp:
            drift.append({"table": t, "expected": exp, "actual": act})
    report["drift"] = drift
    if live_mode:
        report["growth"] = growth
    if drift:
        report["status"] = "drift"
        report["clean"] = False
    else:
        report["status"] = "clean" if not live_mode else "clean_live"
        report["clean"] = True
    return report


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="siqqis_core.db 双写=0 哨兵（只读一致性）")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--pg-report", default=str(DEFAULT_PG_REPORT))
    ap.add_argument("--domain-report", default=str(DEFAULT_DOMAIN_REPORT))
    ap.add_argument("--out", "--report", dest="out", default=str(DEFAULT_OUT))
    ap.add_argument("--live", action="store_true", help="切流后 live 模式：允许行数增长，shortfall 才报 drift")
    args = ap.parse_args(argv)
    rep = evaluate(
        db_path=Path(args.db),
        pg_report_path=Path(args.pg_report),
        domain_report_path=Path(args.domain_report),
        live_mode=bool(args.live),
    )
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".tmp")
        tmp.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, out)
    except OSError:
        pass
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep.get("clean") else 1


if __name__ == "__main__":
    raise SystemExit(main())
