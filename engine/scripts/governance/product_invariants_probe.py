"""硅炁产品硬不变量只读探针（8 条，产品自包含，不依赖 dev 全检快照）。

判据全部来自产品自有信号：
  1. db_health                 单库可读 + 8 张核心表可查询
  2. disk_health               数据盘可用空间（≥512MB 且 ≥1%）
  3. state_file_split          DB/状态/锁/治理目录都在 engine/data 内；env 根不越界
  4. declared_path_resolvable  plugin 声明路径 + 核心运行时文件全部存在
  5. routes_subset             core 剖面路由集合 == 契约 47 条
  6. monitoring_blind_spots    调度 state 新鲜 + 核心步骤与 RSI 五相位齐全
  7. feedback_system           feedback_events 非空且最新记录 ≤30 天
  8. agent_sovereignty         supervisor 默认回环 + 单实例锁 owner alive + 数据桥钉 sqlite

缺数据/缺文件/解析失败 = fail/unknown，不补绿。
输出 schema: siqqis.product_invariants_report.v1
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

PRODUCT_ROOT = PROJECT_ROOT.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "siqqis_core.db"
GOV_DIR = DATA_DIR / "governance"
RUNTIME_DIR = DATA_DIR / "runtime"
STATE_PATH = RUNTIME_DIR / "siqqis_core_scheduler_state.json"
LOCK_PATH = RUNTIME_DIR / "siqqis_core_supervisor.lock"
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "siqqis_product_invariants.json"
SCHEMA = "siqqis.product_invariants_report.v1"

EXPECTED_TABLES = (
    "feedback_events", "hourly_agg", "metric_snapshots", "daily_agg",
    "core_outbox_items", "core_evolution_suggestions",
    "core_evolution_triage_events", "core_mind_health_scores",
)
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
RSI_KEYS = ("evo_step_rc", "triage_rc", "verify_rc", "method_cadence_rc", "intent_rc")
EXECUTED_MARKERS = (
    "governance_health_check --quick",
    "product_invariants_probe",
    "PATROL-7:feedback_analyzer health",
    "RSI:EVO-STEP",
    "RSI:EVO-TRIAGE",
    "RSI:EVO-VERIFY",
    "RSI:METHOD-CADENCE",
    "RSI:INTENT-METRICS",
)
MIN_FREE_MB = 512.0
MIN_FREE_PCT = 1.0
FEEDBACK_MAX_AGE_DAYS = 30.0
STATE_MAX_AGE_HOURS = 24.0
ROOT_ENV_KEYS = ("SIQQIS_HOME", "SIQQIS_STORAGE_ROOT", "SIQQIS_DATA_ROOT")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _default_ctx() -> Dict[str, Any]:
    return {
        "project_root": PROJECT_ROOT,
        "product_root": PRODUCT_ROOT,
        "data_dir": DATA_DIR,
        "db_path": DB_PATH,
        "gov_dir": GOV_DIR,
        "state_path": STATE_PATH,
        "lock_path": LOCK_PATH,
        "env": os.environ,
        "routes": None,
    }


def _pass(msg: str) -> Dict[str, Any]:
    return {"status": "pass", "message": msg}


def _fail(msg: str) -> Dict[str, Any]:
    return {"status": "fail", "message": msg}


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


def _parse_age_hours(ts: Any, now: datetime) -> float | None:
    try:
        s = str(ts).replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return round(max(0.0, (now - dt).total_seconds()) / 3600.0, 2)
    except Exception:  # noqa: BLE001
        return None


def _check_db_health(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    db = Path(ctx["db_path"])
    if not db.is_file():
        return _fail(f"db_missing:{db.name}")
    try:
        conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            missing = sorted(set(EXPECTED_TABLES) - tables)
            if missing:
                return _fail(f"missing_tables={missing}")
            for t in EXPECTED_TABLES:
                conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        return _fail(f"db_error:{type(exc).__name__}:{str(exc)[:80]}")
    return _pass(f"tables={len(EXPECTED_TABLES)} db={db.name}")


def _check_disk_health(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    try:
        usage = shutil.disk_usage(str(ctx["data_dir"]))
    except OSError as exc:
        return _fail(f"disk_usage_error:{type(exc).__name__}")
    free_mb = round(usage.free / 1048576.0, 1)
    pct = round((usage.free / usage.total * 100.0) if usage.total else 0.0, 2)
    if free_mb < MIN_FREE_MB or pct < MIN_FREE_PCT:
        return _fail(f"low_disk:free_mb={free_mb} free_pct={pct}")
    return _pass(f"free_mb={free_mb} free_pct={pct}")


def _check_state_file_split(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    data_root = Path(ctx["data_dir"]).resolve()
    allowed = {Path(ctx["project_root"]).resolve(), data_root}
    targets = {
        "db": Path(ctx["db_path"]),
        "state": Path(ctx["state_path"]),
        "lock": Path(ctx["lock_path"]),
        "governance": Path(ctx["gov_dir"]),
    }
    outside: List[str] = []
    for name, p in targets.items():
        try:
            rp = Path(p).resolve()
        except OSError:
            rp = Path(p)
        if rp != data_root and data_root not in rp.parents:
            outside.append(f"{name}:{p}")
    env_bad: List[str] = []
    env = ctx.get("env") or {}
    for key in ROOT_ENV_KEYS:
        val = env.get(key)
        if not val:
            continue
        try:
            rp = Path(str(val)).expanduser().resolve()
        except OSError:
            rp = Path(str(val))
        if rp not in allowed:
            env_bad.append(f"{key}={val}")
    if outside or env_bad:
        return _fail(f"split:outside={outside} env={env_bad}")
    return _pass(f"single_root={data_root.name}")


def _check_declared_path_resolvable(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    prod = Path(ctx["product_root"])
    proj = Path(ctx["project_root"])
    plugin = prod / "siqqis.plugin.json"
    if not plugin.is_file():
        return _fail("plugin_manifest_missing")
    try:
        manifest = json.loads(plugin.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _fail(f"plugin_manifest_invalid:{type(exc).__name__}")
    declared: List[tuple[str, Path]] = []
    for key in ("entry", "ui_path", "install", "adapter_docs"):
        val = manifest.get(key)
        if val:
            declared.append((f"plugin.{key}", prod / str(val)))
    essentials = {
        "serve": proj / "siqqis_core" / "src" / "siqqis_core" / "api" / "serve.py",
        "core_router": proj / "siqqis_core" / "src" / "siqqis_core" / "api" / "siqqis_core_router.py",
        "supervisor": proj / "scripts" / "ops" / "siqqis_core_supervisor.py",
        "sentinel": proj / "scripts" / "governance" / "siqqis_core_store_sentinel.py",
        "brand_cfg": proj / "config" / "siqqis_brand.json",
        "invariants_cfg": proj / "config" / "siqqis_product_invariants.json",
        "budget_cfg": proj / "config" / "siqqis_resource_budget.json",
    }
    all_paths = declared + list(essentials.items())
    missing = [f"{name}:{p}" for name, p in all_paths if not p.is_file()]
    if missing:
        return _fail(f"missing={missing}")
    return _pass(f"resolved={len(all_paths)}")


def _core_routes(ctx: Dict[str, Any]) -> List[str]:
    for p in (str(ctx["project_root"]), str(Path(ctx["project_root"]) / "siqqis_core" / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from siqqis_core.api.serve import create_standalone_app

    app = create_standalone_app(profile="siqqis-core")
    return sorted({str(getattr(rt, "path", "")) for rt in app.routes})


def _check_routes_subset(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    routes = ctx.get("routes")
    if routes is None:
        try:
            routes = _core_routes(ctx)
        except Exception as exc:  # noqa: BLE001
            return _fail(f"core_app_import_error:{type(exc).__name__}:{str(exc)[:80]}")
    got = frozenset(str(r) for r in routes)
    missing = sorted(EXPECTED_CORE_ROUTES - got)
    extra = sorted(got - EXPECTED_CORE_ROUTES)
    if missing or extra or len(got) != len(EXPECTED_CORE_ROUTES):
        return _fail(f"routes={len(got)} missing={missing} extra={extra}")
    return _pass(f"routes={len(got)}")


def _check_monitoring(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    st_path = Path(ctx["state_path"])
    if not st_path.is_file():
        return _fail("scheduler_state_missing")
    try:
        st = json.loads(st_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _fail(f"scheduler_state_invalid:{type(exc).__name__}")
    cycles = int(st.get("cycles") or 0)
    last = st.get("last_run") or {}
    executed = [str(x) for x in (last.get("executed") or [])]
    missing_steps = [m for m in EXECUTED_MARKERS if not any(m in e for e in executed)]
    rsi = last.get("rsi") or {}
    missing_rsi = [k for k in RSI_KEYS if k not in rsi]
    age_h = _parse_age_hours(st.get("updated_at"), now)
    if cycles < 1:
        return _fail("no_cycles")
    if missing_steps:
        return _fail(f"missing_executed={missing_steps}")
    if missing_rsi:
        return _fail(f"missing_rsi={missing_rsi}")
    if age_h is None or age_h > STATE_MAX_AGE_HOURS:
        return _fail(f"state_stale:age_h={age_h}")
    return _pass(f"cycles={cycles} age_h={age_h} executed={len(executed)}")


def _check_feedback(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    db = Path(ctx["db_path"])
    if not db.is_file():
        return _fail("db_missing")
    try:
        conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            cnt = int(conn.execute("SELECT COUNT(*) FROM feedback_events").fetchone()[0])
            latest_raw = conn.execute("SELECT MAX(created_at) FROM feedback_events").fetchone()[0]
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        return _fail(f"feedback_query_error:{type(exc).__name__}")
    if cnt <= 0:
        return _fail("feedback_events_empty")
    age_h = _parse_age_hours(latest_raw, now)
    if age_h is None:
        return _fail("feedback_latest_unparseable")
    age_days = round(age_h / 24.0, 2)
    if age_days > FEEDBACK_MAX_AGE_DAYS:
        return _fail(f"feedback_stale:age_days={age_days}")
    return _pass(f"feedback_events={cnt} latest_age_days={age_days}")


def _check_sovereignty(ctx: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    proj = Path(ctx["project_root"])
    sup = proj / "scripts" / "ops" / "siqqis_core_supervisor.py"
    if not sup.is_file():
        return _fail("supervisor_missing")
    src = sup.read_text(encoding="utf-8", errors="ignore")
    if not re.search(r'add_argument\(\s*"--host"\s*,\s*default\s*=\s*"127\.0\.0\.1"', src):
        return _fail("supervisor_host_not_loopback")
    if "SIQQIS_CORE_STORE_BACKEND" not in src:
        return _fail("store_backend_not_pinned")
    lock = Path(ctx["lock_path"])
    if not lock.is_file():
        return _fail("supervisor_lock_missing")
    try:
        info = json.loads(lock.read_text(encoding="utf-8"))
        pid = int(info.get("pid") or 0)
    except (OSError, ValueError) as exc:
        return _fail(f"supervisor_lock_invalid:{type(exc).__name__}")
    if not _pid_alive(pid):
        return _fail(f"supervisor_lock_owner_dead:{pid}")
    return _pass(f"loopback=127.0.0.1 lock_pid={pid} store=sqlite")


_CHECKS = {
    "db_health": _check_db_health,
    "disk_health": _check_disk_health,
    "state_file_split": _check_state_file_split,
    "declared_path_resolvable": _check_declared_path_resolvable,
    "routes_subset": _check_routes_subset,
    "monitoring_blind_spots": _check_monitoring,
    "feedback_system": _check_feedback,
    "agent_sovereignty": _check_sovereignty,
}


def evaluate(config: Dict[str, Any] | None, *, ctx: Dict[str, Any] | None = None, now: float | None = None) -> Dict[str, Any]:
    now_dt = datetime.fromtimestamp(now if now is not None else datetime.now(timezone.utc).timestamp(), tz=timezone.utc)
    c = _default_ctx()
    if ctx:
        c.update(ctx)
    invariants = (config or {}).get("invariants") if isinstance(config, dict) else None
    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": _now_iso(),
        "config_schema": (config or {}).get("schema") if isinstance(config, dict) else "",
        "source_mode": "self_contained",
        "total": len(invariants or []),
        "passed": 0,
        "failed": 0,
        "status": "unknown",
        "invariants": [],
    }
    if not isinstance(invariants, list) or not invariants:
        report["error"] = "config_invalid_or_empty"
        return report
    ok_count = 0
    bad_count = 0
    for inv in invariants:
        cid = str((inv or {}).get("id") or "")
        label = str((inv or {}).get("label") or "")
        fn = _CHECKS.get(cid)
        if fn is None:
            res = {"status": "unknown", "message": "no_check_impl"}
        else:
            try:
                res = fn(c, now_dt)
            except Exception as exc:  # noqa: BLE001
                res = {"status": "fail", "message": f"check_error:{type(exc).__name__}:{str(exc)[:80]}"}
        report["invariants"].append({
            "id": cid, "label": label,
            "status": res["status"], "message": str(res.get("message") or "")[:200],
        })
        if res["status"] == "pass":
            ok_count += 1
        else:
            bad_count += 1
    report["passed"] = ok_count
    report["failed"] = bad_count
    report["status"] = "pass" if bad_count == 0 else "fail"
    return report


def run(*, config_path: Path = DEFAULT_CONFIG, ctx: Dict[str, Any] | None = None,
        now: float | None = None) -> Dict[str, Any]:
    if not config_path.exists():
        return {"schema": SCHEMA, "generated_at": _now_iso(), "status": "unknown",
                "error": f"config missing: {config_path}"}
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"schema": SCHEMA, "generated_at": _now_iso(), "status": "unknown",
                "error": f"config invalid: {exc}"}
    return evaluate(config, ctx=ctx, now=now)


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁产品硬不变量只读探针（8 条，产品自包含）")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    report = run(config_path=Path(args.config))
    if args.out:
        out = Path(args.out)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(out.suffix + ".tmp")
            tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, out)
        except OSError:
            pass
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("status") in ("pass", "unknown") else 1


if __name__ == "__main__":
    raise SystemExit(main())
