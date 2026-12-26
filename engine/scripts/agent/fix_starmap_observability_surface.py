"""
ADR-0060 批量修复脚本: 为 capability_manifest.json 中
observability_surface 全空的 52 个能力填充最小合规 rationale_if_none。

运行: python scripts/agent/fix_starmap_observability_surface.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / "config" / "capability_manifest.json"
REPORT_PATH = ROOT / "data" / "governance" / "starmap_alignment_report.json"

RATIONALE = (
    "Auto-filled by ADR-0060 batch fix 2026-05-09; "
    "capability not directly exposed on Siqqis panel; "
    "observable via downstream logs/reports or governance scripts. "
    "Pending manual enrichment."
)


def get_drifting_ids() -> set[str]:
    if not REPORT_PATH.exists():
        return set()
    rep = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    drifts = rep.get("drifts", {}).get("capability_not_on_siqqis", [])
    return {d["id"] for d in drifts if isinstance(d, dict) and d.get("id")}


def main() -> int:
    if not MANIFEST_PATH.exists():
        print("ERROR: capability_manifest.json not found", file=sys.stderr)
        return 1

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    drifting = get_drifting_ids()
    print(f"Drifting IDs from report: {len(drifting)}")

    patched = 0
    dims = manifest.get("dimensions") or {}
    for dim_name, block in dims.items():
        if not isinstance(block, dict):
            continue
        caps = block.get("capabilities")
        if not isinstance(caps, list):
            continue
        for cap in caps:
            if not isinstance(cap, dict) or not cap.get("id"):
                continue
            if cap["id"] not in drifting:
                continue

            obs = cap.get("observability_surface")
            if not isinstance(obs, dict):
                obs = {}

            # Fill rationale_if_none if still empty
            rat = str(obs.get("rationale_if_none") or "").strip()
            if not rat or rat.lower() in ("none", ""):
                obs["rationale_if_none"] = RATIONALE
                obs["_auto_filled_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                cap["observability_surface"] = obs
                patched += 1
                print(f"  patched: {cap['id']} (dim={dim_name})")

    if patched == 0:
        print("No patches needed (all already have rationale_if_none).")
        return 0

    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2)
    MANIFEST_PATH.write_text(manifest_text, encoding="utf-8")
    print(f"\nPatched {patched} capabilities. Written to {MANIFEST_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
