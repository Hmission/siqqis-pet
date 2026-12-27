"""跨项目记忆（用户/项目）：bridge 往返 + 导入幂等 + 注入 + core 路由（23 条）契约。"""

from __future__ import annotations

import json
import os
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

from database.bridges import memory_bridge  # noqa: E402
from siqqis_core.api import llm_router  # noqa: E402
from siqqis_core.api.serve import create_standalone_app  # noqa: E402


class MemoryBridgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "memories.db"
        self._env = mock.patch.dict(os.environ, {"SIQQIS_MEMORY_DB": str(self.db)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_add_list_search_delete_stats(self):
        user = memory_bridge.add_memory(
            scope="user", title="回复偏好", content="用户偏好中文简体回复，代码改完要跑测试", kind="preference", tags="语言,测试",
        )
        self.assertEqual(user["scope"], "user")
        self.assertEqual(user["project_id"], "")
        self.assertEqual(user["tags"], ["语言", "测试"])
        self.assertTrue(user["id"].startswith("mem_"))

        proj = memory_bridge.add_memory(
            scope="project", project_id="proj-a", title="proj-a 构建", content="proj-a 用 pytest 跑测试，uv 管依赖", kind="fact",
        )
        self.assertEqual(proj["project_id"], "proj-a")

        # scope isolation
        users = memory_bridge.search_memories("", scope="user")
        self.assertEqual([m["id"] for m in users], [user["id"]])
        projects = memory_bridge.search_memories("", scope="project")
        self.assertEqual([m["id"] for m in projects], [proj["id"]])
        by_proj = memory_bridge.search_memories("", scope="project", project_id="proj-a")
        self.assertEqual(len(by_proj), 1)

        # search: CJK + ASCII (case-insensitive)
        self.assertEqual(memory_bridge.search_memories("中文")[0]["id"], user["id"])
        self.assertEqual(memory_bridge.search_memories("PYTEST")[0]["id"], proj["id"])
        self.assertEqual(memory_bridge.search_memories("完全不存在zzz"), [])

        st = memory_bridge.stats()
        self.assertEqual(st["total"], 2)
        self.assertEqual(st["by_scope"], {"user": 1, "project": 1})
        self.assertEqual(st["by_project"], {"proj-a": 1})

        self.assertTrue(memory_bridge.delete_memory(user["id"]))
        self.assertFalse(memory_bridge.delete_memory("nope"))
        self.assertEqual(memory_bridge.search_memories("中文"), [])
        self.assertIsNotNone(memory_bridge.get_memory(user["id"]))
        self.assertEqual(memory_bridge.stats()["deleted"], 1)
        self.assertTrue(memory_bridge.delete_memory(proj["id"], hard=True))
        self.assertIsNone(memory_bridge.get_memory(proj["id"]))

    def test_validation_and_stable_id_upsert(self):
        with self.assertRaises(ValueError):
            memory_bridge.add_memory(scope="global", content="x")
        with self.assertRaises(ValueError):
            memory_bridge.add_memory(scope="project", content="x")
        with self.assertRaises(ValueError):
            memory_bridge.add_memory(scope="user", content="   ")

        r1 = memory_bridge.upsert_memory(scope="user", content="版本一", title="t", stable_id="stable:1")
        self.assertEqual(r1["action"], "inserted")
        r2 = memory_bridge.upsert_memory(scope="user", content="版本一", title="t", stable_id="stable:1")
        self.assertEqual(r2["action"], "unchanged")
        r3 = memory_bridge.upsert_memory(scope="user", content="版本二", title="t", stable_id="stable:1")
        self.assertEqual(r3["action"], "updated")
        self.assertEqual(r3["entry"]["content"], "版本二")
        self.assertEqual(r1["entry"]["id"], r3["entry"]["id"])

    def test_ingest_markdown_deterministic_and_idempotent(self):
        src = self.tmp / "mem"
        src.mkdir()
        (src / "feedback-demo.md").write_text(
            "---\nname: feedback-demo\ndescription: 演示偏好\nmetadata:\n  type: feedback\n---\n\n**Rule:** 先证据后结论\n",
            encoding="utf-8",
        )
        (src / "plain.md").write_text("# 普通笔记\n\n正文第一版\n", encoding="utf-8")
        (src / "empty.md").write_text("   \n", encoding="utf-8")
        (src / "MEMORY.md").write_text("index should be skipped\n", encoding="utf-8")
        (src / "old.bak.md").write_text("backup should be skipped\n", encoding="utf-8")

        out = memory_bridge.ingest_markdown(scope="user", root=src)
        self.assertTrue(out["ok"])
        self.assertEqual(out["files_scanned"], 3)  # feedback-demo + plain + empty
        self.assertEqual(out["inserted"], 2)
        self.assertEqual(out["skipped"], 1)
        items = {m["source_file"].split("\\")[-1]: m for m in memory_bridge.list_memories(scope="user")}
        self.assertEqual(set(items), {"feedback-demo.md", "plain.md"})
        fm = items["feedback-demo.md"]
        self.assertEqual(fm["kind"], "feedback")
        self.assertEqual(fm["description"], "演示偏好")
        self.assertEqual(fm["title"], "feedback-demo")
        self.assertTrue(fm["stable_id"].startswith("file:user::"))
        self.assertIn("先证据后结论", fm["content"])

        out2 = memory_bridge.ingest_markdown(scope="user", root=src)
        self.assertEqual((out2["inserted"], out2["updated"], out2["unchanged"]), (0, 0, 2))

        (src / "plain.md").write_text("# 普通笔记\n\n正文第二版\n", encoding="utf-8")
        out3 = memory_bridge.ingest_markdown(scope="user", root=src)
        self.assertEqual((out3["inserted"], out3["updated"], out3["unchanged"]), (0, 1, 1))
        plain = next(m for m in memory_bridge.list_memories(scope="user") if m["source_file"].endswith("plain.md"))
        self.assertIn("第二版", plain["content"])

        missing = memory_bridge.ingest_markdown(scope="user", root=self.tmp / "no-such-dir")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "root_not_found")
        need_pid = memory_bridge.ingest_markdown(scope="project", root=src)
        self.assertFalse(need_pid["ok"])
        self.assertEqual(need_pid["error"], "project_id_required")

        proj_out = memory_bridge.ingest_markdown(scope="project", root=src, project_id="proj-a")
        self.assertTrue(proj_out["ok"])
        self.assertEqual(proj_out["inserted"], 2)
        p_items = memory_bridge.list_memories(scope="project", project_id="proj-a")
        self.assertEqual(len(p_items), 2)
        self.assertTrue(all(m["stable_id"].startswith("file:project:proj-a:") for m in p_items))

    def test_host_memory_default_dirs_and_context(self):
        host = self.tmp / "qoder-memory"
        host.mkdir()
        (host / "pref.md").write_text("---\nname: 偏好\nmetadata:\n  type: preference\n---\n喜欢简洁直白的中文回答\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"SIQQIS_HOST_MEMORY_DIRS": str(host)}):
            out = memory_bridge.ingest_markdown(scope="user")
        self.assertTrue(out["ok"])
        self.assertEqual(out["inserted"], 1)
        item = memory_bridge.list_memories(scope="user")[0]
        self.assertTrue(item["stable_id"].startswith("host_memory:qoder-memory:pref"))

        ctx = memory_bridge.build_context("中文回答怎么写")
        self.assertGreaterEqual(ctx["count"], 1)
        self.assertIn("偏好", ctx["text"])
        self.assertEqual(ctx["ids"][0], item["id"])
        empty = memory_bridge.build_context("zzz-no-match-zzz")
        self.assertEqual(empty, {"text": "", "ids": [], "count": 0})

        with mock.patch.dict(os.environ, {"SIQQIS_HOST_MEMORY_DIRS": str(self.tmp / 'nope')}):
            none = memory_bridge.ingest_markdown(scope="user")
        self.assertTrue(none["ok"])
        self.assertEqual(none["files_scanned"], 0)
        self.assertEqual(none.get("note"), "no_host_memory_dirs")

    def test_build_messages_injects_memory_context(self):
        msgs = llm_router.build_messages("问题", None, "相关本地记忆：偏好中文")
        self.assertEqual(msgs[0]["role"], "system")
        self.assertEqual(msgs[1]["role"], "system")
        self.assertIn("偏好中文", msgs[1]["content"])
        self.assertEqual(msgs[-1], {"role": "user", "content": "问题"})
        plain = llm_router.build_messages("问题", None)
        self.assertEqual(len(plain), 2)


class MemoryApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "api_memories.db"
        self._env = mock.patch.dict(os.environ, {"SIQQIS_MEMORY_DB": str(self.db)})
        self._env.start()
        from fastapi.testclient import TestClient

        self.app = create_standalone_app(profile="siqqis-core")
        self.client = TestClient(self.app)

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_memory_routes_and_schema(self):
        paths = {str(getattr(rt, "path", "")) for rt in self.app.routes}
        for p in ("/api/siqqis/memory", "/api/siqqis/memory/add", "/api/siqqis/memory/ingest"):
            self.assertIn(p, paths)
        self.assertEqual(len(paths), 46)

        r = self.client.get("/api/siqqis/memory")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["schema"], "siqqis.memory.v1")
        self.assertEqual(body["count"], 0)

        r = self.client.post("/api/siqqis/memory/add", json={"scope": "project", "project_id": "proj-a", "title": "构建", "content": "项目用 pytest 跑测试", "kind": "fact"})
        self.assertEqual(r.status_code, 200, r.text)
        entry = r.json()["entry"]
        self.assertEqual(entry["project_id"], "proj-a")

        r = self.client.post("/api/siqqis/memory/update", json={"id": entry["id"], "title": "构建（改）", "content": "项目用 pytest + uv 跑测试", "tags": ["构建"]})
        self.assertEqual(r.status_code, 200, r.text)
        upd = r.json()["entry"]
        self.assertEqual(upd["id"], entry["id"])
        self.assertEqual(upd["title"], "构建（改）")
        self.assertEqual(upd["tags"], ["构建"])
        self.assertEqual(self.client.post("/api/siqqis/memory/update", json={"id": "missing-id", "title": "x"}).status_code, 404)
        self.assertEqual(self.client.post("/api/siqqis/memory/update", json={"content": "x"}).status_code, 400)

        r = self.client.get("/api/siqqis/memory", params={"q": "pytest", "scope": "project", "project_id": "proj-a"})
        body = r.json()
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["items"][0]["title"], "构建（改）")

        r = self.client.post("/api/siqqis/memory/delete", json={"id": entry["id"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(self.client.get("/api/siqqis/memory", params={"q": "pytest", "scope": "project"}).json()["count"], 0)
        self.assertEqual(self.client.post("/api/siqqis/memory/delete", json={"id": entry["id"]}).status_code, 404)
        self.assertEqual(body["stats"]["by_project"], {"proj-a": 1})

        self.assertEqual(self.client.get("/api/siqqis/memory", params={"scope": "bogus"}).status_code, 400)
        self.assertEqual(self.client.post("/api/siqqis/memory/add", json={"scope": "project", "content": "x"}).status_code, 400)

        src = self.tmp / "mds"
        src.mkdir()
        (src / "a.md").write_text("# A\n\nmemory file\n", encoding="utf-8")
        r = self.client.post("/api/siqqis/memory/ingest", json={"scope": "user", "root": str(src)})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["inserted"], 1)


class _Dummy:
    pass


if __name__ == "__main__":
    unittest.main()
