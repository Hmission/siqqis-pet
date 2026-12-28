"""Core profile contract: explicit router import closure, route set, RSI five phases."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
EXPECTED_CORE_ROUTES = {
    "/healthz",
    "/api/siqqis/observation",
    "/api/siqqis/skyeye",
    "/api/siqqis/vitals",
    "/api/siqqis/firewall/situation",
    "/api/siqqis/evolution/pending",
    "/api/siqqis/evolution/accept/{suggestion_id}",
    "/api/siqqis/evolution/reject/{suggestion_id}",
    "/api/siqqis/chat/stream",
    "/api/siqqis/chat/history",
    "/api/siqqis/chat/sessions",
    "/api/siqqis/chat/sessions/{session_id}",
    "/api/siqqis/chat/sessions/{session_id}/messages",
    "/api/siqqis/chat/sessions/{session_id}/runs",
    "/api/siqqis/chat/sessions/{session_id}/todos",
    "/api/siqqis/chat/sessions/{session_id}/compact",
    "/api/siqqis/chat/sessions/{session_id}/close",
    "/api/siqqis/chat/sessions/{session_id}/stop",
    "/api/siqqis/chat/approvals/{approval_id}/decide",
    "/api/siqqis/outbox",
    "/api/siqqis/outbox/{item_id}/ack",
    "/api/siqqis/outbox/ack-all",
    "/api/siqqis/outbox/ack-batch",
    "/api/siqqis/outbox/restore-batch",
    "/api/siqqis/outbox/stream",
    "/api/siqqis/subrepos",
    "/api/siqqis/subrepos/pulse",
    "/api/siqqis/memory",
    "/api/siqqis/memory/add",
    "/api/siqqis/memory/ingest",
    "/api/siqqis/kg/summary",
    "/api/siqqis/kg/search",
    "/api/siqqis/kg/node",
    "/api/siqqis/kg/rebuild",
    "/api/siqqis/firewall/control/status",
    "/api/siqqis/firewall/control/confirm",
    "/api/siqqis/firewall/control/apply",
    "/api/siqqis/subrepos/register",
    "/api/siqqis/subrepos/remove",
    "/api/siqqis/memory/update",
    "/api/siqqis/memory/delete",
    "/api/honey/free-login",
    "/api/honey/admin/probe",
    "/api/honey/bait",
    "/api/siqqis/knowledge/overview",
    "/api/llm/ask",
    "/api/llm/think-stream",
}
DEV_BODIES = (
    "mind_body", "north_star_body", "blocks_body", "nodes_body", "model_health_body",
    "organization_health_body", "life_chain_body", "dashboard_snapshot",
)


class CoreProfileTests(unittest.TestCase):
    def test_core_router_routes_and_import_closure(self):
        code = (
            "import json, sys\n"
            f"sys.path.insert(0, {str(ENGINE)!r})\n"
            f"sys.path.insert(0, {str(ENGINE / 'siqqis_core' / 'src')!r})\n"
            "from siqqis_core.api.serve import create_standalone_app\n"
            "app = create_standalone_app(profile='siqqis-core')\n"
            "print(json.dumps({\n"
            "  'routes': sorted(str(getattr(r, 'path', '')) for r in app.routes),\n"
            "  'loaded': sorted(m for m in sys.modules if m.startswith('siqqis_core.services.siqqis')),\n"
            "  'full_router': 'siqqis_core.api.siqqis_router' in sys.modules,\n"
            "}))\n"
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1200:])
        data = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(set(data["routes"]), EXPECTED_CORE_ROUTES)
        self.assertFalse(data["full_router"], "full siqqis_router must not be imported by core profile")
        for body in DEV_BODIES:
            self.assertFalse(any(m.endswith("." + body) for m in data["loaded"]), f"dev body loaded: {body}")

    def test_scheduler_has_five_rsi_phases_and_env_controls(self):
        path = ENGINE / "siqqis_core" / "src" / "siqqis_core" / "services" / "siqqis" / "core_scheduler.py"
        src = path.read_text(encoding="utf-8")
        for key in ("evo_step_rc", "triage_rc", "verify_rc", "method_cadence_rc", "intent_rc"):
            self.assertIn(key, src)
        self.assertIn("SIQQIS_CORE_SCHEDULER", src)
        self.assertIn("siqqis_core_scheduler_state.json", src)

    def test_brand_neutrality_contract_and_tables(self):
        contract = (ROOT / "docs" / "BRAND_NEUTRALITY_CONTRACT.md").read_text(encoding="utf-8")
        self.assertIn("/api/siqqis/skyeye", contract)
        self.assertIn("SIQQIS_CORE_URL", contract)
        for table in ("feedback_events", "hourly_agg", "metric_snapshots", "daily_agg"):
            self.assertIn(table, contract)


if __name__ == "__main__":
    unittest.main()
