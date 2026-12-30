"""Installer contract: real payload copy, safe failure, upgrade data preservation."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.py"


class InstallTests(unittest.TestCase):
    def _run(self, target: Path, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(INSTALL), "--host", "generic", "--target", str(target), *extra],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "siqqis"
            result = self._run(target, "--dry-run", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertTrue(data["dry_run"])
            self.assertFalse(target.exists())
            self.assertIn("START_HERE.md", data.get("guided_init_files", []))

    def test_real_install_and_upgrade_preserve_runtime_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "siqqis"
            result = self._run(target, "--no-verify", "--json")
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            data = json.loads(result.stdout)
            self.assertTrue((target / "launch.py").is_file())
            self.assertTrue((target / "ui" / "body.js").is_file())
            self.assertTrue((target / ".siqqis-install.json").is_file())
            self.assertFalse((target / "engine" / "logs").exists())
            # 0.6.3 guided init + host wiring
            for rel in ("START_HERE.md", "ONBOARDING_PROMPTS.md", "ONBOARDING_PROFILE.template.json",
                        "init_session.ps1", "init_session.sh", ".qoder/settings.json", ".mcp.json", ".qoder/mcp.json"):
                self.assertTrue((target / rel).is_file(), rel)
            self.assertEqual(data.get("steps_error"), "")
            self.assertTrue((target / ".qoder" / "agents" / "hei-xiong-jing.md").is_file())
            self.assertEqual(json.loads((target / ".siqqis-install.json").read_text(encoding="utf-8"))["service_port"], 8899)

            probe = target / "engine" / "data" / "user_probe.json"
            probe.write_text('{"keep": true}\n', encoding="utf-8")
            profile = target / "ONBOARDING_PROFILE.json"
            profile.write_text('{"call_user_as":"boss"}\n', encoding="utf-8")
            upgrade = self._run(target, "--no-verify", "--json")
            self.assertEqual(upgrade.returncode, 0, upgrade.stderr + upgrade.stdout)
            self.assertEqual(json.loads(upgrade.stdout)["mode"], "upgrade")
            self.assertEqual(probe.read_text(encoding="utf-8"), '{"keep": true}\n')
            self.assertEqual(profile.read_text(encoding="utf-8"), '{"call_user_as":"boss"}\n')

    def test_refuses_non_siqqis_target_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "occupied"
            target.mkdir()
            (target / "keep.txt").write_text("x", encoding="utf-8")
            result = self._run(target, "--no-verify")
            self.assertEqual(result.returncode, 2)
            self.assertIn("no siqqis receipt", result.stderr)

    def test_generic_requires_target(self):
        result = subprocess.run(
            [sys.executable, str(INSTALL), "--host", "generic", "--no-verify"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()