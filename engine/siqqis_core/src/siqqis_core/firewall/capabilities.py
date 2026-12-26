from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class Capability:
    domain: str
    implementation: str


CAPABILITIES = {
    "eggshell": Capability("edge", "scripts/firewall/eggshell/input_sanitizer.py"),
    "detector": Capability("threat_detector", "scripts/firewall/detector.py"),
    "honeytrap": Capability("honeytrap", "scripts/firewall/honey_trap_endpoint.py"),
    "deception": Capability("deception", "scripts/firewall/deception_banner.py"),
    "semantic_guard": Capability("semantic_injection_guard", "scripts/firewall/prompt_bomb_templates.py"),
    "immune_learner": Capability("immune_learning", "scripts/firewall/immune_learner.py"),
    "control_plane": Capability("control_plane", "scripts/firewall/arsenal_toggle.py"),
    "observability": Capability("observability", "siqqis_core/src/siqqis_core/firewall/runtime.py"),
}

LEGACY_SLOTS = {
    "watchtower": "detector",
    "drone_patrol": "detector",
    "kettle_trap": "honeytrap",
    "banner_spoofing": "deception",
    "os_profile_rotation": "deception",
    "version_jitter": "deception",
    "error_response_tempering": "deception",
    "fake_vuln_endpoints": "deception",
    "prompt_bomb": "semantic_guard",
    "indirect_injection_sanitizer": "semantic_guard",
}

RETIRED_SLOTS = frozenset({"spike_strip", "sentry", "minefield", "honey_skills", "skill_allowlist"})


def resolve_slot(name: str) -> str | None:
    if name in CAPABILITIES:
        return name
    if name in RETIRED_SLOTS:
        return None
    return LEGACY_SLOTS.get(name)


def implementation_exists(capability: str, root: Path = ROOT) -> bool:
    spec = CAPABILITIES[capability]
    return (root / spec.implementation).is_file()
