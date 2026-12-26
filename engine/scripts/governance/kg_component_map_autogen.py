"""KG 组件映射自动生成：解析 793 组件注册表 SSOT 产出 kg_component_map_autogen.json。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "docs" / "platform" / "793_KG_COMPONENT_REGISTRY_SSOT.md"
DEFAULT_OUTPUT = ROOT / "data" / "knowledge_graph" / "kg_component_map_autogen.json"


def _extract_backticks(text: str) -> list[str]:
    return [token.strip() for token in re.findall(r"`([^`]+)`", text) if token.strip()]


def generate_map() -> dict:
    components: list[dict] = []
    if not REGISTRY.exists():
        return {
            "schema": "kg_component_map_autogen.v1",
            "ok": False,
            "error": f"registry_missing:{REGISTRY}",
            "components": [],
        }
    row_index = 0
    for raw in REGISTRY.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line.startswith("| `"):
            continue
        cols = [part.strip() for part in line.strip("|").split("|")]
        if len(cols) < 8:
            continue
        row_index += 1
        components.append(
            {
                "row": row_index,
                "component_cell": cols[0],
                "component_paths": _extract_backticks(cols[0]),
                "owner_role": cols[1],
                "writer_reader": cols[2],
                "contracts": _extract_backticks(cols[3]),
                "tests": _extract_backticks(cols[4]),
                "coverage": cols[5],
                "overlap": cols[6],
                "phase": cols[7],
            }
        )
    return {
        "schema": "kg_component_map_autogen.v1",
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_registry": str(REGISTRY.relative_to(ROOT)),
        "component_count": len(components),
        "components": components,
        "writes": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-generate KG component map from SSOT registry.")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Output json path")
    args = parser.parse_args()
    payload = generate_map()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": bool(payload.get("ok")), "output": str(out.relative_to(ROOT))}, ensure_ascii=False))
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
