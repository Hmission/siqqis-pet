"""Brand-neutrality purity gate: positive/negative control + CLI contract."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN = ROOT / "scan_purity.py"
sys.path.insert(0, str(ROOT))
import scan_purity  # noqa: E402

TOKENS = ["dawang" + "shan", "a" + "ios", "\u5927\u738b\u5c71"]


class PurityGateTests(unittest.TestCase):
    def test_clean_fixture_passes_and_chaos_not_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "clean.md").write_text("硅炁 siqqis 核心 /api/siqqis/outbox\n", encoding="utf-8")
            (root / "chaos.md").write_text("chaos theory is not a brand token\n", encoding="utf-8")
            self.assertEqual(scan_purity.scan(root=root), [])

    def test_forbidden_tokens_are_detected_case_insensitive(self):
        for token in TOKENS + [TOKENS[1].upper(), TOKENS[0].capitalize()]:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "bad.md").write_text(f"leak {token} here\n", encoding="utf-8")
                hits = scan_purity.scan(root=root)
                self.assertTrue(
                    any(h["kind"] == "content" for h in hits),
                    f"token #{TOKENS.index(token.lower()) + 1 if token.lower() in TOKENS else '?'} was not detected",
                )

    def test_forbidden_path_name_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / f"{TOKENS[0]}_notes.md").write_text("clean\n", encoding="utf-8")
            hits = scan_purity.scan(root=root)
            self.assertTrue(any(h["kind"] == "path-name" for h in hits))

    def test_engine_needs_include_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "engine").mkdir()
            (root / "engine" / "x.py").write_text(f"# {TOKENS[1]} inside engine\n", encoding="utf-8")
            self.assertEqual(scan_purity.scan(include_engine=False, root=root), [])
            self.assertTrue(scan_purity.scan(include_engine=True, root=root))

    def test_cli_self_test_and_exit_codes(self):
        rc = subprocess.run([sys.executable, str(SCAN), "--self-test"], capture_output=True, text=True, timeout=60)
        self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bad.txt").write_text(TOKENS[0] + "\n", encoding="utf-8")
            bad = subprocess.run([sys.executable, str(SCAN), "--root", str(root)], capture_output=True, text=True, timeout=60)
            self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
            (root / "bad.txt").write_text("siqqis\n", encoding="utf-8")
            good = subprocess.run([sys.executable, str(SCAN), "--root", str(root)], capture_output=True, text=True, timeout=60)
            self.assertEqual(good.returncode, 0, good.stdout + good.stderr)


if __name__ == "__main__":
    unittest.main()
