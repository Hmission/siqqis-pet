"""Git hooks: install_git_hooks (core.hooksPath) + git_precommit_gate."""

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
INSTALL_HOOKS = ROOT / "scripts" / "install_git_hooks.py"
GATE = ROOT / "scripts" / "git_precommit_gate.py"


def _load_gate():
    spec = importlib.util.spec_from_file_location("git_precommit_gate_under_test", str(GATE))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class GitHooksTests(unittest.TestCase):
    def _git(self, root: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)

    def test_install_and_uninstall_sets_local_hooks_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._git(root, "init", "-q")
            hook = root / ".githooks" / "pre-commit"
            hook.parent.mkdir(parents=True)
            hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

            dry = subprocess.run([sys.executable, str(INSTALL_HOOKS), "--root", str(root), "--dry-run", "--json"],
                                 capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertEqual(self._git(root, "config", "--local", "--get", "core.hooksPath").returncode, 1)

            inst = subprocess.run([sys.executable, str(INSTALL_HOOKS), "--root", str(root), "--json"],
                                  capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(inst.returncode, 0, inst.stdout + inst.stderr)
            self.assertTrue(json.loads(inst.stdout)["ok"])
            self.assertEqual(self._git(root, "config", "--local", "--get", "core.hooksPath").stdout.strip(), ".githooks")

            un = subprocess.run([sys.executable, str(INSTALL_HOOKS), "--root", str(root), "--uninstall", "--json"],
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(un.returncode, 0, un.stdout + un.stderr)
            self.assertNotEqual(self._git(root, "config", "--local", "--get", "core.hooksPath").returncode, 0)

    def test_install_rejects_non_git_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, str(INSTALL_HOOKS), "--root", tmp, "--json"],
                               capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(r.returncode, 2)

    def test_precommit_gate_version_mismatch_fails_and_clean_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".version").write_text("1.0.0\n", encoding="utf-8")
            (root / "siqqis.plugin.json").write_text('{"version":"1.0.0"}', encoding="utf-8")
            (root / "package.json").write_text('{"version":"1.0.0"}', encoding="utf-8")
            ok = subprocess.run([sys.executable, str(GATE), "--root", str(root), "--json"],
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertTrue(json.loads(ok.stdout)["ok"])

            (root / "package.json").write_text('{"version":"2.0.0"}', encoding="utf-8")
            bad = subprocess.run([sys.executable, str(GATE), "--root", str(root), "--json"],
                                 capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("版本不一致", json.loads(bad.stdout)["errors"][0])

    def test_precommit_gate_protected_patterns_and_escape(self):
        mod = _load_gate()
        self.assertTrue(mod._protected(".env"))
        self.assertTrue(mod._protected("engine/data/runtime/x.json"))
        self.assertTrue(mod._protected("data/foo.db"))
        self.assertTrue(mod._protected("keys/server.pem"))
        self.assertFalse(mod._protected(".env.example"))
        self.assertFalse(mod._protected("engine/.env.development.example"))
        self.assertFalse(mod._protected("docs/readme.md"))

        env = dict(os.environ)
        env["SIQQIS_SKIP_PRECOMMIT_GATE"] = "1"
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, str(GATE), "--root", tmp, "--json"],
                               capture_output=True, text=True, encoding="utf-8", timeout=30, env=env)
            self.assertEqual(r.returncode, 0)
            self.assertTrue(json.loads(r.stdout).get("skipped"))


if __name__ == "__main__":
    unittest.main()
