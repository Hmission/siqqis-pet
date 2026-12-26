"""连仓脉动巡逻 + 项目视图 + 调度接线：实测 git 探测、诚实缺省、路由数据形状。"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DEFAULT_REGISTRY = ENGINE / "config" / "repo_registry.json"


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, str(ENGINE / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


repo_link = _load("repo_link_pulse_under_test", "scripts/governance/repo_link.py")
repo_pulse = _load("repo_pulse_under_test", "scripts/governance/repo_pulse.py")

from siqqis_core.services.siqqis import core_scheduler  # noqa: E402
from siqqis_core.services.siqqis import projects_body  # noqa: E402


def _git(cwd: Path, *args: str):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(cwd), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )


def _init_repo(path: Path, *, commit: bool = True) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(path), capture_output=True, timeout=30)
    if commit:
        (path / "README.md").write_text("hello\n", encoding="utf-8")
        _git(path, "add", "README.md")
        r = _git(path, "commit", "-qm", "init")
        assert r.returncode == 0, r.stderr
    return path


class RepoPulseTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.registry = self.tmp / "repo_registry.json"
        self.registry.write_text(DEFAULT_REGISTRY.read_text(encoding="utf-8"), encoding="utf-8")
        self.out = self.tmp / "repo_pulse.json"
        self.repo_a = _init_repo(self.tmp / "proj-a")
        self.non_git = self.tmp / "plain-dir"
        self.non_git.mkdir()
        self.empty_repo = _init_repo(self.tmp / "empty-repo", commit=False)

    def tearDown(self):
        self._tmp.cleanup()

    def _add(self, path: Path, rid: str, **kw):
        return repo_link.add_repo(self.registry, path, repo_id=rid, **kw)

    def test_pulse_probes_git_and_reports_states_honestly(self):
        self._add(self.repo_a, "proj-a")
        self._add(self.non_git, "plain", kind="resource", tier="passive")
        self._add(self.empty_repo, "empty-repo")
        data = json.loads(self.registry.read_text(encoding="utf-8"))
        data["repos"].append({
            "id": "ghost", "name": "ghost", "path": str(self.tmp / "does-not-exist").replace("\\", "/"),
            "role": "limb", "kind": "agent_light", "tier": "light", "lifecycle": "active",
        })
        self.registry.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        doc = repo_pulse.pulse(self.registry, self.out, write=True)
        self.assertEqual(doc["schema"], "siqqis.repo_pulse.v1")
        self.assertTrue(doc["registry_ok"])
        by_id = {r["id"]: r for r in doc["repos"]}
        self.assertEqual(by_id["proj-a"]["state"], "ok")
        self.assertTrue(by_id["proj-a"]["head"])
        self.assertEqual(by_id["proj-a"]["dirty_count"], 0)
        self.assertEqual(by_id["plain"]["state"], "not_git")
        self.assertEqual(by_id["empty-repo"]["state"], "empty_repo")
        self.assertEqual(by_id["ghost"]["state"], "unreachable")
        self.assertEqual(by_id["ghost"]["reason"], "path_not_found")
        mother_id = doc["mother_repo_id"]
        self.assertEqual(by_id[mother_id]["role"], "mother")
        self.assertEqual(by_id[mother_id]["state"], "ok")
        s = doc["summary"]
        self.assertEqual(s["total"], 5)
        self.assertEqual(s["limbs"], 4)
        self.assertEqual(s["ok"], 2)          # mother + proj-a
        self.assertEqual(s["not_git"], 1)
        self.assertEqual(s["unreachable"], 1)
        self.assertEqual(s["empty_repo"], 1)
        self.assertTrue(self.out.is_file())

        # tracked file modification -> dirty detected on next pulse
        (self.repo_a / "README.md").write_text("changed\n", encoding="utf-8")
        doc2 = repo_pulse.pulse(self.registry, self.out, write=True)
        by_id2 = {r["id"]: r for r in doc2["repos"]}
        self.assertEqual(by_id2["proj-a"]["dirty_count"], 1)
        expected_dirty = sum(1 for r in doc2["repos"] if isinstance(r.get("dirty_count"), int) and r.get("dirty_count") > 0)
        self.assertEqual(doc2["summary"]["dirty"], expected_dirty)
        self.assertGreaterEqual(doc2["summary"]["dirty"], 1)

    def test_missing_registry_is_honest_and_cli_exit_code(self):
        missing = self.tmp / "nope.json"
        doc = repo_pulse.pulse(missing, self.out, write=True)
        self.assertFalse(doc["registry_ok"])
        self.assertTrue(doc["registry_error"])
        self.assertEqual(doc["repos"], [])
        self.assertEqual(doc["summary"]["total"], 0)

        r = subprocess.run(
            [sys.executable, str(ENGINE / "scripts" / "governance" / "repo_pulse.py"),
             "--registry", str(missing), "--out", str(self.out), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        self.assertEqual(r.returncode, 2)
        parsed = json.loads(r.stdout)
        self.assertFalse(parsed["registry_ok"])

    def test_projects_view_merges_registry_and_pulse_and_names_missing(self):
        self._add(self.repo_a, "proj-a")
        view0 = projects_body.build_subrepos_view(registry_path=self.registry, pulse_path=self.out)
        self.assertEqual(view0["schema"], "siqqis.subrepos.v1")
        self.assertTrue(view0["ok"])
        self.assertFalse(view0["pulse"]["available"])
        self.assertEqual(view0["pulse"]["error"], "pulse_missing")
        item0 = next(i for i in view0["repos"] if i["id"] == "proj-a")
        self.assertEqual(item0["pulse_state"], "no_pulse")
        self.assertEqual(item0["pulse_error"], "pulse_missing")
        self.assertEqual(view0["counts"]["unpulsed"], 2)  # mother + proj-a

        doc = repo_pulse.pulse(self.registry, self.out, write=True)
        view = projects_body.build_subrepos_view(registry_path=self.registry, pulse_path=self.out)
        self.assertTrue(view["pulse"]["available"])
        self.assertFalse(view["pulse"]["stale"])
        self.assertTrue(view["registry_ok"])
        self.assertEqual(view["pulse"]["summary"], doc["summary"])
        item = next(i for i in view["repos"] if i["id"] == "proj-a")
        self.assertEqual(item["pulse_state"], "ok")
        self.assertTrue(item["head"])
        self.assertIsNotNone(item["dirty_count"])
        self.assertEqual(view["counts"]["total"], 2)
        self.assertEqual(view["counts"]["ok"], 2)

        # stale pulse: probed_at far in the past
        stale = json.loads(self.out.read_text(encoding="utf-8"))
        stale["probed_at"] = "2000-01-01T00:00:00Z"
        self.out.write_text(json.dumps(stale), encoding="utf-8")
        view_stale = projects_body.build_subrepos_view(registry_path=self.registry, pulse_path=self.out)
        self.assertTrue(view_stale["pulse"]["stale"])
        self.assertGreater(view_stale["pulse"]["age_seconds"], 3600)

    def test_core_register_remove_routes(self):
        from fastapi.testclient import TestClient
        from unittest import mock
        from siqqis_core.api.serve import create_standalone_app

        app = create_standalone_app(profile="siqqis-core")
        client = TestClient(app)
        with mock.patch.object(projects_body, "REGISTRY", self.registry), \
             mock.patch.object(projects_body, "PULSE_FILE", self.out):
            r = client.post("/api/siqqis/subrepos/register", json={"path": str(self.repo_a), "id": "api-limb", "name": "API Limb", "kind": "agent_light", "tier": "light"})
            self.assertEqual(r.status_code, 200, r.text)
            view = r.json()
            self.assertEqual(view["schema"], "siqqis.subrepos.v1")
            self.assertEqual((view.get("added") or {}).get("id"), "api-limb")
            self.assertIn("api-limb", [x["id"] for x in view["repos"]])

            dup = client.post("/api/siqqis/subrepos/register", json={"path": str(self.repo_a), "id": "api-limb"})
            self.assertEqual(dup.status_code, 400)
            self.assertEqual(dup.json()["code"], "id_exists")
            missing = client.post("/api/siqqis/subrepos/register", json={"path": str(self.tmp / "nope")})
            self.assertEqual(missing.status_code, 400)
            self.assertEqual(missing.json()["code"], "path_not_found")
            self.assertEqual(client.post("/api/siqqis/subrepos/register", json={}).status_code, 400)

            rm = client.post("/api/siqqis/subrepos/remove", json={"id": "api-limb"})
            self.assertEqual(rm.status_code, 200, rm.text)
            self.assertEqual(rm.json().get("removed"), "api-limb")
            self.assertNotIn("api-limb", [x["id"] for x in rm.json()["repos"]])
            mid = rm.json()["mother_repo_id"]
            self.assertEqual(client.post("/api/siqqis/subrepos/remove", json={"id": mid}).json()["code"], "cannot_remove_mother")
            self.assertEqual(client.post("/api/siqqis/subrepos/remove", json={}).status_code, 400)

    def test_scheduler_runs_repo_pulse_each_cycle(self):
        calls = []

        def fake_runner(cmd, timeout):
            calls.append(cmd)
            joined = " ".join(cmd)
            if "repo_pulse.py" in joined:
                return {"rc": 0, "stdout": json.dumps({"probed_at": "2026-12-26T00:00:00Z", "summary": {"total": 2}}), "stderr": ""}
            if "product_invariants_probe.py" in joined:
                return {"rc": 0, "stdout": json.dumps({"status": "pass", "passed": 8, "failed": 0, "invariants": []}), "stderr": ""}
            return {"rc": 0, "stdout": "{}", "stderr": ""}

        state_path = self.tmp / "scheduler_state.json"
        entry = core_scheduler.run_cycle(runner=fake_runner, state_path=state_path)
        self.assertIsNone(entry["error"])
        self.assertEqual(entry["repo_pulse"]["rc"], 0)
        self.assertEqual(entry["repo_pulse"]["summary"]["total"], 2)
        self.assertIn("PATROL:repo_pulse (连仓脉动)", entry["executed"])
        self.assertTrue(any("repo_pulse.py" in " ".join(c) for c in calls))
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["cycles"], 1)
        self.assertEqual(saved["last_run"]["repo_pulse"]["rc"], 0)


if __name__ == "__main__":
    unittest.main()
