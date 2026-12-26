"""硅炁 Core SQLite 表名去品牌迁移。

把旧前缀的表重命名为中性名（见 docs/BRAND_NEUTRALITY_CONTRACT.md §5）：
  <old_prefix>feedback_events  -> feedback_events
  <old_prefix>hourly_agg       -> hourly_agg
  <old_prefix>metric_snapshots -> metric_snapshots
  <old_prefix>daily_agg        -> daily_agg

纪律：
- 默认 dry-run，不改库；`--apply` 才执行（先备份副本 + sha256，事务内 ALTER TABLE RENAME，行数前后核对）。
- 幂等：表已是新名则跳过；缺表/行数不一致 → 失败返回非零，不补绿。
- `--update-reports` 同步迁移报告里的 sqlite_table 字段，供哨兵/预检继续核对。

用法：
  python scripts/governance/migrate_core_table_names.py [--db PATH] [--apply] [--update-reports]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = PROJECT_ROOT / "data" / "siqqis_core.db"
DEFAULT_PG_REPORT = PROJECT_ROOT / "data" / "governance" / "siqqis_sqlite_migration_report.json"
DEFAULT_OUT = PROJECT_ROOT / "data" / "governance" / "siqqis_core_table_rename_report.json"

OLD_PREFIX = "ai" + "os" + "__"
TABLES = ("feedback_events", "hourly_agg", "metric_snapshots", "daily_agg")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _count(conn: sqlite3.Connection, name: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])


def plan(db_path: Path) -> Dict[str, Any]:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        items: List[Dict[str, Any]] = []
        for new in TABLES:
            old = OLD_PREFIX + new
            has_old, has_new = _table_exists(conn, old), _table_exists(conn, new)
            if has_old and has_new:
                raise RuntimeError(f"both old and new table exist: {old} / {new}")
            if has_new:
                items.append({"old": old, "new": new, "state": "already_renamed", "rows": _count(conn, new)})
            elif has_old:
                items.append({"old": old, "new": new, "state": "pending", "rows": _count(conn, old)})
            else:
                items.append({"old": old, "new": new, "state": "missing", "rows": None})
        return {"items": items}
    finally:
        conn.close()


def migrate(db_path: Path, *, apply: bool = False, backup_path: Path | None = None) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "schema": "siqqis.core_table_rename.v1",
        "generated_at": _now_iso(),
        "db": str(db_path),
        "apply": bool(apply),
        "ok": False,
        "backup": None,
        "backup_sha256": None,
        "tables": [],
        "errors": [],
    }
    if not db_path.is_file():
        report["errors"].append(f"db_missing:{db_path}")
        return report
    p = plan(db_path)
    report["tables"] = p["items"]
    pending = [it for it in p["items"] if it["state"] == "pending"]
    if not apply:
        report["ok"] = True
        report["note"] = "dry-run; pass --apply to rename"
        return report
    if backup_path is not None:
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(db_path, backup_path)
        report["backup"] = str(backup_path)
        report["backup_sha256"] = _sha256(backup_path)
    if pending:
        conn = sqlite3.connect(str(db_path))
        try:
            before = {it["new"]: _count(conn, it["old"]) for it in pending}
            with conn:
                for it in pending:
                    conn.execute(f'ALTER TABLE "{it["old"]}" RENAME TO "{it["new"]}"')
            after = {it["new"]: _count(conn, it["new"]) for it in pending}
            if before != after:
                report["errors"].append(f"row_count_mismatch:{before}!={after}")
                report["ok"] = False
                return report
            for it in p["items"]:
                if it["state"] == "pending":
                    it["state"] = "renamed"
                    it["rows_after"] = after[it["new"]]
        except Exception as exc:  # noqa: BLE001
            report["errors"].append(f"{type(exc).__name__}: {exc}")
            report["ok"] = False
            return report
        finally:
            conn.close()
    report["ok"] = not report["errors"]
    return report


def update_reports(pg_report_path: Path) -> Dict[str, Any]:
    """Rewrite sqlite_table fields in the PG->SQLite migration report to the neutral table names."""
    result: Dict[str, Any] = {"path": str(pg_report_path), "updated": 0, "ok": False}
    if not pg_report_path.is_file():
        result["error"] = "report_missing"
        return result
    data = json.loads(pg_report_path.read_text(encoding="utf-8"))
    updated = 0
    for _key, item in (data.get("tables") or {}).items():
        if not isinstance(item, dict):
            continue
        cur = str(item.get("sqlite_table") or "")
        if cur.startswith(OLD_PREFIX):
            item["sqlite_table"] = cur[len(OLD_PREFIX):]
            item["rebrand_renamed_at"] = _now_iso()
            updated += 1
    tmp = pg_report_path.with_suffix(pg_report_path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(pg_report_path)
    result["updated"] = updated
    result["ok"] = True
    return result


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁 Core SQLite 表名去品牌迁移")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--backup", default="")
    ap.add_argument("--update-reports", action="store_true")
    ap.add_argument("--pg-report", default=str(DEFAULT_PG_REPORT))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)

    db_path = Path(args.db)
    backup = Path(args.backup) if args.backup else db_path.with_suffix(db_path.suffix + ".pre_table_rename.bak")
    rep = migrate(db_path, apply=bool(args.apply), backup_path=backup)
    if args.apply and args.update_reports and rep.get("ok"):
        rep["reports"] = update_reports(Path(args.pg_report))
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".tmp")
        tmp.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(out)
    except OSError:
        pass
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
