"""Operations CLI: verify / repair / reset-state / smoke-test (0.6.3)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "scripts" / "siqqis_ops.py"
sys.path.insert(0, str(ROOT / "scripts"))
import siqqis_ops  # noqa: E402

FIXTURE_FILES = [
    "launch.py",
    "AGENTS.md",
    "siqqis.plugin.json",
    "package.json",
    "apps/pet/main.js",
    "apps/pet/public/index.html",
    "engine/siqqis_core/src/siqqis_core/api/serve.py",
    "engine/siqqis_core/src/siqqis_core/api/siqqis_core_router.py",
    "engine/scripts/ops/siqqis_core_supervisor.py",
    "engine/scripts/siqqis_core_experience_init.py",
    "engine/config/hook_settings_manifest.json",
    "engine/config/mcp_ssot.json",
    "engine/siqqis_core_manifest/profiles.json",
    "engine/data/agent_profiles.json",
    "engine/.qoder/settings.json",
    "scripts/verify_engine.py",
]


def _run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(OPS), *args, "--root", str(root), "--json"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )


def _make_fixture(tmp: Path) -> Path:
    root = tmp / "inst"
    for rel in FIXTURE_FILES:
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)
    shutil.copytree(ROOT / "engine" / ".qoder" / "hooks", root / "engine" / ".qoder" / "hooks")
    return root


class OpsCliTests(unittest.TestCase):
    def test_verify_ok_on_real_repo_quick(self):
        r = _run(ROOT, "verify", "--quick")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        names = {c["name"] for c in data["checks"]}
        self.assertTrue({"required_files", "json_configs", "host_pack"} <= names)

    def test_verify_fails_on_empty_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(Path(tmp), "verify", "--quick")
            self.assertEqual(r.returncode, 1)
            data = json.loads(r.stdout)
            self.assertFalse(data["ok"])
            self.assertFalse(next(c for c in data["checks"] if c["name"] == "required_files")["ok"])

    def test_repair_creates_missing_runtime_and_start_here_keeps_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fixture(Path(tmp))
            (root / "engine" / "data" / "chat").mkdir(parents=True, exist_ok=True)
            keep = root / "engine" / "data" / "chat" / "chat.db"
            keep.write_text("keep", encoding="utf-8")
            profile = root / "ONBOARDING_PROFILE.json"
            profile.write_text('{"call_user_as":"boss"}\n', encoding="utf-8")
            r = _run(root, "repair")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            data = json.loads(r.stdout)
            self.assertTrue(data["ok"])
            self.assertTrue((root / "START_HERE.md").is_file())
            self.assertTrue((root / "engine" / "logs").is_dir())
            self.assertTrue((root / "engine" / "data" / "runtime").is_dir())
            self.assertEqual(keep.read_text(encoding="utf-8"), "keep")
            self.assertEqual(profile.read_text(encoding="utf-8"), '{"call_user_as":"boss"}\n')

    def test_reset_state_requires_yes_and_preserves_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fixture(Path(tmp))
            rt = root / "engine" / "data" / "runtime"
            rt.mkdir(parents=True, exist_ok=True)
            (rt / "state.json").write_text("{}", encoding="utf-8")
            logs = root / "engine" / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            (logs / "x.log").write_text("log", encoding="utf-8")
            keep_files = {
                root / "engine" / "data" / "model_config.json": "cfg",
                root / "engine" / "data" / "chat" / "chat.db": "chat",
                root / "engine" / "data" / "agent_memory" / "m.db": "mem",
            }
            for p, c in keep_files.items():
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(c, encoding="utf-8")

            no_yes = _run(root, "reset-state", "--dry-run")
            self.assertEqual(no_yes.returncode, 0)
            dry = _run(root, "reset-state")
            self.assertEqual(dry.returncode, 2)
            self.assertTrue((rt / "state.json").is_file())

            wrong = _run(root, "reset-state", "--yes")
            self.assertEqual(wrong.returncode, 0, wrong.stdout + wrong.stderr)
            self.assertEqual(list(rt.iterdir()), [])
            self.assertEqual(list(logs.iterdir()), [])
            for p, c in keep_files.items():
                self.assertEqual(p.read_text(encoding="utf-8"), c)

    def test_smoke_test_on_real_repo(self):
        r = _run(ROOT, "smoke-test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(any(c["name"] == "core_import" and c["ok"] for c in data["checks"]))

    def test_protected_paths_constant_keeps_user_data(self):
        for must in ("engine/data/chat", "engine/data/agent_memory", "engine/data/model_config.json"):
            self.assertIn(must, siqqis_ops.PROTECTED_PATHS)
        for rt in siqqis_ops.RUNTIME_DIRS:
            self.assertFalse(rt.startswith("engine/data/chat") or rt.startswith("engine/data/agent_memory"))


if __name__ == "__main__":
    unittest.main()
