"""0.6.4 U-03: guardian / self_heal / nightwatch / survival wired into core_scheduler."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from siqqis_core.services.siqqis import core_scheduler  # noqa: E402


class SchedulerWiringTests(unittest.TestCase):
    def _run(self, project_root: Path, state_path: Path, calls: list[str]) -> dict:
        def runner(cmd, timeout):  # noqa: ANN001
            calls.append(" ".join(str(x) for x in cmd))
            return {"rc": 0, "stdout": "{}", "stderr": ""}

        return core_scheduler.run_cycle(runner=runner, state_path=state_path, project_root=project_root)

    def test_due_tasks_run_and_state_records_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = base / "engine"
            (proj / "data" / "king_evolution").mkdir(parents=True)
            (proj / "data" / "king_evolution" / "lineage.jsonl").write_text("{}\n", encoding="utf-8")
            state = base / "scheduler_state.json"
            calls: list[str] = []
            entry = self._run(proj, state, calls)

            self.assertEqual(entry["guardian"], {"ran": True, "rc": 0})
            self.assertEqual(entry["self_heal"], {"ran": True, "rc": 0})
            self.assertEqual(entry["nightwatch"], {"ran": True, "rc": 0})
            self.assertEqual(entry["survival"], {"ran": True, "rc": 0})
            self.assertIn("PATROL:guardian_loop --single-tick (守护心跳)", entry["executed"])
            self.assertIn("PATROL:self_heal medic check (自愈体检)", entry["executed"])
            self.assertIn("PATROL:nightwatch --once --dry-run (守夜观察)", entry["executed"])
            self.assertIn("PATROL:survival snapshot_lineage --digest-only (血缘备份)", entry["executed"])

            joined = "\n".join(calls)
            self.assertIn("guardian_loop.py --single-tick", joined)
            self.assertIn("medic_entry.py check", joined)
            self.assertIn("watchman.py --once --dry-run", joined)
            self.assertIn("snapshot_lineage.py --digest-only", joined)

            doc = json.loads(state.read_text(encoding="utf-8"))
            for key in ("last_guardian_tick_at", "last_self_heal_at", "last_nightwatch_at", "last_survival_snapshot_at"):
                self.assertIn(key, doc)

            second = self._run(proj, state, calls)
            for key in ("guardian", "self_heal", "nightwatch", "survival"):
                self.assertEqual(second[key], {"ran": False, "reason": "not_due"})

    def test_survival_skips_when_lineage_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = base / "engine"
            (proj / "data").mkdir(parents=True)
            state = base / "scheduler_state.json"
            entry = self._run(proj, state, [])
            self.assertEqual(entry["survival"], {"ran": False, "reason": "no_lineage"})
            self.assertNotIn("PATROL:survival snapshot_lineage --digest-only (血缘备份)", entry["executed"])
            doc = json.loads(state.read_text(encoding="utf-8"))
            self.assertIn("last_survival_snapshot_at", doc)


if __name__ == "__main__":
    unittest.main()
