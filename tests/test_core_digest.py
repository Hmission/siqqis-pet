"""core_scheduler 收件箱周期摘要：单发行包核心侧生产者（dedup / 失败诚实 / 测试隔离不写真实 outbox）。"""

from __future__ import annotations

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


def _fake_runner(cmd, timeout):  # noqa: ANN001
    exe = " ".join(str(x) for x in cmd)
    if "product_invariants_probe" in exe:
        return {"rc": 0, "stdout": '{"status":"pass","passed":8,"failed":0,"invariants":[]}', "stderr": ""}
    if "repo_pulse.py" in exe:
        return {"rc": 0, "stdout": '{"probed_at":"2026-12-27T00:00:00Z","summary":{"total":2,"ok":2,"dirty":0,"unreachable":0}}', "stderr": ""}
    if "build_product_kg.py" in exe:
        return {"rc": 0, "stdout": '{"built_at":"2026-12-27T00:00:00Z","counts":{"nodes":12,"edges":18}}', "stderr": ""}
    if "detector.py" in exe:
        return {"rc": 0, "stdout": '{"ts":"2026-12-27T00:00:00Z","verdict":"quiet","data_quality":"ok","suspicious_signal_count":0}', "stderr": ""}
    return {"rc": 0, "stdout": "{}", "stderr": ""}


class CoreDigestTests(unittest.TestCase):
    def test_digest_written_with_dedup_and_metrics(self):
        calls = []

        def writer(**kwargs):
            calls.append(kwargs)
            return "mail_1"

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "scheduler_state.json"
            entry = core_scheduler.run_cycle(runner=_fake_runner, state_path=state_path, outbox_writer=writer)
            self.assertEqual(len(calls), 1)
            call = calls[0]
            self.assertEqual(call["source"], "digest_scheduler")
            self.assertIn("核心周期摘要", call["title"])
            self.assertTrue(call["dedup_key"].startswith("core_digest:"))
            self.assertIn("硬不变量：pass", call["body"])
            self.assertIn("2 仓", call["body"])
            self.assertIn("12 节点 / 18 边", call["body"])
            self.assertEqual(entry["core_digest"], {"emitted": True, "id": "mail_1", "title": call["title"]})
            self.assertIn("PATROL:core_digest (收件箱摘要)", entry["executed"])

    def test_digest_failure_is_honest_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "scheduler_state.json"
            entry = core_scheduler.run_cycle(runner=_fake_runner, state_path=state_path, outbox_writer=lambda **k: None)
            self.assertFalse(entry["core_digest"]["emitted"])
            self.assertNotIn("PATROL:core_digest (收件箱摘要)", entry["executed"])
            self.assertTrue(state_path.is_file())

            def boom(**kwargs):
                raise RuntimeError("disk_full")

            entry2 = core_scheduler.run_cycle(runner=_fake_runner, state_path=state_path, outbox_writer=boom)
            self.assertFalse(entry2["core_digest"]["emitted"])
            self.assertIn("disk_full", entry2["core_digest"]["error"])
            self.assertTrue(state_path.is_file())

    def test_firewall_detector_step_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "scheduler_state.json"
            entry = core_scheduler.run_cycle(runner=_fake_runner, state_path=state_path)
            self.assertEqual(entry["firewall_detector"]["rc"], 0)
            self.assertEqual(entry["firewall_detector"]["verdict"], "quiet")
            self.assertEqual(entry["firewall_detector"]["data_quality"], "ok")
            self.assertIn("PATROL:firewall_detector (防壁检测)", entry["executed"])

    def test_custom_state_path_does_not_touch_real_outbox_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "scheduler_state.json"
            entry = core_scheduler.run_cycle(runner=_fake_runner, state_path=state_path)
            self.assertNotIn("core_digest", entry)


if __name__ == "__main__":
    unittest.main()
