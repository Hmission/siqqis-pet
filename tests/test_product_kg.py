"""产品知识图谱：构造成分 + Wenpu/GraphEngine 兼容 + kg_confidence + core 视图 + preflight + 调度。"""

from __future__ import annotations

import json
import sqlite3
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

from scripts.search import build_product_kg, kg_confidence, kg_preflight  # noqa: E402
from scripts.search.knowledge_graph_query import GraphEngine  # noqa: E402
from siqqis_core.api.serve import create_standalone_app  # noqa: E402
from siqqis_core.services.siqqis import core_scheduler, kg_body  # noqa: E402


def _make_fixture(tmp: Path):
    root = tmp / "root"
    (root / "docs" / "design").mkdir(parents=True)
    (root / "docs" / "ui").mkdir(parents=True)
    (root / "engine" / "database" / "bridges").mkdir(parents=True)
    (root / "engine" / "siqqis_core" / "src" / "siqqis_core").mkdir(parents=True)
    (root / "engine" / "config").mkdir(parents=True)
    (root / "apps" / "pet").mkdir(parents=True)
    (root / "README.md").write_text("# Demo Project\n\nSee [Design](docs/design/design.md).\nUses memory_bridge.py for storage.\n", encoding="utf-8")
    (root / "docs" / "design" / "design.md").write_text("# 演示设计\n\n引用 [README](../../README.md) 与 memory_bridge.py\n", encoding="utf-8")
    (root / "docs" / "ui" / "c.md").write_text("# 界面契约\n\n界面说明\n", encoding="utf-8")
    (root / "engine" / "database" / "bridges" / "memory_bridge.py").write_text("def add():\n    return 1\n", encoding="utf-8")
    (root / "engine" / "siqqis_core" / "src" / "siqqis_core" / "app.py").write_text(
        "from database.bridges.memory_bridge import add\n\ndef main():\n    return add()\n", encoding="utf-8",
    )
    (root / "apps" / "pet" / "main.js").write_text("const util = require('./util.js');\n", encoding="utf-8")
    (root / "apps" / "pet" / "util.js").write_text("module.exports = {};\n", encoding="utf-8")
    (root / "engine" / "config" / "repo_registry.json").write_text(json.dumps({
        "version": "2.0", "schema": "siqqis_core.repo_registry.v3",
        "authority": {"mother_repo_id": "siqqis_core-mother"},
        "repos": [{"id": "limb-a", "name": "Limb A", "role": "limb", "kind": "agent_light", "tier": "light",
                   "lifecycle": "active", "path": "D:/work/limb-a"}],
    }, ensure_ascii=False), encoding="utf-8")
    mem_db = tmp / "mem.db"
    conn = sqlite3.connect(str(mem_db))
    conn.executescript("""
        CREATE TABLE core_memories (id TEXT PRIMARY KEY, stable_id TEXT UNIQUE, scope TEXT, project_id TEXT, kind TEXT,
            title TEXT, description TEXT, content TEXT, tags TEXT, source TEXT, source_file TEXT, content_hash TEXT,
            created_at TEXT, updated_at TEXT, deleted_at TEXT, metadata TEXT);
        INSERT INTO core_memories VALUES ('m1','stable:1','project','limb-a','fact','项目记忆','','limb-a 使用 pytest',
            '','manual','','h','2026-12-26T00:00:00Z','2026-12-26T00:00:00Z',NULL,'{}');
    """)
    conn.commit(); conn.close()
    return root, mem_db


class ProductKgTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.root, cls.mem_db = _make_fixture(cls.tmp)
        cls.out = cls.tmp / "data"
        cls.res = build_product_kg.build(cls.root, cls.out, include_memory=True, memory_db=cls.mem_db)
        cls.graph = json.loads((cls.out / "knowledge_graph.json").read_text(encoding="utf-8"))
        cls.lite = json.loads((cls.out / "kg_lite.json").read_text(encoding="utf-8"))
        cls.skel = json.loads((cls.out / "kg_skeleton.json").read_text(encoding="utf-8"))
        cls.doc_index = json.loads((cls.out / "doc_index.json").read_text(encoding="utf-8"))
        cls.slice_index = json.loads((cls.out / "kg_slices" / "_index.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_build_outputs_and_counts(self):
        c = self.res["counts"]
        self.assertEqual(c["docs"], 3)
        self.assertEqual(c["code_units"], 4)
        self.assertEqual(c["repos"], 2)
        self.assertEqual(c["memories"], 1)
        self.assertGreaterEqual(c["modules"], 7)
        for rel in ("knowledge_graph.json", "kg_lite.json", "kg_skeleton.json", "doc_index.json",
                    "kg_slices/_index.json", "knowledge_graph/manifest.json"):
            self.assertTrue((self.out / rel).is_file(), rel)
        self.assertEqual(self.graph["schema"], "siqqis.knowledge_graph.v1")
        self.assertEqual(self.lite["schema"], "kg_lite.v1")
        self.assertEqual(self.skel["schema"], "kg_skeleton.v1")
        self.assertLessEqual(len(self.skel["nodes"]), build_product_kg.SKELETON_MAX_NODES)
        self.assertTrue(all("path" in n for n in self.skel["nodes"]))
        self.assertEqual(len(self.doc_index), 3)
        self.assertTrue(all({"doc_id", "title", "path", "module", "type", "status"} <= set(e) for e in self.doc_index))
        self.assertIn("core", self.slice_index)
        self.assertIn("core.json", self.slice_index["core"]["file"])
        self.assertTrue((self.out / "kg_slices" / "core.json").is_file())
        self.assertEqual(self.lite["stats"]["total_nodes"], c["nodes"])
        self.assertEqual(self.lite["stats"]["total_edges"], c["edges"])

    def test_edges_relations(self):
        rel_map = {(e["source"], e["target"], e["relation"]) for e in self.graph["edges"]}
        self.assertIn(("doc:README.md", "doc:docs/design/design.md", "references_doc"), rel_map)
        self.assertIn(("doc:docs/design/design.md", "doc:README.md", "references_doc"), rel_map)
        self.assertIn(("code:engine/siqqis_core/src/siqqis_core/app.py", "code:engine/database/bridges/memory_bridge.py", "imports"), rel_map)
        self.assertIn(("code:apps/pet/main.js", "code:apps/pet/util.js", "imports"), rel_map)
        self.assertIn(("memory:m1", "repo:limb-a", "relates"), rel_map)
        self.assertIn(("doc:README.md", "code:engine/database/bridges/memory_bridge.py", "documents"), rel_map)
        self.assertTrue(all(e.get("confidence_level") in ("extracted", "inferred") for e in self.graph["edges"]))

    def test_wenpu_compatible_and_confidence(self):
        eng = GraphEngine(self.graph)
        found = eng.find_node("memory_bridge")
        self.assertTrue(any("memory_bridge.py" in nid for nid in found))
        prof = kg_confidence.confidence_profile(self.graph["edges"])
        self.assertEqual(prof["usage_policy"], "citable")
        self.assertEqual(prof["coverage"], 1.0)
        self.assertEqual(prof["ambiguous_ratio"], 0.0)
        empty = kg_confidence.confidence_profile([])
        self.assertEqual(empty["usage_policy"], "unknown")

    def test_check_and_manifest(self):
        chk = build_product_kg.check(self.root, self.out)
        self.assertTrue(chk["ok"], chk["problems"])
        self.assertFalse(build_product_kg.check(self.root, self.tmp / "no-data")["ok"])

    def test_kg_views_and_preflight(self):
        graph_path = self.out / "knowledge_graph.json"
        summary = kg_body.summary_view(graph_path=graph_path)
        self.assertTrue(summary["available"])
        self.assertEqual(summary["counts"]["nodes"], self.res["counts"]["nodes"])
        sv = kg_body.search_view("memory_bridge", graph_path=graph_path)
        self.assertGreaterEqual(sv["count"], 1)
        ids = [i["id"] for i in sv["items"]]
        self.assertIn("code:engine/database/bridges/memory_bridge.py", ids)
        repos = kg_body.search_view("", node_type="repo", graph_path=graph_path)
        self.assertEqual(repos["count"], 2)
        missing = kg_body.search_view("x", graph_path=self.tmp / "missing.json")
        self.assertFalse(missing["graph"]["available"])
        self.assertEqual(missing["reason"], "graph_missing")
        nid = "code:engine/database/bridges/memory_bridge.py"
        detail = kg_body.node_detail(nid, graph_path=graph_path)
        self.assertEqual(detail["node"]["id"], nid)
        self.assertGreaterEqual(detail["counts"]["in"], 1)
        self.assertIsNone(kg_body.node_detail("nope", graph_path=graph_path))

        pf = kg_preflight.preflight("memory_bridge", data_dir=self.out)
        self.assertEqual(pf["strategy"], "kg_sufficient")
        self.assertTrue(pf["nodes"])
        self.assertEqual(pf["impact"]["root"], pf["nodes"][0]["id"])
        miss = kg_preflight.preflight("zzzz-unmatched-token", data_dir=self.out)
        self.assertEqual(miss["strategy"], "fallback_grep")
        self.assertTrue(miss["grep_suggestion"])
        nog = kg_preflight.preflight("anything", data_dir=self.tmp / "nodata")
        self.assertFalse(nog["graph"]["available"])
        self.assertEqual(nog["strategy"], "fallback_grep")

    def test_core_api_routes_with_fixture_graph(self):
        from fastapi.testclient import TestClient

        app = create_standalone_app(profile="siqqis-core")
        paths = {str(getattr(rt, "path", "")) for rt in app.routes}
        for p in ("/api/siqqis/kg/summary", "/api/siqqis/kg/search", "/api/siqqis/kg/node", "/api/siqqis/kg/rebuild"):
            self.assertIn(p, paths)
        self.assertEqual(len(paths), 47)
        kg_body.clear_cache()
        with mock.patch.object(kg_body, "GRAPH", self.out / "knowledge_graph.json"), \
             mock.patch.object(kg_body, "DATA_DIR", self.out), \
             mock.patch.object(kg_body, "MANIFEST", self.out / "knowledge_graph" / "manifest.json"):
            client = TestClient(app)
            r = client.get("/api/siqqis/kg/summary")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertTrue(r.json()["available"])
            r = client.get("/api/siqqis/kg/search", params={"q": "memory_bridge"})
            self.assertEqual(r.status_code, 200)
            self.assertGreaterEqual(r.json()["count"], 1)
            r = client.get("/api/siqqis/kg/node", params={"id": "code:engine/database/bridges/memory_bridge.py"})
            self.assertEqual(r.status_code, 200)
            r2 = client.get("/api/siqqis/kg/node", params={"id": "no-such-node"})
            self.assertEqual(r2.status_code, 404)
        kg_body.clear_cache()

    def test_parse_build_summary_handles_pretty_json(self):
        self.assertEqual(kg_body._parse_build_summary('{\n  "counts": {"nodes": 3}\n}\n')["counts"]["nodes"], 3)
        self.assertIsNone(kg_body._parse_build_summary(""))
        self.assertIsNone(kg_body._parse_build_summary("not-json"))

    def test_scheduler_runs_kg_build(self):
        calls = []

        def fake_runner(cmd, timeout):
            calls.append(cmd)
            joined = " ".join(cmd)
            if "build_product_kg.py" in joined:
                return {"rc": 0, "stdout": json.dumps({"built_at": "2026-12-26T00:00:00Z", "counts": {"nodes": 10, "edges": 20}}), "stderr": ""}
            if "product_invariants_probe.py" in joined:
                return {"rc": 0, "stdout": json.dumps({"status": "pass", "passed": 8, "failed": 0, "invariants": []}), "stderr": ""}
            return {"rc": 0, "stdout": "{}", "stderr": ""}

        state_path = self.tmp / "sched_kg_state.json"
        entry = core_scheduler.run_cycle(runner=fake_runner, state_path=state_path)
        self.assertIsNone(entry["error"])
        self.assertEqual(entry["knowledge_graph"]["rc"], 0)
        self.assertEqual(entry["knowledge_graph"]["counts"]["nodes"], 10)
        self.assertIn("PATROL:build_product_kg (知识图谱刷新)", entry["executed"])
        self.assertTrue(any("build_product_kg.py" in " ".join(c) for c in calls))


if __name__ == "__main__":
    unittest.main()
