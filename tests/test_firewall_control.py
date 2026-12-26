"""攻性防壁控制面：本地令牌来源/授权/确认令牌一次消费/武器与档位全生命周期（隔离临时配置）。"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scripts.firewall import arsenal_toggle  # noqa: E402
from siqqis_core.api import firewall_router  # noqa: E402


class FirewallControlTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.cfg = self.tmp / "arsenal.yaml"
        shutil.copy2(ENGINE / "config" / "firewall" / "arsenal.yaml", self.cfg)
        self.signal = self.tmp / "master_off.signal"
        self.toggle_log = self.tmp / "toggle.log"
        self.entry_root = self.tmp / "engine_root"
        self.entry_root.mkdir()
        self._patches = [
            mock.patch.object(arsenal_toggle, "CONFIG_PATH", self.cfg),
            mock.patch.object(arsenal_toggle, "MASTER_OFF_SIGNAL", self.signal),
            mock.patch.object(arsenal_toggle, "TOGGLE_LOG", self.toggle_log),
            mock.patch.object(arsenal_toggle, "write_lineage", lambda *a, **k: None),
            mock.patch.dict(os.environ, {}, clear=False),
        ]
        for p in self._patches:
            p.start()
        os.environ.pop(firewall_router.ADMIN_TOKEN_ENV, None)
        self.app = FastAPI()
        self.app.include_router(firewall_router.router)
        self.app.state.firewall_root = str(self.entry_root)
        self.client = TestClient(self.app)

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_local_admin_token_autoprovision_and_env_override(self):
        token, source = firewall_router.ensure_admin_token(self.entry_root)
        self.assertEqual(source, "local_file")
        self.assertTrue(token)
        p = firewall_router._local_admin_token_path(self.entry_root)
        self.assertTrue(p.is_file())
        self.assertEqual(p.read_text(encoding="utf-8").strip(), token)
        token2, source2 = firewall_router.ensure_admin_token(self.entry_root)
        self.assertEqual((token2, source2), (token, "local_file"))
        status = firewall_router._control_status(self.entry_root)
        self.assertTrue(status["available"])
        self.assertEqual(status["token_source"], "local_file")
        self.assertIn("local_token", status["auth"])

        with mock.patch.dict(os.environ, {firewall_router.ADMIN_TOKEN_ENV: "env-token"}):
            token3, source3 = firewall_router.ensure_admin_token(self.entry_root)
            self.assertEqual((token3, source3), ("env-token", "env"))
            status2 = firewall_router._control_status(self.entry_root)
            self.assertEqual(status2["token_source"], "env")
            self.assertEqual(status2["auth"], "bearer_admin_token+short_lived_confirm_token")

    def test_control_confirm_apply_lifecycle_and_guards(self):
        token, _ = firewall_router.ensure_admin_token(self.entry_root)
        h = {"Authorization": f"Bearer {token}"}
        st = self.client.get("/api/siqqis/firewall/control/status")
        self.assertEqual(st.status_code, 200)
        self.assertTrue(st.json()["available"])
        self.assertEqual(st.json()["token_source"], "local_file")

        noauth = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "teardown"})
        self.assertEqual(noauth.status_code, 401)
        wrong = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "teardown"}, headers={"Authorization": "Bearer wrong"})
        self.assertEqual(wrong.status_code, 401)
        bad_action = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "nuke"}, headers=h)
        self.assertEqual(bad_action.status_code, 422)
        bad_weapon = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "set_weapon", "weapon": "spike_strip", "enabled": True}, headers=h)
        self.assertEqual(bad_weapon.status_code, 422)

        c1 = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "set_weapon", "weapon": "detector", "enabled": False}, headers=h)
        self.assertEqual(c1.status_code, 200, c1.text)
        confirm_token = c1.json()["confirm_token"]
        mismatch = self.client.post("/api/siqqis/firewall/control/apply", json={"action": "set_weapon", "weapon": "detector", "enabled": True, "confirm_token": confirm_token}, headers=h)
        self.assertEqual(mismatch.status_code, 409)
        self.assertEqual(mismatch.json()["detail"], "confirm_token_action_mismatch")
        ok = self.client.post("/api/siqqis/firewall/control/apply", json={"action": "set_weapon", "weapon": "detector", "enabled": False, "confirm_token": confirm_token}, headers=h)
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertTrue(ok.json()["ok"])
        cfg = yaml.safe_load(self.cfg.read_text(encoding="utf-8"))
        self.assertFalse(cfg["weapons"]["detector"]["enabled"])
        reused = self.client.post("/api/siqqis/firewall/control/apply", json={"action": "set_weapon", "weapon": "detector", "enabled": False, "confirm_token": confirm_token}, headers=h)
        self.assertEqual(reused.status_code, 409)

        # master_off -> teardown all + signal; clear_master_signal -> signal removed
        c2 = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "master_off"}, headers=h)
        t2 = c2.json()["confirm_token"]
        a2 = self.client.post("/api/siqqis/firewall/control/apply", json={"action": "master_off", "confirm_token": t2}, headers=h)
        self.assertEqual(a2.status_code, 200, a2.text)
        self.assertTrue(self.signal.is_file())
        cfg2 = yaml.safe_load(self.cfg.read_text(encoding="utf-8"))
        self.assertFalse(any(w.get("enabled") for w in (cfg2.get("weapons") or {}).values()))
        c3 = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "clear_master_signal"}, headers=h)
        a3 = self.client.post("/api/siqqis/firewall/control/apply", json={"action": "clear_master_signal", "confirm_token": c3.json()["confirm_token"]}, headers=h)
        self.assertEqual(a3.status_code, 200, a3.text)
        self.assertFalse(self.signal.exists())

        # deploy -> re-enable implemented weapons
        c4 = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "deploy"}, headers=h)
        a4 = self.client.post("/api/siqqis/firewall/control/apply", json={"action": "deploy", "confirm_token": c4.json()["confirm_token"]}, headers=h)
        self.assertEqual(a4.status_code, 200, a4.text)
        cfg3 = yaml.safe_load(self.cfg.read_text(encoding="utf-8"))
        self.assertTrue(cfg3["weapons"]["detector"]["enabled"])
        self.assertTrue(cfg3["weapons"]["eggshell"]["enabled"])

        # teardown -> all off
        c5 = self.client.post("/api/siqqis/firewall/control/confirm", json={"action": "teardown"}, headers=h)
        a5 = self.client.post("/api/siqqis/firewall/control/apply", json={"action": "teardown", "confirm_token": c5.json()["confirm_token"]}, headers=h)
        self.assertEqual(a5.status_code, 200, a5.text)
        cfg4 = yaml.safe_load(self.cfg.read_text(encoding="utf-8"))
        self.assertFalse(any(w.get("enabled") for w in (cfg4.get("weapons") or {}).values()))


if __name__ == "__main__":
    unittest.main()
