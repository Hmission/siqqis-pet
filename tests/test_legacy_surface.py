"""0.6.5: legacy 8888/8099 surface cleanup + host support declaration."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LegacySurfaceTests(unittest.TestCase):
    def test_plugin_service_port_and_host_support(self):
        manifest = json.loads((ROOT / "siqqis.plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("service_port"), 8899)
        self.assertEqual(manifest.get("core_port"), 8899)
        support = manifest.get("host_support") or {}
        self.assertTrue(str(support.get("qoder", "")).startswith("full"))
        self.assertIn("activity_hook_only", support.get("dsh", ""))
        self.assertIn("payload_only", support.get("cursor", ""))
        self.assertIn("payload_only", support.get("generic", ""))

    def test_docs_state_pet_is_primary_and_8888_not_required(self):
        core = (ROOT / "docs" / "design" / "CORE_RUNTIME.md").read_text(encoding="utf-8")
        self.assertIn("桌宠是唯一主界面", core)
        self.assertIn("非桌宠必需", core)
        self.assertIn("legacy", core)
        cap = (ROOT / "docs" / "design" / "CAPABILITY_MATRIX.md").read_text(encoding="utf-8")
        self.assertIn("0.6.5", cap)
        self.assertIn("retired", cap)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("桌宠不需要 8888", readme)
        self.assertIn("host_support", (ROOT / "siqqis.plugin.json").read_text(encoding="utf-8"))

    def test_run_scripts_marked_legacy_and_port_consistent(self):
        for rel in (
            "engine/run.bat", "engine/run.sh",
            "engine/run-siqqis_core-admin.bat", "engine/run-siqqis_core-admin.sh",
            "engine/run-king-console.bat", "engine/run-king-console.sh",
            "engine/run-king-daemon.bat", "engine/run-king-daemon.sh",
            "engine/smoke-king-console.bat", "engine/smoke-king-console.sh",
            "engine/stop.bat", "engine/stop.sh",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8", errors="ignore")
            self.assertIn("[LEGACY]", text[:600], rel)
        admin_sh = (ROOT / "engine" / "run-siqqis_core-admin.sh").read_text(encoding="utf-8")
        self.assertIn("8888", admin_sh)
        self.assertNotIn("8100", admin_sh)
        launch = (ROOT / "launch.py").read_text(encoding="utf-8")
        self.assertIn("legacy", launch)
        self.assertIn("桌宠是唯一主界面", launch)

    def test_adapters_pet_first_no_8888_url(self):
        for rel in ("adapters/qoder.md", "adapters/cursor.md", "adapters/generic.md", "adapters/README.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("http://127.0.0.1:8888", text, rel)
            self.assertIn("桌宠", text, rel)
        cursor = (ROOT / "adapters" / "cursor.md").read_text(encoding="utf-8")
        self.assertIn("不提供", cursor)

    def test_hook_contract_host_matrix_narrowed(self):
        text = (ROOT / "docs" / "ai" / "HOOK_INSTALL_CONTRACT.md").read_text(encoding="utf-8")
        self.assertIn("DSH", text)
        self.assertIn("Cursor", text)
        self.assertIn("仅活动 hook", text)


if __name__ == "__main__":
    unittest.main()
