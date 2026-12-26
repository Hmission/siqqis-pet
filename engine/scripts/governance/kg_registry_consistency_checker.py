"""KG 组件注册表一致性校验：核对行字段完备与 phase 枚举合法性（active/legacy/candidate/retire）。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "docs" / "platform" / "793_KG_COMPONENT_REGISTRY_SSOT.md"
ALLOWED_PHASE = {"active", "legacy", "candidate", "retire"}


@dataclass
class RegistryRow:
    component: str
    owner: str
    writer_reader: str
    contract: str
    tests: str
    coverage: str
    overlap: str
    phase: str


def _parse_rows(text: str) -> list[RegistryRow]:
    rows: list[RegistryRow] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("| `"):
            continue
        cols = [part.strip() for part in line.strip("|").split("|")]
        if len(cols) < 8:
            continue
        rows.append(
            RegistryRow(
                component=cols[0],
                owner=cols[1],
                writer_reader=cols[2],
                contract=cols[3],
                tests=cols[4],
                coverage=cols[5],
                overlap=cols[6],
                phase=cols[7],
            )
        )
    return rows


def build_report() -> dict:
    if not REGISTRY.exists():
        return {
            "schema": "kg_registry_consistency_report.v1",
            "ok": False,
            "error": f"registry_missing:{REGISTRY}",
            "violations": [{"id": "registry_missing", "severity": "high"}],
        }
    text = REGISTRY.read_text(encoding="utf-8")
    rows = _parse_rows(text)
    violations: list[dict] = []
    for idx, row in enumerate(rows):
        row_id = f"row_{idx + 1}"
        if not row.owner:
            violations.append({"id": "owner_missing", "row": row_id, "component": row.component})
        if "->" not in row.writer_reader:
            violations.append({"id": "writer_reader_contract_missing", "row": row_id, "component": row.component})
        if not row.contract:
            violations.append({"id": "io_contract_missing", "row": row_id, "component": row.component})
        if not row.tests:
            violations.append({"id": "tests_missing", "row": row_id, "component": row.component})
        phase = re.sub(r"[^a-z_]", "", row.phase.lower())
        if phase not in ALLOWED_PHASE:
            violations.append(
                {
                    "id": "phase_invalid",
                    "row": row_id,
                    "component": row.component,
                    "phase": row.phase,
                    "allowed": sorted(ALLOWED_PHASE),
                }
            )
    return {
        "schema": "kg_registry_consistency_report.v1",
        "ok": not violations,
        "registry": str(REGISTRY.relative_to(ROOT)),
        "row_count": len(rows),
        "violations": violations,
        "writes": False,
    }


def main() -> int:
    report = build_report()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
