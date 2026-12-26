"""ADR-0424 W4 续：RSI 沙箱 tests/probes 执行器原型（独立只读，不写库/不应用）。

两种入口：
- --changed-files a.py,b.py：对指定变更文件跑 spot_check_auto.run_auto_checks（T1/T3/T4/静态同步等，只读）；
- --suggestion-id <sid>：从 evolution_lineage 读该建议的 metrics_snapshot.changed_files 再跑；
  无 changed_files → not_applicable（诚实）；文件缺失 → invalid（不编）。

目的：给 W4 自动应用闸门提供「写手之外的独立探针执行」；本器只出执行报告，不 accept/apply。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_OUT = PROJECT_ROOT / "data" / "governance" / "rsi_sandbox_probe_report.json"
SCHEMA = "siqqis.rsi_sandbox_probe.v1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_changed_files(raw: str) -> List[str]:
    out: List[str] = []
    for part in str(raw or "").replace("\n", ",").split(","):
        p = part.strip()
        if p and p not in out:
            out.append(p)
    return out


def resolve_suggestion_changed_files(suggestion_id: str) -> Tuple[List[str], str]:
    try:
        from scripts.agent import evolution_lineage as el

        rows = el._read_all()
    except Exception as exc:  # noqa: BLE001
        return [], f"lineage_unavailable:{type(exc).__name__}"
    for row in rows:
        if isinstance(row, dict) and str(row.get("suggestion_id") or "") == suggestion_id:
            snap = row.get("metrics_snapshot") if isinstance(row.get("metrics_snapshot"), dict) else {}
            files = snap.get("changed_files") if isinstance(snap.get("changed_files"), list) else []
            return [str(x) for x in files if str(x).strip()], ""
    return [], "suggestion_not_found"


def _path_exists(f: str) -> bool:
    p = Path(f)
    if p.is_absolute():
        return p.exists()
    return (PROJECT_ROOT / p).exists()


def run_probe(
    *,
    changed_files: List[str] | None = None,
    suggestion_id: str = "",
    mode: str = "lite",
) -> Dict[str, Any]:
    started = time.time()
    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": _now_iso(),
        "ok": False,
        "status": "unknown",
        "mode": mode,
        "source": "changed_files" if changed_files else ("suggestion_id" if suggestion_id else "none"),
        "suggestion_id": suggestion_id or None,
        "changed_files": [],
    }
    files = list(changed_files or [])
    if suggestion_id and not files:
        files, err = resolve_suggestion_changed_files(suggestion_id)
        if err:
            report["status"] = "invalid"
            report["error"] = err
            report["duration_s"] = round(time.time() - started, 3)
            return report
    report["changed_files"] = files
    if not files:
        report["ok"] = True
        report["status"] = "not_applicable"
        report["reason"] = "no_changed_files"
        report["duration_s"] = round(time.time() - started, 3)
        return report
    missing = [f for f in files if not _path_exists(f)]
    if missing:
        report["status"] = "invalid"
        report["error"] = "changed_files_missing"
        report["missing_files"] = missing[:10]
        report["duration_s"] = round(time.time() - started, 3)
        return report
    try:
        from scripts.governance import spot_check_auto as sc

        result = sc.run_auto_checks(changed_files=files, mode=mode)
        overall = str(result.get("overall") or "unknown")
        report["status"] = overall
        report["ok"] = overall != "fail"
        report["probe_result"] = result
    except Exception as exc:  # noqa: BLE001
        report["status"] = "error"
        report["error"] = f"{type(exc).__name__}: {exc}"
    report["duration_s"] = round(time.time() - started, 3)
    return report


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RSI 沙箱 tests/probes 执行器（只读）")
    ap.add_argument("--changed-files", default="", help="逗号分隔相对仓根路径")
    ap.add_argument("--suggestion-id", default="")
    ap.add_argument("--mode", choices=["lite", "full"], default="lite")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)
    rep = run_probe(
        changed_files=parse_changed_files(args.changed_files),
        suggestion_id=args.suggestion_id,
        mode=args.mode,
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
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
