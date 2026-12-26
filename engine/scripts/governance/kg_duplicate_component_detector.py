"""KG 组件注册表重复检测：扫描 793 注册表，找出同组件多名重复登记行。
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "docs" / "platform" / "793_KG_COMPONENT_REGISTRY_SSOT.md"


def _component_tokens(cell: str) -> list[str]:
    tokens = re.findall(r"`([^`]+)`", cell)
    return [token.strip() for token in tokens if token.strip()]


def build_report() -> dict:
    if not REGISTRY.exists():
        return {
            "schema": "kg_duplicate_component_report.v1",
            "ok": False,
            "duplicates": [],
            "error": f"registry_missing:{REGISTRY}",
        }
    text = REGISTRY.read_text(encoding="utf-8", errors="ignore")
    seen: dict[str, list[int]] = defaultdict(list)
    row_index = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("| `"):
            continue
        row_index += 1
        cols = [part.strip() for part in line.strip("|").split("|")]
        if not cols:
            continue
        for token in _component_tokens(cols[0]):
            seen[token].append(row_index)
    duplicates = [{"component": token, "rows": rows} for token, rows in sorted(seen.items()) if len(rows) > 1]
    return {
        "schema": "kg_duplicate_component_report.v1",
        "ok": not duplicates,
        "registry": str(REGISTRY.relative_to(ROOT)),
        "duplicates": duplicates,
        "writes": False,
    }


def main() -> int:
    report = build_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
