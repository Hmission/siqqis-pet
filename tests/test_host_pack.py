"""Host gate pack contract: AGENTS.md, engine/.qoder (agents/hooks/skills/rules), wiring."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
PACK = ENGINE / ".qoder"
INSTALL_HOOK = ROOT / "scripts" / "hooks" / "install_hook.py"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))


class HostPackContractTests(unittest.TestCase):
    def test_agents_contract_present(self):
        root_md = ROOT / "AGENTS.md"
        engine_md = ENGINE / "AGENTS.md"
        self.assertTrue(root_md.is_file())
        self.assertTrue(engine_md.is_file())
        text = root_md.read_text(encoding="utf-8")
        self.assertIn("agent_router.py gate", text)
        self.assertIn("engine/.qoder/", text)

    def test_agent_definitions_cover_registry(self):
        from scripts.agent.agent_router_registry import AGENT_REGISTRY

        self.assertGreaterEqual(len(AGENT_REGISTRY), 30)
        for required in ("can", "yu-yan"):
            self.assertIn(required, AGENT_REGISTRY)
        agents_dir = PACK / "agents"
        md_files = sorted(agents_dir.glob("*.md"))
        self.assertEqual(len(md_files), len(AGENT_REGISTRY))
        for aid, entry in AGENT_REGISTRY.items():
            md = agents_dir / f"{aid}.md"
            self.assertTrue(md.is_file(), f"missing agent md: {aid}")
            head = md.read_text(encoding="utf-8")[:400]
            self.assertIn(f"name: {aid}", head)
            skill_path = entry.get("skill_path")
            if skill_path:
                self.assertTrue(skill_path.startswith(".qoder/skills/"), f"{aid}: {skill_path}")
                self.assertTrue((ENGINE / skill_path).is_file(), f"missing skill for {aid}: {skill_path}")

    def test_hook_wiring_references_existing_scripts(self):
        settings = json.loads((PACK / "settings.json").read_text(encoding="utf-8"))
        hooks = settings.get("hooks") or {}
        self.assertTrue(hooks)
        refs: set[str] = set()
        for blocks in hooks.values():
            for block in blocks:
                for item in block.get("hooks") or []:
                    cmd = str(item.get("command", ""))
                    self.assertTrue(cmd.startswith("python .qoder/hooks/"), cmd)
                    refs.update(re.findall(r"\.qoder/hooks/([A-Za-z0-9_\-]+\.py)", cmd))
                    if "_qoder_batch.py" in cmd:
                        tail = cmd.split("--budget", 1)[-1].split()[1:]
                        refs.update(t for t in tail if t.endswith(".py"))
        for name in refs:
            self.assertTrue((PACK / "hooks" / name).is_file(), f"missing hook script: {name}")
        for must in ("gate-guard.py", "mind-bootstrap-guard.py", "host_session_anchor.py", "zero-shot-inject.py"):
            self.assertIn(must, refs)
        for must_file in ("_qoder_batch.py", "_guard_runner.py", "_dsh_runner.py", "hooks_label_map.json"):
            self.assertTrue((PACK / "hooks" / must_file).is_file(), must_file)

    def test_skills_and_core_rules_shipped(self):
        from scripts.agent.agent_router_registry import AGENT_REGISTRY

        skills = PACK / "skills"
        for aid in AGENT_REGISTRY:
            self.assertTrue((skills / aid / "SKILL.md").is_file(), f"missing skill md: {aid}")
        rules = PACK / "rules"
        for name in (
            "l1-constitution.md",
            "governance-core.md",
            "meta-rule-core.md",
            "persona.md",
            "startup-continuity-bootstrap.md",
            "task-acceptance-gate.md",
            "state-sovereignty.md",
        ):
            self.assertTrue((rules / name).is_file(), f"missing rule: {name}")

    def test_payload_and_audit_allow_engine_host_pack(self):
        import audit_payload
        import payload_scope

        self.assertTrue(payload_scope.allowed(Path("engine/.qoder/hooks/gate-guard.py")))
        self.assertTrue(payload_scope.allowed(Path("AGENTS.md")))
        self.assertFalse(payload_scope.allowed(Path(".qoder/settings.json")))
        self.assertFalse(payload_scope.allowed(Path("some/.qoder/x")))
        self.assertFalse(payload_scope.allowed(Path("engine/agent-transcripts/t1/t1.jsonl")))
        self.assertFalse(payload_scope.allowed(Path("engine/data/chat/chat.db")))
        self.assertEqual(audit_payload.scan_paths(Path("engine/.qoder/hooks/gate-guard.py")), [])
        self.assertTrue(audit_payload.scan_paths(Path(".qoder/settings.json")))

    def test_pack_has_no_personal_residue_or_broken_links(self):
        import scan_purity

        bad_markers = re.compile(
            r"(?i)90897|bugshangxue|siqqis_manju|onetake|bqrender|10\.0\.11\.250|39\.96\.187\.73"
        )
        files = [p for p in PACK.rglob("*") if p.is_file()]
        files.append(ENGINE / "scripts" / "agent" / "agent_router_registry.py")
        for p in files:
            text = p.read_text(encoding="utf-8", errors="ignore")
            self.assertIsNone(bad_markers.search(text), f"personal residue in {p}")
            self.assertIsNone(scan_purity.CREDENTIAL_URI_RE.search(text), f"credential URL in {p}")
        link_rx = re.compile(r"\[([^\]]+)\]\(((?:\.\./)+[^)\s]+)\)")
        for md in PACK.rglob("*.md"):
            text = md.read_text(encoding="utf-8", errors="ignore")
            for _label, target in link_rx.findall(text):
                resolved = (md.parent / target.split("#")[0]).resolve()
                self.assertTrue(resolved.exists(), f"broken relative link in {md}: {target}")

    def test_root_host_pack_sync_and_mcp_generation(self):
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "engine" / ".qoder", root / "engine" / ".qoder")
            (root / "engine" / "config").mkdir(parents=True)
            shutil.copy2(ROOT / "engine" / "config" / "mcp_ssot.json", root / "engine" / "config" / "mcp_ssot.json")
            (root / "engine" / "scripts" / "config").mkdir(parents=True)
            shutil.copy2(ROOT / "engine" / "scripts" / "config" / "mcp_ssot_sync.py", root / "engine" / "scripts" / "config" / "mcp_ssot_sync.py")
            sync = ROOT / "scripts" / "hooks" / "sync_root_host_pack.py"

            dry = subprocess.run([sys.executable, str(sync), "--root", str(root), "--dry-run", "--json"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertFalse((root / ".qoder").exists())

            real = subprocess.run([sys.executable, str(sync), "--root", str(root), "--json"],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(real.returncode, 0, real.stdout + real.stderr)
            data = json.loads(real.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["hooks"], 17)
            self.assertEqual(len(list((root / ".qoder" / "agents").glob("*.md"))), 30)
            self.assertEqual(len(list((root / ".qoder" / "commands").glob("*.md"))), 5)
            settings = json.loads((root / ".qoder" / "settings.json").read_text(encoding="utf-8"))
            first_cmd = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            self.assertIn("python engine/.qoder/hooks/", first_cmd)
            mcp = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(len(mcp["mcpServers"]), 18)
            self.assertTrue((root / ".qoder" / "mcp.json").is_file())

            check = subprocess.run(
                [sys.executable, str(root / "engine" / "scripts" / "config" / "mcp_ssot_sync.py"), "check", "--root", str(root), "--json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_install_hook_guards_apply_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.json"
            env = dict(os.environ)
            env["SIQQIS_ACTIVITY_ROOT"] = str(Path(tmp) / "activity")
            first = subprocess.run(
                [sys.executable, str(INSTALL_HOOK), "--host", "qoder", "--guards",
                 "--settings", str(settings), "--json"],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120, env=env,
            )
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            report = json.loads(first.stdout)
            self.assertTrue(report["ok"])
            expected = sum(
                len(b.get("hooks") or [])
                for blocks in json.loads((PACK / "settings.json").read_text(encoding="utf-8"))["hooks"].values()
                for b in blocks
            )
            self.assertEqual(report["guards"]["added"], expected)
            self.assertIn("gate-guard.py", report["guards"]["wired"])

            second = subprocess.run(
                [sys.executable, str(INSTALL_HOOK), "--host", "qoder", "--guards",
                 "--settings", str(settings), "--json"],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120, env=env,
            )
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertEqual(json.loads(second.stdout)["guards"]["added"], 0)
            self.assertEqual(json.loads(second.stdout)["guards"]["skipped"], expected)
            written = json.loads(settings.read_text(encoding="utf-8"))
            self.assertIn("PreToolUse", written["hooks"])
            all_cmds = [
                h["command"]
                for event in written["hooks"].values()
                for b in event
                for h in b.get("hooks") or []
            ]
            self.assertTrue(any("gate-guard.py" in c for c in all_cmds))
            self.assertTrue(all(PACK.as_posix() in c or str(PACK) in c or "pet_activity_hook" in c for c in all_cmds))

            rejected = subprocess.run(
                [sys.executable, str(INSTALL_HOOK), "--host", "dsh", "--guards",
                 "--settings", str(settings), "--json"],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120, env=env,
            )
            self.assertEqual(rejected.returncode, 2)


if __name__ == "__main__":
    unittest.main()
