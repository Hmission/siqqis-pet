"""Organ manifest schema and route declaration contract."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "design" / "organ_manifest.json"


class OrganManifestTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_schema_and_unique_organs(self):
        self.assertEqual(self.data["schema"], "siqqis.organ_manifest.v1")
        ids = [organ["id"] for organ in self.data["organs"]]
        self.assertEqual(len(ids), len(set(ids)))
        legend = set(self.data["status_legend"])
        for organ in self.data["organs"]:
            self.assertIn(organ["status"], legend, organ["id"])

    def test_api_routes_are_unique(self):
        routes = self.data["api_routes"]
        self.assertEqual(len(routes), len(set(routes)))

    def test_organ_routes_are_declared_in_api_routes(self):
        declared = set(self.data["api_routes"])
        for organ in self.data["organs"]:
            for route in organ.get("routes", []):
                self.assertIn(route, declared, f"{organ['id']} -> {route}")

    def test_workbench_organ_registered(self):
        ids = {organ["id"] for organ in self.data["organs"]}
        self.assertIn("chat.workbench", ids)
        organ = next(o for o in self.data["organs"] if o["id"] == "chat.workbench")
        for route in (
            "/api/siqqis/chat/sessions",
            "/api/siqqis/chat/sessions/{session_id}",
            "/api/siqqis/chat/sessions/{session_id}/messages",
            "/api/siqqis/chat/sessions/{session_id}/runs",
            "/api/siqqis/chat/sessions/{session_id}/todos",
            "/api/siqqis/chat/sessions/{session_id}/compact",
            "/api/siqqis/chat/sessions/{session_id}/close",
            "/api/siqqis/chat/sessions/{session_id}/stop",
            "/api/siqqis/chat/approvals/{approval_id}/decide",
        ):
            self.assertIn(route, organ["routes"])

    def test_core_routes_bidirectional_with_runtime(self):
        engine = ROOT / "engine"
        code = (
            "import json, sys\n"
            f"sys.path.insert(0, {str(engine)!r})\n"
            f"sys.path.insert(0, {str(engine / 'siqqis_core' / 'src')!r})\n"
            "from siqqis_core.api.serve import create_standalone_app\n"
            "app = create_standalone_app(profile='siqqis-core')\n"
            "print(json.dumps(sorted({str(getattr(r, 'path', '')) for r in app.routes})))\n"
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1200:])
        runtime = set(json.loads(r.stdout.strip().splitlines()[-1]))
        declared = set(self.data.get("core_routes") or [])
        self.assertEqual(len(declared), len(self.data.get("core_routes") or []), "core_routes must be unique")
        self.assertEqual(declared, runtime, f"missing={sorted(runtime-declared)} extra={sorted(declared-runtime)}")
        self.assertEqual(len(declared), 47)

    def test_starmap_query_summary_runs_from_manifest(self):
        script = ROOT / "engine" / "scripts" / "governance" / "starmap_query.py"
        r = subprocess.run([sys.executable, str(script), "summary"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1200:])
        self.assertIn("nodes=", r.stdout)
        self.assertIn("organ:chat.workbench", r.stdout)


if __name__ == "__main__":
    unittest.main()