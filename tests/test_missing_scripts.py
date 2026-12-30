"""0.6.4 U-06/U-07: restored engine scripts + curated rules + commands present and compilable."""

from __future__ import annotations

import py_compile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
PACK = ENGINE / ".qoder"

RESTORED = [
    "siqqis_core/src/siqqis_core/mcp_servers/kg_wenpu_server.py",
    "scripts/search/kg_wenpu/rag_service.py",
    "scripts/search/kg_wenpu/rag_index_refresh.py",
    "scripts/governance/chain_verify.py",
    "scripts/config/mcp_ssot_sync.py",
]

RULES_EXPECTED = [
    "browser-debug.md", "code-hygiene.md", "conflict-resolution.md", "context-staleness-guard.md",
    "d-format-v3-spec.md", "daemon-inbox-protocol.md", "daemon-robustness.md", "debug-recon.md",
    "effect-disposer-discipline.md", "evidence-ceiling.md", "feature-fullstack-checklist.md",
    "first-principle-before-design.md", "git-governance.md", "git-workflow.md",
    "multi-window-git-index-race.md", "meta-cognition.md", "parallel-vs-serial-tool-calls.md",
    "product-philosophy.md", "runtime-smoke-over-import-check.md", "self-awareness.md",
    "self-description.md", "self-honest-reflection.md", "sop-discipline.md", "tdd-discipline.md",
    "thinking-framework-index.md", "value-eye-debug.md", "windows-shell.md", "kg-wenpu-protocol.md",
    "production-ready-gate.md", "perf-web-frontend.md",
]


class MissingScriptsAndRulesTests(unittest.TestCase):
    def test_restored_scripts_exist_and_compile(self):
        for rel in RESTORED:
            path = ENGINE / rel
            self.assertTrue(path.is_file(), f"missing {rel}")
            py_compile.compile(str(path), doraise=True)

    def test_curated_rules_restored(self):
        rules_dir = PACK / "rules"
        for name in RULES_EXPECTED:
            self.assertTrue((rules_dir / name).is_file(), f"missing rule {name}")
        self.assertGreaterEqual(len(list(rules_dir.glob("*.md"))), 40)

    def test_commands_and_sop_docs_present(self):
        self.assertEqual(len(list((PACK / "commands").glob("*.md"))), 5)
        for rel in ("docs/sop/README.md", "docs/sop/STARTUP_OPERATIONS_SOP.md", "docs/sop/GUARDIAN_SELF_HEAL_SOP.md",
                    "docs/QUICK_START.md", "docs/TROUBLESHOOTING.md"):
            self.assertTrue((ROOT / rel).is_file(), rel)


if __name__ == "__main__":
    unittest.main()
