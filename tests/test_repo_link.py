"""母子连仓 CLI（repo_link.py）：登记/列/移除/校验 + 母仓自动种子 + 越界拒绝。"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "engine" / "scripts" / "governance" / "repo_link.py"
DEFAULT_REGISTRY = ROOT / "engine" / "config" / "repo_registry.json"


def _load():
    spec = importlib.util.spec_from_file_location("repo_link_under_test", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RepoLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.registry = self.tmp / "repo_registry.json"
        self.registry.write_text(DEFAULT_REGISTRY.read_text(encoding="utf-8"), encoding="utf-8")
        self.project = self.tmp / "demo-project"
        self.project.mkdir()
        (self.project / "README.md").write_text("demo\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_add_seeds_mother_and_is_idempotent_guarded(self):
        out = self.mod.add_repo(self.registry, self.project, repo_id="demo-project", kind="agent_light", tier="light")
        self.assertTrue(out["ok"])
        self.assertTrue(out["created_mother"])
        self.assertEqual(out["entry"]["role"], "limb")
        self.assertEqual(out["entry"]["id"], "demo-project")
        self.assertEqual(out["entry"]["path"], str(self.project.resolve()).replace("\\", "/"))

        reg = json.loads(self.registry.read_text(encoding="utf-8"))
        mothers = [r for r in reg["repos"] if r["role"] == "mother"]
        self.assertEqual(len(mothers), 1)
        self.assertEqual(mothers[0]["id"], reg["authority"]["mother_repo_id"])
        self.assertEqual(mothers[0]["path"], str(ROOT.resolve()).replace("\\", "/"))

        chk = self.mod.check_registry(self.registry)
        self.assertTrue(chk["ok"], chk["problems"])

        with self.assertRaises(self.mod.RepoLinkError) as ctx:
            self.mod.add_repo(self.registry, self.project, repo_id="demo-project")
        self.assertEqual(ctx.exception.code, "id_exists")

        with self.assertRaises(self.mod.RepoLinkError) as ctx2:
            self.mod.add_repo(self.registry, self.project, repo_id="other-id")
        self.assertEqual(ctx2.exception.code, "path_exists")

    def test_list_and_remove(self):
        self.mod.add_repo(self.registry, self.project, repo_id="demo")
        listed = self.mod.list_repos(self.registry)
        ids = [r["id"] for r in listed["repos"]]
        self.assertIn("demo", ids)
        self.assertEqual(listed["count"], 2)  # mother + limb

        removed = self.mod.remove_repo(self.registry, "demo")
        self.assertTrue(removed["ok"])
        ids2 = [r["id"] for r in self.mod.list_repos(self.registry)["repos"]]
        self.assertNotIn("demo", ids2)

        mid = self.mod.list_repos(self.registry)["mother_repo_id"]
        with self.assertRaises(self.mod.RepoLinkError) as ctx:
            self.mod.remove_repo(self.registry, mid)
        self.assertEqual(ctx.exception.code, "cannot_remove_mother")

    def test_rejects_bad_inputs(self):
        with self.assertRaises(self.mod.RepoLinkError) as ctx:
            self.mod.add_repo(self.registry, self.tmp / "missing")
        self.assertEqual(ctx.exception.code, "path_not_found")

        with self.assertRaises(self.mod.RepoLinkError) as ctx2:
            self.mod.add_repo(self.registry, ROOT, repo_id="self")
        self.assertEqual(ctx2.exception.code, "path_is_mother")

        with self.assertRaises(self.mod.RepoLinkError) as ctx3:
            self.mod.add_repo(self.registry, self.project, kind="mother")
        self.assertEqual(ctx3.exception.code, "kind_invalid")

    def test_encoding_guard_rejects_bom(self):
        self.registry.write_bytes(b"\xef\xbb\xbf" + self.registry.read_bytes())
        with self.assertRaises(self.mod.RepoLinkError) as ctx:
            self.mod.load_registry(self.registry)
        self.assertEqual(ctx.exception.code, "registry_bom")


if __name__ == "__main__":
    unittest.main()
