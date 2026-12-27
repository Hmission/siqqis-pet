"""P0 防壁运行时：seed/runtime 配置隔离 + 恢复出厂 + Eggshell 真挂载（shadow/enforce/门控）。"""

from __future__ import annotations

import json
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
from scripts.firewall.eggshell.middleware import EggshellMiddleware  # noqa: E402
from siqqis_core.api import firewall_router  # noqa: E402
from siqqis_core.firewall.capabilities import CAPABILITIES  # noqa: E402
from siqqis_core.firewall.mount import mount_core_firewall  # noqa: E402


def _write_stub_impls(root: Path) -> None:
    for cap in CAPABILITIES.values():
        fp = root / cap.implementation
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("# stub\n", encoding="utf-8")


def _seed_root(tmp: Path, *, eggshell_enabled: bool = True) -> Path:
    seed = tmp / "config" / "firewall" / "arsenal.yaml"
    seed.parent.mkdir(parents=True, exist_ok=True)
    cfg = yaml.safe_load((ENGINE / "config" / "firewall" / "arsenal.yaml").read_text(encoding="utf-8")) or {}
    for cat in ("weapons", "deception"):
        for name, slot in (cfg.get(cat) or {}).items():
            if isinstance(slot, dict):
                slot["enabled"] = bool(eggshell_enabled and name == "eggshell")
    seed.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    shutil.copy2(ENGINE / "config" / "firewall" / "eggshell.yaml", tmp / "config" / "firewall" / "eggshell.yaml")
    _write_stub_impls(tmp)
    return seed


class FirewallConfigIsolationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.seed = _seed_root(self.tmp, eggshell_enabled=True)
        self.seed_bytes = self.seed.read_bytes()
        self.runtime = self.tmp / "data" / "firewall" / "arsenal.runtime.yaml"
        self.signal = self.tmp / "data" / "firewall" / "master_off.signal"
        self.toggle_log = self.tmp / "logs" / "firewall" / "toggle.log"
        self._patches = [
            mock.patch.object(arsenal_toggle, "SEED_CONFIG_PATH", self.seed),
            mock.patch.object(arsenal_toggle, "RUNTIME_CONFIG_PATH", self.runtime),
            mock.patch.object(arsenal_toggle, "CONFIG_PATH", self.runtime),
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
        self.app.state.firewall_root = str(self.tmp)
        self.app.state.firewall_runtime_state = {
            "eggshell": {"mounted": True, "running": True, "data_quality": "ok"},
            "detector": {"mounted": True, "running": True, "data_quality": "ok"},
            "control_plane": {"mounted": True, "running": True, "data_quality": "ok"},
            "observability": {"mounted": True, "running": True, "data_quality": "ok"},
            "honeytrap": {"mounted": True, "running": True, "data_quality": "ok"},
            "semantic_guard": {"mounted": True, "running": True, "data_quality": "ok"},
            "deception": {"mounted": True, "running": True, "data_quality": "ok"},
        }
        self.client = TestClient(self.app)

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _headers(self):
        token, _ = firewall_router.ensure_admin_token(self.tmp)
        return {"Authorization": f"Bearer {token}"}

    def _apply(self, action, extra=None):
        payload = {"action": action, **(extra or {})}
        h = self._headers()
        c = self.client.post("/api/siqqis/firewall/control/confirm", json=payload, headers=h)
        self.assertEqual(c.status_code, 200, c.text)
        a = self.client.post("/api/siqqis/firewall/control/apply", json={**payload, "confirm_token": c.json()["confirm_token"]}, headers=h)
        return a

    def test_factory_seed_boundary_shadow_and_offensive_off(self):
        s = self.client.get("/api/siqqis/firewall/situation").json()
        self.assertEqual(s["configured_on"], 1)
        self.assertEqual(s["configured_total"], 8)
        self.assertEqual(s["offensive_configured_on"], 0)
        self.assertEqual(s["offensive_configured_total"], 7)
        self.assertEqual(s["offensive_configured_posture_level"], "off")
        b = s["boundary"]
        self.assertTrue(b["enabled"])
        self.assertTrue(b["effective_enabled"])
        self.assertEqual(b["mode"], "shadow")
        self.assertEqual(b["forms"]["input_sanitizer"]["mode"], "shadow")
        self.assertEqual(b["forms"]["security_headers"]["mode"], "enforce")
        self.assertFalse(self.runtime.exists(), "读取阶段不得写运行期覆盖文件")
        self.assertEqual(self.seed.read_bytes(), self.seed_bytes, "seed 文件不得被读取修改")

    def test_actions_write_runtime_override_not_seed_and_reset_restores(self):
        a1 = self._apply("deploy")
        self.assertEqual(a1.status_code, 200, a1.text)
        self.assertEqual(a1.json()["message"], "deploy enabled 4 slots")
        self.assertTrue(self.runtime.is_file(), "运行期覆盖应落在 data/firewall/arsenal.runtime.yaml")
        self.assertEqual(self.seed.read_bytes(), self.seed_bytes, "seed 必须保持只读")
        s1 = self.client.get("/api/siqqis/firewall/situation").json()
        self.assertEqual(s1["offensive_configured_on"], 4)
        self.assertEqual(s1["offensive_configured_posture_level"], "std")
        self.assertEqual(s1["configured_on"], 5)
        self.assertTrue(s1["boundary"]["enabled"])
        self.assertEqual(s1["boundary"]["mode"], "shadow")
        ctl1 = self.client.get("/api/siqqis/firewall/control/status").json()
        self.assertTrue(any("DEPLOY" in line for line in ctl1["recent_actions"]))
        self.assertTrue(any(c["id"] == "eggshell_config" and c["ok"] for c in ctl1["checks"]))
        self.assertTrue(any(c["id"] == "runtime_mount" and c["ok"] for c in ctl1["checks"]))

        a2 = self._apply("deploy_full")
        self.assertEqual(a2.status_code, 200, a2.text)
        self.assertEqual(a2.json()["message"], "deploy_full enabled 3 slots")
        s2 = self.client.get("/api/siqqis/firewall/situation").json()
        self.assertEqual(s2["offensive_configured_on"], 7)
        self.assertEqual(s2["offensive_configured_posture_level"], "high")

        a3 = self._apply("reset_defaults")
        self.assertEqual(a3.status_code, 200, a3.text)
        self.assertFalse(self.runtime.exists(), "恢复出厂应删除运行期覆盖")
        self.assertEqual(self.seed.read_bytes(), self.seed_bytes)
        s3 = self.client.get("/api/siqqis/firewall/situation").json()
        self.assertEqual(s3["offensive_configured_on"], 0)
        self.assertEqual(s3["offensive_configured_posture_level"], "off")
        self.assertTrue(s3["boundary"]["enabled"])
        self.assertEqual(s3["boundary"]["mode"], "shadow")

        a4 = self._apply("teardown")
        self.assertEqual(a4.status_code, 200, a4.text)
        s4 = self.client.get("/api/siqqis/firewall/situation").json()
        self.assertEqual(s4["configured_on"], 0)
        self.assertFalse(s4["boundary"]["enabled"])
        self.assertEqual(s4["boundary"]["mode"], "disabled")


class EggshellMountTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.seed = _seed_root(self.tmp, eggshell_enabled=True)
        self.runtime = self.tmp / "data" / "firewall" / "arsenal.runtime.yaml"
        self.signal = self.tmp / "data" / "firewall" / "master_off.signal"
        self.toggle_log = self.tmp / "logs" / "firewall" / "toggle.log"
        self._old_secret = os.environ.get("EGGSHELL_CSRF_SECRET")
        self._old_egg_off = os.environ.get("SIQQIS_EGGSHELL")
        os.environ.pop("SIQQIS_EGGSHELL", None)
        os.environ.pop("EGGSHELL_CSRF_SECRET", None)
        self._patches = [
            mock.patch.object(arsenal_toggle, "SEED_CONFIG_PATH", self.seed),
            mock.patch.object(arsenal_toggle, "RUNTIME_CONFIG_PATH", self.runtime),
            mock.patch.object(arsenal_toggle, "CONFIG_PATH", self.runtime),
            mock.patch.object(arsenal_toggle, "MASTER_OFF_SIGNAL", self.signal),
            mock.patch.object(arsenal_toggle, "TOGGLE_LOG", self.toggle_log),
            mock.patch.object(arsenal_toggle, "write_lineage", lambda *a, **k: None),
        ]
        for p in self._patches:
            p.start()
        self.log_path = self.tmp / "data" / "firewall" / "attack_log.jsonl"

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        if self._old_secret is None:
            os.environ.pop("EGGSHELL_CSRF_SECRET", None)
        else:
            os.environ["EGGSHELL_CSRF_SECRET"] = self._old_secret
        if self._old_egg_off is None:
            os.environ.pop("SIQQIS_EGGSHELL", None)
        else:
            os.environ["SIQQIS_EGGSHELL"] = self._old_egg_off
        self._tmp.cleanup()

    def _make_app(self):
        app = FastAPI()

        @app.get("/healthz")
        def healthz():
            return {"ok": True}

        @app.post("/api/echo")
        def echo(payload: dict):
            return payload

        state = mount_core_firewall(app, root=self.tmp)
        self.assertTrue(state["eggshell"]["mounted"], state)
        return app

    def _events(self):
        if not self.log_path.is_file():
            return []
        import json

        out = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
        return out

    def test_eggshell_mount_shadow_gate_and_kill_switches(self):
        app = self._make_app()
        client = TestClient(app)
        r = client.get("/healthz")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("x-frame-options"), "DENY")
        self.assertIn("content-security-policy", r.headers)

        # shadow：命中 SQLi 模式只记录不阻断
        r = client.post("/api/echo", json={"q": "1 OR 1=1"})
        self.assertEqual(r.status_code, 200)
        ev = self._events()
        self.assertGreaterEqual(len(ev), 1)
        self.assertTrue(all(e["type"] == "eggshell_blocked" and e["form"] == "input_sanitizer" and e["mode"] == "shadow" for e in ev))
        baseline = len(ev)

        # 关闭 arsenal eggshell 槽位 → 门控跳过，不再记录/注入头
        cfg = yaml.safe_load(self.seed.read_text(encoding="utf-8"))
        cfg["weapons"]["eggshell"]["enabled"] = False
        self.seed.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        r = client.post("/api/echo", json={"q": "1 OR 1=1"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self._events()), baseline)
        self.assertIsNone(r.headers.get("x-frame-options"))

        # 重新开启 + 环境总闸 SIQQIS_EGGSHELL=off → EggshellMiddleware 自身熄灭
        cfg["weapons"]["eggshell"]["enabled"] = True
        self.seed.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        with mock.patch.dict(os.environ, {"SIQQIS_EGGSHELL": "off"}):
            r = client.post("/api/echo", json={"q": "1 OR 1=1"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self._events()), baseline)
        self.assertIsNone(r.headers.get("x-frame-options"))

    def test_eggshell_enforce_blocks_standard_pattern(self):
        cfg_path = self.tmp / "config" / "firewall" / "eggshell.yaml"
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        cfg["forms"]["input_sanitizer"]["mode"] = "enforce"
        cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        os.environ["EGGSHELL_CSRF_SECRET"] = "test-secret"
        app = FastAPI()

        @app.post("/api/echo")
        def echo(payload: dict):
            return payload

        app.add_middleware(EggshellMiddleware, repo_root=str(self.tmp))
        client = TestClient(app)
        blocked = client.post("/api/echo", json={"q": "1 OR 1=1"})
        self.assertEqual(blocked.status_code, 400, blocked.text)
        self.assertIn("input_sanitizer", blocked.json().get("error", ""))
        ok = client.post("/api/echo", json={"q": "hello"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json(), {"q": "hello"})



class OffensiveMountTests(unittest.TestCase):
    """P1：瓮城/语义/伪装三武器真实挂载 + 热切换 + 统一审计 + 重启持久化。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.seed = _seed_root(self.tmp, eggshell_enabled=True)
        self.seed_bytes = self.seed.read_bytes()
        self.runtime = self.tmp / "data" / "firewall" / "arsenal.runtime.yaml"
        self.signal = self.tmp / "data" / "firewall" / "master_off.signal"
        self.toggle_log = self.tmp / "logs" / "firewall" / "toggle.log"
        self.attack_log = self.tmp / "data" / "firewall" / "attack_log.jsonl"
        self.catch_log = self.tmp / "data" / "firewall" / "honey_trap_catches.jsonl"
        self.profiles = self.tmp / "data" / "firewall" / "adversary_profiles"
        self._env_keys = (
            "SIQQIS_FIREWALL_ATTACK_LOG", "SIQQIS_FIREWALL_CATCH_LOG",
            "SIQQIS_FIREWALL_ADVERSARY_DIR", "SIQQIS_HONEY_TRAPS",
            "SIQQIS_EGGSHELL", "EGGSHELL_CSRF_SECRET",
        )
        self._old_env = {k: os.environ.get(k) for k in self._env_keys}
        os.environ["SIQQIS_FIREWALL_ATTACK_LOG"] = str(self.attack_log)
        os.environ["SIQQIS_FIREWALL_CATCH_LOG"] = str(self.catch_log)
        os.environ["SIQQIS_FIREWALL_ADVERSARY_DIR"] = str(self.profiles)
        for key in ("SIQQIS_HONEY_TRAPS", "SIQQIS_EGGSHELL", "EGGSHELL_CSRF_SECRET"):
            os.environ.pop(key, None)
        self._patches = [
            mock.patch.object(arsenal_toggle, "SEED_CONFIG_PATH", self.seed),
            mock.patch.object(arsenal_toggle, "RUNTIME_CONFIG_PATH", self.runtime),
            mock.patch.object(arsenal_toggle, "CONFIG_PATH", self.runtime),
            mock.patch.object(arsenal_toggle, "MASTER_OFF_SIGNAL", self.signal),
            mock.patch.object(arsenal_toggle, "TOGGLE_LOG", self.toggle_log),
            mock.patch.object(arsenal_toggle, "write_lineage", lambda *a, **k: None),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        for key, old in self._old_env.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        self._tmp.cleanup()

    def _make_app(self):
        app = FastAPI()
        app.include_router(firewall_router.router)

        @app.get("/healthz")
        def healthz():
            return {"ok": True}

        state = mount_core_firewall(app, root=self.tmp)
        app.state.firewall_runtime_state = state
        return app, state

    def _jsonl(self, path: Path) -> list[dict]:
        if not path.is_file():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
        return out

    def _event_count(self) -> int:
        return len(self._jsonl(self.attack_log))

    def test_mounts_exist_and_disabled_routes_return_404_without_audit(self):
        app, state = self._make_app()
        for name in ("eggshell", "honeytrap", "semantic_guard", "deception", "control_plane", "observability"):
            self.assertTrue(state[name]["mounted"], (name, state[name]))
            self.assertTrue(state[name]["running"], (name, state[name]))
        routes = {getattr(rt, "path", "") for rt in app.routes}
        for path in ("/api/honey/free-login", "/api/honey/admin/probe", "/api/honey/bait"):
            self.assertIn(path, routes)
        client = TestClient(app)
        r = client.post("/api/honey/free-login", json={"username": "probe"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json().get("detail"), "Not Found")
        self.assertEqual(client.get("/api/honey/admin/probe").status_code, 404)
        self.assertEqual(client.get("/api/honey/bait").status_code, 404)
        decoy = client.get("/.env")
        self.assertEqual(decoy.status_code, 404)
        self.assertNotIn("APP_ENV", decoy.text)
        self.assertIsNone(decoy.headers.get("x-siqqis_core-promptbomb-probe"))
        self.assertIsNone(decoy.headers.get("x-powered-by"))
        self.assertEqual(self._jsonl(self.attack_log), [])
        self.assertFalse(self.catch_log.exists())
        # 边界盾仍真实在岗（默认影子；安全头）
        health = client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.headers.get("x-frame-options"), "DENY")
        self.assertEqual(self.seed.read_bytes(), self.seed_bytes)

    def test_enable_mounts_immediately_and_audit_aggregates(self):
        app, state = self._make_app()
        client = TestClient(app)
        rc, message, changed = arsenal_toggle.apply_deploy_full(
            i_am_king=True, i_am_king_full=True, source="api",
        )
        self.assertEqual(rc, 0, message)
        self.assertEqual(changed, 7)
        self.assertTrue(self.runtime.is_file())

        login = client.post("/api/honey/free-login", json={"username": "root"})
        self.assertEqual(login.status_code, 200, login.text)
        body = login.json()
        self.assertTrue(str(body.get("token", "")).startswith("siqqis_core_"))
        self.assertIn("HONEY_TRAP_2026_04", body["_meta"]["note"])
        self.assertEqual(login.headers.get("x-siqqis_core-promptbomb-probe"), "header-only-v1")

        admin = client.get("/api/honey/admin/probe")
        self.assertEqual(admin.status_code, 200)
        self.assertIn("HONEY_TRAP_2026_04", admin.json()["_meta"]["note"])

        bait = client.get("/api/honey/bait")
        self.assertEqual(bait.status_code, 200)
        self.assertIn("SIQQIS_CORE-TRAP", bait.text)

        decoy = client.get("/.env")
        self.assertEqual(decoy.status_code, 200)
        self.assertIn("APP_ENV=production", decoy.text)
        self.assertTrue(decoy.headers.get("server") or decoy.headers.get("x-powered-by"))
        self.assertTrue(decoy.headers.get("x-request-id"))

        health = client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.headers.get("server") or health.headers.get("x-powered-by"))
        self.assertEqual(health.headers.get("x-frame-options"), "DENY")
        self.assertIsNone(health.headers.get("x-siqqis_core-promptbomb-probe"))

        self.assertEqual(len(self._jsonl(self.catch_log)), 3)
        events = self._jsonl(self.attack_log)
        types = [e.get("type") for e in events]
        self.assertEqual(types.count("honey_triggered"), 3)
        self.assertEqual(types.count("banner_served"), 1)
        self.assertTrue(all(e.get("synthetic") is False for e in events if e.get("type") in {"honey_triggered", "banner_served"}))

        situation = client.get("/api/siqqis/firewall/situation")
        self.assertEqual(situation.status_code, 200)
        payload = situation.json()
        sa = payload["stranger_attempts"]
        self.assertEqual(sa["honey_triggered"], 4)
        self.assertEqual(sa["honey_triggered_24h"], 4)
        self.assertEqual(sa["by_type"], {"banner_served": 1, "honey_triggered": 3})
        self.assertEqual(len(sa["recent_events"]), 4)
        self.assertTrue(sa["latest_event_ts"])
        self.assertEqual(sa["data_quality"], "ok")
        caps = payload["capabilities"]
        for name in ("honeytrap", "semantic_guard", "deception"):
            self.assertTrue(caps[name]["effective_enabled"], (name, caps[name]))
            self.assertTrue(caps[name]["mounted"])
            self.assertTrue(caps[name]["running"])
        self.assertFalse(caps["immune_learner"]["effective_enabled"])
        checks = {c["id"]: c for c in payload["control"]["checks"]}
        self.assertTrue(checks["runtime_mount"]["ok"], checks["runtime_mount"])
        self.assertIn("honeytrap", checks["runtime_mount"]["detail"])
        self.assertEqual(self.seed.read_bytes(), self.seed_bytes)

    def test_semantic_gate_and_kill_switches_take_effect_immediately(self):
        app, state = self._make_app()
        client = TestClient(app)

        rc, _ = arsenal_toggle.apply_set_weapon("honeytrap", True, i_am_king=True, source="api")
        self.assertEqual(rc, 0)
        r = client.post("/api/honey/free-login", json={"username": "u"})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("note", r.json()["_meta"])
        self.assertIsNone(r.headers.get("x-siqqis_core-promptbomb-probe"))
        self.assertEqual(client.get("/.env").status_code, 404)

        rc, _ = arsenal_toggle.apply_set_weapon("semantic_guard", True, i_am_king=True, source="api")
        self.assertEqual(rc, 0)
        r = client.post("/api/honey/free-login", json={"username": "u"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("HONEY_TRAP_2026_04", r.json()["_meta"]["note"])
        self.assertEqual(r.headers.get("x-siqqis_core-promptbomb-probe"), "header-only-v1")

        rc, _ = arsenal_toggle.apply_set_weapon("deception", True, i_am_king=True, source="api")
        self.assertEqual(rc, 0)
        self.assertEqual(client.get("/.env").status_code, 200)

        # master_off.signal 热熄灯（不改配置）
        arsenal_toggle.set_master_signal(True)
        before = self._event_count()
        self.assertEqual(client.post("/api/honey/free-login", json={"username": "u"}).status_code, 404)
        self.assertEqual(client.get("/.env").status_code, 404)
        self.assertEqual(self._event_count(), before)
        arsenal_toggle.set_master_signal(False)
        self.assertEqual(client.post("/api/honey/free-login", json={"username": "u"}).status_code, 200)
        self.assertEqual(client.get("/.env").status_code, 200)

        # 环境总闸热熄灯
        with mock.patch.dict(os.environ, {"SIQQIS_HONEY_TRAPS": "off"}):
            self.assertEqual(client.post("/api/honey/free-login", json={"username": "u"}).status_code, 404)
            self.assertEqual(client.get("/.env").status_code, 404)
        self.assertEqual(client.post("/api/honey/free-login", json={"username": "u"}).status_code, 200)

        # 拆除立即生效（无需重启）
        rc, _, _ = arsenal_toggle.apply_teardown(source="api")
        self.assertEqual(rc, 0)
        self.assertEqual(client.post("/api/honey/free-login", json={"username": "u"}).status_code, 404)
        self.assertEqual(client.get("/.env").status_code, 404)

    def test_runtime_config_persists_across_app_rebuild(self):
        app, state = self._make_app()
        client = TestClient(app)
        rc, message, _ = arsenal_toggle.apply_deploy_full(
            i_am_king=True, i_am_king_full=True, source="api",
        )
        self.assertEqual(rc, 0, message)
        self.assertEqual(client.get("/.env").status_code, 200)
        self.assertEqual(client.post("/api/honey/free-login", json={"username": "u"}).status_code, 200)

        app2, state2 = self._make_app()
        client2 = TestClient(app2)
        self.assertEqual(client2.post("/api/honey/free-login", json={"username": "u"}).status_code, 200)
        self.assertEqual(client2.get("/.env").status_code, 200)
        self.assertTrue(state2["deception"]["mounted"])
        self.assertEqual(self.seed.read_bytes(), self.seed_bytes)
        self.assertEqual(self.runtime.is_file(), True)


if __name__ == "__main__":
    unittest.main()
