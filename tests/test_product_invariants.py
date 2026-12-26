"""Product self-contained hard invariants (8 checks): positive + honest-failure cases."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
PROBE_PATH = ENGINE / "scripts" / "governance" / "product_invariants_probe.py"
CONFIG_PATH = ENGINE / "config" / "siqqis_product_invariants.json"


def _load_probe():
    spec = importlib.util.spec_from_file_location("inv_probe_under_test", str(PROBE_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _now_iso(delta_hours: float = 0.0) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=delta_hours)).isoformat().replace("+00:00", "Z")


def _make_db(path: Path, feedback_ts: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        for table in (
            "feedback_events", "hourly_agg", "metric_snapshots", "daily_agg",
            "core_outbox_items", "core_evolution_suggestions",
            "core_evolution_triage_events", "core_mind_health_scores",
        ):
            conn.execute(f'CREATE TABLE "{table}" (id INTEGER, created_at TEXT)')
        conn.execute("INSERT INTO feedback_events (id, created_at) VALUES (1, ?)", (feedback_ts,))
        conn.commit()
    finally:
        conn.close()


def _build_fixture(tmp: Path, probe) -> dict:
    proj = tmp / "engine"
    prod = tmp
    data = proj / "data"
    gov = data / "governance"
    rt = data / "runtime"
    for d in (proj / "config", gov, rt, proj / "scripts" / "ops",
              proj / "scripts" / "governance",
              proj / "siqqis_core" / "src" / "siqqis_core" / "api",
              prod / "ui", prod / "adapters"):
        d.mkdir(parents=True, exist_ok=True)
    for name in ("launch.py", "install.py", "ui/index.html", "adapters/README.md"):
        (prod / name).write_text("# stub\n", encoding="utf-8")
    (prod / "siqqis.plugin.json").write_text(json.dumps({
        "entry": "launch.py", "ui_path": "ui/index.html", "install": "install.py",
        "adapter_docs": "adapters/README.md",
    }), encoding="utf-8")
    (proj / "config" / "siqqis_brand.json").write_text("{}", encoding="utf-8")
    (proj / "config" / "siqqis_product_invariants.json").write_text("{}", encoding="utf-8")
    (proj / "config" / "siqqis_resource_budget.json").write_text("{}", encoding="utf-8")
    (proj / "siqqis_core" / "src" / "siqqis_core" / "api" / "serve.py").write_text("# stub\n", encoding="utf-8")
    (proj / "siqqis_core" / "src" / "siqqis_core" / "api" / "siqqis_core_router.py").write_text("# stub\n", encoding="utf-8")
    (proj / "scripts" / "governance" / "siqqis_core_store_sentinel.py").write_text("# stub\n", encoding="utf-8")
    (proj / "scripts" / "ops" / "siqqis_core_supervisor.py").write_text(
        'ap.add_argument("--host", default="127.0.0.1")\n'
        'env.setdefault("SIQQIS_CORE_STORE_BACKEND", "sqlite")\n',
        encoding="utf-8",
    )
    _make_db(data / "siqqis_core.db", _now_iso(1.0))
    executed = [m for m in probe.EXECUTED_MARKERS]
    (rt / "siqqis_core_scheduler_state.json").write_text(json.dumps({
        "cycles": 2, "updated_at": _now_iso(0.1),
        "last_run": {"executed": executed, "rsi": {k: 0 for k in probe.RSI_KEYS}},
    }), encoding="utf-8")
    (rt / "siqqis_core_supervisor.lock").write_text(json.dumps({
        "pid": os.getpid(), "port": 8899,
    }), encoding="utf-8")
    return {
        "project_root": proj, "product_root": prod, "data_dir": data,
        "db_path": data / "siqqis_core.db", "gov_dir": gov,
        "state_path": rt / "siqqis_core_scheduler_state.json",
        "lock_path": rt / "siqqis_core_supervisor.lock",
        "env": {}, "routes": sorted(probe.EXPECTED_CORE_ROUTES),
    }


class ProductInvariantsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = _load_probe()
        cls.config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    def test_config_has_eight_invariants_and_impls(self):
        ids = [i["id"] for i in self.config["invariants"]]
        self.assertEqual(len(ids), 8)
        self.assertEqual(set(ids), set(self.probe._CHECKS))

    def test_all_eight_pass_on_healthy_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp), self.probe)
            rep = self.probe.evaluate(self.config, ctx=ctx)
            self.assertEqual(rep["status"], "pass", json.dumps(rep, ensure_ascii=False))
            self.assertEqual(rep["passed"], 8)
            self.assertEqual(rep["failed"], 0)
            self.assertEqual(rep["source_mode"], "self_contained")

    def test_missing_db_fails_db_and_feedback(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp), self.probe)
            ctx["db_path"].unlink()
            rep = self.probe.evaluate(self.config, ctx=ctx)
            failed = {i["id"] for i in rep["invariants"] if i["status"] != "pass"}
            self.assertIn("db_health", failed)
            self.assertIn("feedback_system", failed)
            self.assertEqual(rep["status"], "fail")

    def test_split_root_env_fails_state_file_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp), self.probe)
            ctx["env"] = {"SIQQIS_DATA_ROOT": "/elsewhere/other-root"}
            rep = self.probe.evaluate(self.config, ctx=ctx)
            item = next(i for i in rep["invariants"] if i["id"] == "state_file_split")
            self.assertEqual(item["status"], "fail")

    def test_routes_extra_or_missing_fails_routes_subset(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp), self.probe)
            ctx["routes"] = sorted(self.probe.EXPECTED_CORE_ROUTES | {"/api/extra"})
            rep = self.probe.evaluate(self.config, ctx=ctx)
            item = next(i for i in rep["invariants"] if i["id"] == "routes_subset")
            self.assertEqual(item["status"], "fail")

    def test_stale_state_fails_monitoring(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp), self.probe)
            st = json.loads(ctx["state_path"].read_text(encoding="utf-8"))
            st["updated_at"] = _now_iso(48.0)
            ctx["state_path"].write_text(json.dumps(st), encoding="utf-8")
            rep = self.probe.evaluate(self.config, ctx=ctx)
            item = next(i for i in rep["invariants"] if i["id"] == "monitoring_blind_spots")
            self.assertEqual(item["status"], "fail")

    def test_stale_feedback_fails_feedback_system(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp), self.probe)
            ctx["db_path"].unlink()
            _make_db(ctx["db_path"], _now_iso(24.0 * 90))
            rep = self.probe.evaluate(self.config, ctx=ctx)
            item = next(i for i in rep["invariants"] if i["id"] == "feedback_system")
            self.assertEqual(item["status"], "fail")

    def test_dead_lock_or_non_loopback_fails_sovereignty(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp) / "a", self.probe)
            ctx["lock_path"].write_text(json.dumps({"pid": 99999999, "port": 8899}), encoding="utf-8")
            rep = self.probe.evaluate(self.config, ctx=ctx)
            item = next(i for i in rep["invariants"] if i["id"] == "agent_sovereignty")
            self.assertEqual(item["status"], "fail")
            ctx2 = _build_fixture(Path(tmp) / "b", self.probe)
            sup = ctx2["project_root"] / "scripts" / "ops" / "siqqis_core_supervisor.py"
            sup.write_text('ap.add_argument("--host", default="0.0.0.0")\nSIQQIS_CORE_STORE_BACKEND\n', encoding="utf-8")
            rep2 = self.probe.evaluate(self.config, ctx=ctx2)
            item2 = next(i for i in rep2["invariants"] if i["id"] == "agent_sovereignty")
            self.assertEqual(item2["status"], "fail")

    def test_missing_declared_file_fails_declared_path_resolvable(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = _build_fixture(Path(tmp), self.probe)
            (ctx["product_root"] / "ui" / "index.html").unlink()
            rep = self.probe.evaluate(self.config, ctx=ctx)
            item = next(i for i in rep["invariants"] if i["id"] == "declared_path_resolvable")
            self.assertEqual(item["status"], "fail")

    def test_missing_config_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = self.probe.run(config_path=Path(tmp) / "nope.json")
            self.assertEqual(rep["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
