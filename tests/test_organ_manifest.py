"""Organ manifest schema and route declaration contract."""

from __future__ import annotations

import json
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


if __name__ == "__main__":
    unittest.main()