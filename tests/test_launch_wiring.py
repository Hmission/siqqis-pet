"""Single-software launcher wiring: ensure core (8899) + body window (8888), no 8099 daemon."""

from __future__ import annotations

import importlib.util
import py_compile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LAUNCH_PATH = ROOT / "launch.py"


def _load_launch():
    spec = importlib.util.spec_from_file_location("launch_under_test", str(LAUNCH_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LaunchWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.launch = _load_launch()
        cls.src = LAUNCH_PATH.read_text(encoding="utf-8")

    def test_syntax_and_static_wiring(self):
        py_compile.compile(str(LAUNCH_PATH), doraise=True)
        for needle in (
            "siqqis_core_supervisor.py", "siqqis-core", "SIQQIS_CORE_PORT", "SIQQIS_PORT",
            "SIQQIS_NO_CORE_SERVICE", "SIQQIS_ALLOW_FOREIGN_CORE", "/healthz",
        ):
            self.assertIn(needle, self.src)
        for banned in ("king_agent_daemon", "SIQQIS_LIFE_PORT", '"8099"', ":8099", "localhost:8099"):
            self.assertNotIn(banned, self.src, f"legacy wiring remains: {banned}")

    def test_ensure_core_already_online(self):
        res = self.launch._ensure_core(
            8899,
            healthz=lambda p: {"ok": True, "profile": "siqqis-core"},
            port_open=lambda p: True,
            spawn=lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not spawn")),
            wait=lambda p, t: True,
        )
        self.assertTrue(res["ok"])
        self.assertFalse(res["started"])
        self.assertEqual(res["reason"], "already_online")

    def test_ensure_core_foreign_port_refused(self):
        res = self.launch._ensure_core(
            8899,
            healthz=lambda p: None,
            port_open=lambda p: True,
            spawn=lambda *a, **k: None,
            wait=lambda p, t: True,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "foreign")

    def test_ensure_core_foreign_allowed_by_env(self):
        with mock.patch.dict("os.environ", {"SIQQIS_ALLOW_FOREIGN_CORE": "1"}, clear=False):
            res = self.launch._ensure_core(
                8899, healthz=lambda p: None, port_open=lambda p: True,
                spawn=lambda *a, **k: None, wait=lambda p, t: True,
            )
        self.assertTrue(res["ok"])
        self.assertTrue(res["foreign"])

    def test_ensure_core_spawns_supervisor_and_waits(self):
        calls = []

        class P:
            pid = 4242

        def spawn(cmd, **kw):
            calls.append((cmd, kw))
            return P()

        res = self.launch._ensure_core(
            18899,
            healthz=lambda p: None,
            port_open=lambda p: False,
            spawn=spawn,
            wait=lambda p, t: True,
            env={},
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["started"])
        self.assertEqual(res["pid"], 4242)
        cmd = calls[0][0]
        self.assertIn("siqqis_core_supervisor.py", cmd[1])
        self.assertIn("--port", cmd)
        self.assertIn("18899", cmd)
        self.assertIn("--log-file", cmd)

    def test_ensure_core_timeout_is_honest(self):
        class P:
            pid = 7

        res = self.launch._ensure_core(
            18899, healthz=lambda p: None, port_open=lambda p: False,
            spawn=lambda *a, **k: P(), wait=lambda p, t: False, env={},
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "start_failed")

    def test_health_endpoint_reports_core(self):
        from fastapi.testclient import TestClient

        app = self.launch.create_app({"started": True, "foreign": False}, 8899, ROOT / "engine")
        with mock.patch.object(self.launch, "_core_healthz", lambda port, timeout=1.5: {"ok": True}):
            client = TestClient(app)
            r = client.get("/api/siqqis/health")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["core_service"], "online")
        self.assertEqual(body["core_port"], 8899)
        self.assertTrue(body["core_started_this_launch"])
        self.assertFalse(body["foreign_core"])
        self.assertIn("data_root", body)

    def test_health_offline_is_honest(self):
        from fastapi.testclient import TestClient

        app = self.launch.create_app({"started": False, "foreign": False}, 8899, ROOT / "engine")
        with mock.patch.object(self.launch, "_core_healthz", lambda port, timeout=1.5: None):
            client = TestClient(app)
            r = client.get("/api/siqqis/health")
        body = r.json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["core_service"], "offline")


if __name__ == "__main__":
    unittest.main()
