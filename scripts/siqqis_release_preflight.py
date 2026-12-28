"""硅炁产品发行前预检（产品侧 · 7 项只读聚合，不补绿）。

聚合 7 项只读检查（对应上游收拢方案的 7 项预检，在产品仓内自包含实现）：
  1. health            ← GET /healthz（期望 200, profile=siqqis-core）
  2. route_surface     ← core 剖面路由集合 == 契约 47 条（44 数据路由 + /healthz + 2 条 core LLM）
  3. store_sentinel    ← SQLite 单库哨兵 live 模式 clean（8 表）
  4. scheduler_freshness ← core 调度 state：cycles≥1 / 最近 24h / RSI 五相位 rc=0
  5. single_instance   ← supervisor 单实例锁存在且 owner pid 存活
  6. resource_budget   ← 资源预算只读探针 status=pass
  7. backup_restore    ← DB 副本可读 + 哨兵在副本上 clean（备份还原演练）

单检查异常 → 该项 ok=False/status=error，不拖垮整份报告（不补绿）。
用法：python scripts/siqqis_release_preflight.py [--json] [--strict]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

CORE_PORT = int(os.environ.get("SIQQIS_CORE_PORT") or 8899)
CORE_URL = os.environ.get("SIQQIS_CORE_URL") or f"http://127.0.0.1:{CORE_PORT}"
DATA_DIR = ENGINE / "data"
GOV_DIR = DATA_DIR / "governance"
RUNTIME_DIR = DATA_DIR / "runtime"
DB_PATH = DATA_DIR / "siqqis_core.db"
STATE_PATH = RUNTIME_DIR / "siqqis_core_scheduler_state.json"
LOCK_PATH = RUNTIME_DIR / "siqqis_core_supervisor.lock"
DEFAULT_REPORT = GOV_DIR / "siqqis_release_preflight_report.json"

EXPECTED_CORE_ROUTES = frozenset({
    "/healthz",
    "/api/siqqis/observation",
    "/api/siqqis/skyeye",
    "/api/siqqis/vitals",
    "/api/siqqis/firewall/situation",
    "/api/siqqis/evolution/pending",
    "/api/siqqis/evolution/accept/{suggestion_id}",
    "/api/siqqis/evolution/reject/{suggestion_id}",
    "/api/siqqis/chat/stream",
    "/api/siqqis/chat/history",
    "/api/siqqis/chat/sessions",
    "/api/siqqis/chat/sessions/{session_id}",
    "/api/siqqis/chat/sessions/{session_id}/messages",
    "/api/siqqis/chat/sessions/{session_id}/runs",
    "/api/siqqis/chat/sessions/{session_id}/todos",
    "/api/siqqis/chat/sessions/{session_id}/compact",
    "/api/siqqis/chat/sessions/{session_id}/close",
    "/api/siqqis/chat/sessions/{session_id}/stop",
    "/api/siqqis/chat/approvals/{approval_id}/decide",
    "/api/siqqis/outbox",
    "/api/siqqis/outbox/{item_id}/ack",
    "/api/siqqis/outbox/ack-all",
    "/api/siqqis/outbox/ack-batch",
    "/api/siqqis/outbox/restore-batch",
    "/api/siqqis/outbox/stream",
    "/api/siqqis/subrepos",
    "/api/siqqis/subrepos/pulse",
    "/api/siqqis/memory",
    "/api/siqqis/memory/add",
    "/api/siqqis/memory/ingest",
    "/api/siqqis/kg/summary",
    "/api/siqqis/kg/search",
    "/api/siqqis/kg/node",
    "/api/siqqis/kg/rebuild",
    "/api/siqqis/firewall/control/status",
    "/api/siqqis/firewall/control/confirm",
    "/api/siqqis/firewall/control/apply",
    "/api/siqqis/subrepos/register",
    "/api/siqqis/subrepos/remove",
    "/api/siqqis/memory/update",
    "/api/siqqis/memory/delete",
    "/api/honey/free-login",
    "/api/honey/admin/probe",
    "/api/honey/bait",
    "/api/siqqis/knowledge/overview",
    "/api/llm/ask",
    "/api/llm/think-stream",
})
EXPECTED_TABLES = frozenset({
    "feedback_events", "hourly_agg", "metric_snapshots", "daily_agg",
    "core_outbox_items", "core_evolution_suggestions", "core_evolution_triage_events",
    "core_mind_health_scores",
})
RSI_KEYS = ("evo_step_rc", "triage_rc", "verify_rc", "method_cadence_rc", "intent_rc")
CHECK_IDS = (
    "health",
    "route_surface",
    "store_sentinel",
    "scheduler_freshness",
    "single_instance",
    "resource_budget",
    "backup_restore",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _load_engine_module(rel: str, name: str):
    path = ENGINE / rel
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get_health(port: int | None = None, timeout: float = 2.0) -> Dict[str, Any]:
    p = CORE_PORT if port is None else int(port)
    try:
        with _opener().open(f"http://127.0.0.1:{p}/healthz", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
            return {"status_code": r.status, "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"status_code": None, "error": f"{type(exc).__name__}: {str(exc)[:80]}"}


def core_routes() -> List[str]:
    from siqqis_core.api.serve import create_standalone_app

    app = create_standalone_app(profile="siqqis-core")
    return sorted({str(getattr(rt, "path", "")) for rt in app.routes})


def _check_health() -> Dict[str, Any]:
    h = get_health()
    ok = h.get("status_code") == 200 and (h.get("data") or {}).get("profile") == "siqqis-core"
    return {
        "id": "health",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "detail": f"port={CORE_PORT} {h}",
    }


def _check_route_surface() -> Dict[str, Any]:
    paths = core_routes()
    got = frozenset(paths)
    missing = sorted(EXPECTED_CORE_ROUTES - got)
    extra = sorted(got - EXPECTED_CORE_ROUTES)
    ok = not missing and not extra and len(paths) == len(EXPECTED_CORE_ROUTES)
    return {
        "id": "route_surface",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "detail": f"routes={len(paths)} expected={len(EXPECTED_CORE_ROUTES)} missing={missing} extra={extra}",
    }


def sentinel_evaluate(db_path: Path | None = None, live_mode: bool = True) -> Dict[str, Any]:
    mod = _load_engine_module("scripts/governance/siqqis_core_store_sentinel.py", "pf_store_sentinel")
    return mod.evaluate(db_path=db_path or DB_PATH, live_mode=live_mode)


def _check_store_sentinel() -> Dict[str, Any]:
    rep = sentinel_evaluate(live_mode=True)
    ok = bool(rep.get("clean"))
    return {
        "id": "store_sentinel",
        "ok": ok,
        "status": str(rep.get("status") or "unknown"),
        "detail": f"status={rep.get('status')} tables={len(rep.get('expected') or {})} "
                  f"drift={len(rep.get('drift') or [])} errors={len(rep.get('errors') or [])}",
    }


def scheduler_state() -> Dict[str, Any]:
    if not STATE_PATH.is_file():
        return {"error": "state_missing"}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"error": f"state_invalid:{type(exc).__name__}"}


def _check_scheduler() -> Dict[str, Any]:
    st = scheduler_state()
    if st.get("error"):
        return {"id": "scheduler_freshness", "ok": False, "status": "unknown", "detail": st["error"]}
    last = st.get("last_run") or {}
    rsi = last.get("rsi") or {}
    rsi_ok = all(rsi.get(k) == 0 for k in RSI_KEYS)
    age_h = None
    ts = st.get("updated_at")
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_h = round(max(0.0, (datetime.now(timezone.utc) - dt).total_seconds()) / 3600.0, 2)
    except Exception:  # noqa: BLE001
        pass
    inv = last.get("invariants") or {}
    inv_ok = inv.get("status") == "pass" and int(inv.get("failed") or 0) == 0
    ok = (
        int(st.get("cycles") or 0) >= 1
        and age_h is not None
        and age_h <= 24.0
        and last.get("error") is None
        and rsi_ok
        and last.get("health_rc") == 0
        and inv_ok
    )
    return {
        "id": "scheduler_freshness",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "detail": f"cycles={st.get('cycles')} updated_at={ts} age_h={age_h} rsi={rsi} "
                  f"health_rc={last.get('health_rc')} invariants={inv.get('status')} "
                  f"inv_pass={inv.get('passed')}/{inv.get('failed')} error={last.get('error')}",
    }


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        import psutil

        return psutil.pid_exists(pid)
    except Exception:  # noqa: BLE001
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def lock_info() -> Dict[str, Any]:
    if not LOCK_PATH.is_file():
        return {"error": "lock_missing"}
    try:
        return json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"error": f"lock_invalid:{type(exc).__name__}"}


def _check_single_instance() -> Dict[str, Any]:
    info = lock_info()
    if info.get("error"):
        return {"id": "single_instance", "ok": False, "status": "fail", "detail": info["error"]}
    pid = int(info.get("pid") or 0)
    ok = _pid_alive(pid)
    return {
        "id": "single_instance",
        "ok": ok,
        "status": "pass" if ok else "fail",
        "detail": f"lock pid={pid} port={info.get('port')} alive={ok}",
    }


def resource_budget_report(cpu_sample_s: float = 0.0) -> Dict[str, Any]:
    mod = _load_engine_module(
        "scripts/governance/siqqis_resource_budget_probe.py", "pf_resource_budget"
    )
    return mod.build_report(cpu_sample_s=cpu_sample_s)


def _check_resource() -> Dict[str, Any]:
    rep = resource_budget_report(cpu_sample_s=0.0)
    ok = rep.get("status") == "pass"
    o = rep.get("observed") or {}
    return {
        "id": "resource_budget",
        "ok": ok,
        "status": str(rep.get("status") or "unknown"),
        "detail": f"rss={o.get('total_rss_mb')}MB cpu={o.get('idle_cpu_pct')}% "
                  f"groups={o.get('groups')} ports={o.get('ports')} failed={rep.get('failed')}",
    }


def backup_restore_drill() -> Dict[str, Any]:
    """Copy DB to a temp dir, read tables/sentinel there; returns detail dict."""
    if not DB_PATH.is_file():
        return {"ok": False, "error": f"db_missing:{DB_PATH}"}
    with tempfile.TemporaryDirectory(prefix="siqqis-backup-drill-") as tmp:
        copy = Path(tmp) / "siqqis_core.db"
        shutil.copy2(DB_PATH, copy)
        conn = sqlite3.connect(f"file:{copy.as_posix()}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
        finally:
            conn.close()
        missing = sorted(EXPECTED_TABLES - tables)
        rep = sentinel_evaluate(db_path=copy, live_mode=True)
        ok = not missing and bool(rep.get("clean"))
        return {"ok": ok, "copy_bytes": copy.stat().st_size, "tables": len(tables),
                "missing": missing, "sentinel_status": rep.get("status"),
                "sentinel_clean": rep.get("clean")}


def _check_backup_restore() -> Dict[str, Any]:
    r = backup_restore_drill()
    return {
        "id": "backup_restore",
        "ok": bool(r.get("ok")),
        "status": "pass" if r.get("ok") else "fail",
        "detail": json.dumps(r, ensure_ascii=False)[:220],
    }


_BUILDERS = {
    "health": _check_health,
    "route_surface": _check_route_surface,
    "store_sentinel": _check_store_sentinel,
    "scheduler_freshness": _check_scheduler,
    "single_instance": _check_single_instance,
    "resource_budget": _check_resource,
    "backup_restore": _check_backup_restore,
}


def evaluate(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    checks = [
        {
            "id": str(r.get("id") or ""),
            "ok": bool(r.get("ok")),
            "status": str(r.get("status") or "unknown"),
            "detail": str(r.get("detail") or ""),
        }
        for r in (results or [])
        if isinstance(r, dict)
    ]
    failed = [c["id"] for c in checks if not c["ok"]]
    return {"checks": checks, "failed": failed, "status": "pass" if not failed else "fail"}


def build_report() -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    for cid in CHECK_IDS:
        try:
            res = _BUILDERS[cid]()
            res["id"] = cid
        except Exception as exc:  # noqa: BLE001
            res = {"id": cid, "ok": False, "status": "error", "detail": f"{type(exc).__name__}: {exc}"}
        results.append(res)
    return {
        "ok": True,
        "schema": "siqqis.release_preflight.v1",
        "generated_at": _now_iso(),
        **evaluate(results),
    }


def run(report_path: Path | None = DEFAULT_REPORT) -> Dict[str, Any]:
    report = build_report()
    if report_path is not None:
        try:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = report_path.with_suffix(report_path.suffix + ".tmp")
            tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, report_path)
        except OSError:
            pass
    return report


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁产品发行前预检（7 项只读聚合）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="有失败项时 exit 1")
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    args = ap.parse_args(argv)
    rep = run(report_path=Path(args.report))
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(f"{str(rep.get('status')).upper()} checks={len(rep.get('checks') or [])} failed={rep.get('failed')}")
        for c in rep.get("checks") or []:
            print(f"  [{'OK' if c['ok'] else 'FAIL'}] {c['id']}: {c['detail']}")
    if args.strict and rep.get("failed"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
