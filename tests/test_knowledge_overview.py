"""知识/记忆生命周期总览：真实数据聚合 + 缺源诚实降级。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from siqqis_core.services.siqqis import knowledge_overview_body as overview  # noqa: E402


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class KnowledgeOverviewTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.graph = self.tmp / "knowledge_graph.json"
        self.manifest = self.tmp / "knowledge_graph" / "manifest.json"
        self.state = self.tmp / "runtime" / "siqqis_core_scheduler_state.json"
        self.nine = self.tmp / "agent_memory" / "nine_d_memories.json"
        self._patches = [
            mock.patch.object(overview, "GRAPH", self.graph),
            mock.patch.object(overview, "MANIFEST", self.manifest),
            mock.patch.object(overview, "SCHEDULER_STATE", self.state),
            mock.patch.object(overview, "NINE_D_JSON", self.nine),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_overview_aggregates_memory_kg_scheduler_and_nine_d(self):
        now = "2026-12-27T03:00:00Z"
        _write_json(self.graph, {
            "schema": "siqqis.knowledge_graph.v1",
            "stats": {"by_type": {"doc": 1, "code_unit": 1, "module": 1}, "by_relation": {"documents": 1, "belongs_to": 1}},
            "nodes": [
                {"id": "module:m", "type": "module", "label": "m", "module": "core"},
                {"id": "doc:a", "type": "doc", "label": "a", "module": "core"},
                {"id": "code:b", "type": "code_unit", "label": "b", "module": "core"},
            ],
            "edges": [
                {"source": "doc:a", "target": "code:b", "relation": "documents", "confidence_level": "inferred"},
                {"source": "code:b", "target": "module:m", "relation": "belongs_to", "confidence_level": "extracted"},
            ],
        })
        _write_json(self.manifest, {"built_at": now})
        _write_json(self.state, {
            "last_memory_mirror_at": now,
            "last_run": {
                "ts": now,
                "memory_mirror": {"ran": True, "ingest_rc": 0, "files_scanned": 3, "inserted": 2, "updated": 1, "unchanged": 0, "skipped": 0},
                "knowledge_graph": {"rc": 0, "built_at": now, "counts": {"nodes": 3, "edges": 2}},
            },
        })
        _write_json(self.nine, {"memories": [
            {"id": "n1", "dimension": "d1", "category": "c1", "updated_at": now, "sync_status": "pending", "deleted_at": None},
            {"id": "n2", "dimension": "d2", "category": "c1", "updated_at": now, "sync_status": "synced", "deleted_at": None},
            {"id": "n3", "dimension": "d1", "category": "c1", "updated_at": now, "sync_status": "", "deleted_at": "2026-12-26T00:00:00Z"},
        ]})
        stats = {
            "total": 12, "deleted": 3,
            "by_scope": {"user": 8, "project": 4},
            "by_kind": {"note": 10, "preference": 2},
            "by_project": {"alpha": 4},
        }
        with mock.patch.object(overview.memory_bridge, "stats", return_value=stats):
            data = overview.overview_view()
        self.assertTrue(data["ok"])
        self.assertEqual(data["schema"], "siqqis.knowledge_overview.v1")
        mem = data["memory"]
        self.assertTrue(mem["available"])
        self.assertEqual(mem["stats"]["total"], 12)
        self.assertEqual(mem["stats"]["deleted"], 3)
        self.assertEqual(mem["deleted_ratio"], 0.2)
        self.assertEqual(mem["rotation"]["mode"], "soft_delete_only")
        self.assertFalse(mem["rotation"]["auto_archive"])
        self.assertEqual(mem["last_ingest"]["run"]["inserted"], 2)
        self.assertIn(mem["last_ingest"]["freshness"]["state"], {"fresh", "stale"})
        kg = data["knowledge_graph"]
        self.assertTrue(kg["available"])
        self.assertEqual(kg["summary"]["counts"]["nodes"], 3)
        self.assertEqual(kg["confidence"]["usage_policy"], "citable")
        self.assertEqual(kg["confidence"]["total_edges"], 2)
        self.assertEqual(kg["last_build"]["run"]["rc"], 0)
        nine = data["nine_d"]
        self.assertTrue(nine["available"])
        self.assertEqual(nine["total"], 2)
        self.assertEqual(nine["deleted"], 1)
        self.assertEqual(nine["by_dimension"], {"d1": 1, "d2": 1})
        self.assertEqual(nine["pending_sync"], 1)
        self.assertEqual(data["governance"]["kg_policy"], "citable")
        self.assertNotIn("graph_missing", data["governance"]["warnings"])

    def test_overview_missing_sources_are_honest(self):
        with mock.patch.object(overview.memory_bridge, "stats", side_effect=RuntimeError("db_missing")):
            data = overview.overview_view()
        self.assertFalse(data["memory"]["available"])
        self.assertIsNone(data["memory"]["stats"])
        self.assertIsNone(data["memory"]["deleted_ratio"])
        self.assertFalse(data["knowledge_graph"]["available"])
        self.assertEqual(data["knowledge_graph"]["reason"], "graph_missing")
        self.assertEqual(data["knowledge_graph"]["confidence"]["usage_policy"], "unknown")
        self.assertFalse(data["nine_d"]["available"])
        self.assertEqual(data["nine_d"]["reason"], "not_integrated")
        self.assertIn("memory_unavailable", data["governance"]["warnings"])
        self.assertIn("graph_missing", data["governance"]["warnings"])
        self.assertIn("not_integrated", data["governance"]["warnings"])

    def test_overview_marks_candidate_only_confidence(self):
        _write_json(self.graph, {
            "schema": "siqqis.knowledge_graph.v1",
            "nodes": [{"id": "a", "type": "doc"}, {"id": "b", "type": "doc"}],
            "edges": [{"source": "a", "target": "b", "relation": "documents"}],
        })
        with mock.patch.object(overview.memory_bridge, "stats", return_value={"total": 0, "deleted": 0, "by_scope": {}, "by_kind": {}, "by_project": {}}):
            data = overview.overview_view()
        self.assertEqual(data["knowledge_graph"]["confidence"]["usage_policy"], "candidate_only")
        self.assertIn("kg_confidence_candidate_only", data["governance"]["warnings"])


if __name__ == "__main__":
    unittest.main()
