"""KG SSOT 陈旧检测：六份 793 SSOT 文档超 30 天未更新即报告。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAY = 86400
MAX_AGE_DAYS = 30

SSOT_FILES = [
    "docs/platform/793_ONION_KG_ENGINE_SSOT.md",
    "docs/platform/793_KG_COMPONENT_REGISTRY_SSOT.md",
    "docs/platform/793_KG_BACKEND_CONTRACT_SSOT.md",
    "docs/platform/793_KG_EXECUTION_CHAINS_SSOT.md",
    "docs/platform/793_KG_CANVAS_UI_SSOT.md",
    "docs/platform/793_KG_TEST_GATE_SSOT.md",
]

HISTORICAL_AUTHORITY_FILES = [
    "docs/platform/WENPU_PANORAMA_CUBE_DESIGN_20260501.md",
    "docs/platform/KG_SETTINGS_WORKBENCH_L3_DESIGN.md",
    "docs/sop/KG_VIEW_SOP.md",
    "docs/platform/UI_DESIGN_QUICK_COLLAB.md",
    "docs/platform/KG_NINE_CAN_ONION_GRAPH_PLAN_20260503.md",
    "docs/platform/KG_ORBIT_SHELL_RING_LAYOUT_PLAN_20260503.md",
]


def build_report() -> dict:
    now = time.time()
    stale_items: list[dict] = []
    missing_items: list[dict] = []
    authority_missing: list[str] = []
    for rel in SSOT_FILES:
        path = ROOT / rel
        if not path.exists():
            missing_items.append({"file": rel, "reason": "missing"})
            continue
        age_days = (now - path.stat().st_mtime) / DAY
        if age_days > MAX_AGE_DAYS:
            stale_items.append({"file": rel, "age_days": round(age_days, 1), "max_age_days": MAX_AGE_DAYS})
    for rel in HISTORICAL_AUTHORITY_FILES:
        path = ROOT / rel
        if not path.exists():
            missing_items.append({"file": rel, "reason": "missing"})
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        if "Authority Note" not in content:
            authority_missing.append(rel)
    ok = not stale_items and not missing_items and not authority_missing
    return {
        "schema": "kg_ssot_stale_report.v1",
        "ok": ok,
        "max_age_days": MAX_AGE_DAYS,
        "stale_items": stale_items,
        "missing_items": missing_items,
        "authority_note_missing": authority_missing,
        "writes": False,
    }


def main() -> int:
    report = build_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
