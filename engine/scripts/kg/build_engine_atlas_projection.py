#!/usr/bin/env python3
"""从 ENGINE_CODEX_INDEX + SIQQIS_ENGINE_ATLAS_V1 投影 engine_atlas.json + snapshot Markdown。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CODEX = BASE_DIR / "docs" / "platform" / "ENGINE_CODEX_INDEX.md"
ATLAS = BASE_DIR / "docs" / "platform" / "SIQQIS_ENGINE_ATLAS_V1.md"
OUT_JSON = BASE_DIR / "data" / "engine_atlas.json"
OUT_MD = BASE_DIR / "data" / "engine_atlas_snapshot.md"

_MARK_START = "<!-- ENGINE-CODEX:START -->"
_MARK_END = "<!-- ENGINE-CODEX:END -->"

# Mermaid alias → codex_id 映射（从 SIQQIS_ENGINE_ATLAS_V1.md 手动维护）
_MERMAID_ALIAS_MAP = {
    "eng_taiji": "eng-taiji",
    "eng_sched": "eng-scheduler",
    "eng_hrg": "eng-human-review-gate",
    "eng_vid": "eng-video-compositing",
    "eng_nc": "eng-nine-chain",
    "eng_711": "eng-711-maturity",
    "eng_9d": "eng-9d-memory-bus",
    "eng_code": "eng-code-fact-layer",
    "eng_kg": "eng-kg-refresh",
    "eng_dist": "eng-distillation",
    "eng_orr": "eng-orrery-thinking",
    "eng_love": "eng-love",
    "eng_prop": "eng-proprio-pulse",
    "eng_shr": "eng-sharingan",
    "eng_ar": "eng-agent-router-gate",
    "eng_api": "eng-api-dispatcher",
    "eng_gd": "eng-guardian-24h",
    "eng_murong": "eng-murong",
    "eng_fw": "eng-offensive-firewall",
    "eng_egg": "eng-eggshell-defense",
    "eng_shm": "eng-self-heal-medic",
    "eng_lin": "eng-lineage-offspring",
}


def _parse_rows(text: str) -> list[dict]:
    block = text.split(_MARK_START, 1)[1].split(_MARK_END, 1)[0]
    rows = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        if re.match(r"^\|\s*[-:]+", line):
            continue
        cells = [c.strip() for c in line.split("|")]
        cells = [c for c in cells if c]
        if len(cells) < 7:
            continue
        if cells[0].lower() == "engine_codex_id":
            continue
        rows.append(
            {
                "id": cells[0],
                "name_zh": cells[1],
                "name_en": cells[2],
                "plane": cells[3],
                "primary_doc": cells[4],
            }
        )
    return rows


def _parse_mermaid_edges(text: str) -> list[dict]:
    """从 SIQQIS_ENGINE_ATLAS_V1.md 的 Mermaid flowchart 中提取边。"""
    mermaid_block = re.search(r"```mermaid\s*\n(.*?)```", text, re.DOTALL)
    if not mermaid_block:
        return []
    edges = []
    for line in mermaid_block.group(1).splitlines():
        line = line.strip()
        m = re.match(r"(\w+)\s*-->\s*(\w+)", line)
        if not m:
            continue
        src_alias, tgt_alias = m.group(1), m.group(2)
        src = _MERMAID_ALIAS_MAP.get(src_alias)
        tgt = _MERMAID_ALIAS_MAP.get(tgt_alias)
        if src and tgt:
            edges.append({"source": src, "target": tgt})
    return edges


def _codex_version(text: str) -> str:
    m = re.search(r'^version:\s*["\']?([^"\'\n]+)["\']?\s*$', text, re.MULTILINE)
    return m.group(1).strip() if m else "unknown"


def _atlas_version(text: str) -> str:
    m = re.search(r'\*\*版本\*\*：([\d.]+)', text)
    return m.group(1).strip() if m else "unknown"


def build_atlas(codex_text: str | None = None, atlas_text: str | None = None) -> dict:
    codex_text = CODEX.read_text(encoding="utf-8") if codex_text is None else codex_text
    atlas_text = ATLAS.read_text(encoding="utf-8") if atlas_text is None else atlas_text
    engines = _parse_rows(codex_text)
    edges = _parse_mermaid_edges(atlas_text)
    by_plane: dict[str, list[str]] = {}
    for e in engines:
        by_plane.setdefault(e["plane"], []).append(e["id"])

    return {
        "doc_id": "engine_atlas_projection",
        "version": "1.2",
        "source_doc": str(CODEX.relative_to(BASE_DIR)).replace("\\", "/"),
        "source_version": _codex_version(codex_text),
        "atlas_doc": str(ATLAS.relative_to(BASE_DIR)).replace("\\", "/"),
        "atlas_version": _atlas_version(atlas_text),
        "generated_by": str(Path(__file__).relative_to(BASE_DIR)).replace("\\", "/"),
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "engine_count": len(engines),
        "nodes": engines,
        "edges": edges,
        "by_plane": by_plane,
    }


def _validate_atlas(atlas: dict) -> list[str]:
    errors: list[str] = []
    nodes = atlas.get("nodes")
    by_plane = atlas.get("by_plane")
    if not isinstance(nodes, list) or not nodes:
        errors.append("nodes must be a non-empty list")
    if not isinstance(by_plane, dict) or not by_plane:
        errors.append("by_plane must be a non-empty object")
    if atlas.get("engine_count") != len(nodes or []):
        errors.append("engine_count must equal len(nodes)")
    grouped: dict[str, list[str]] = {}
    for node in nodes or []:
        if not isinstance(node, dict):
            errors.append("each node must be an object")
            continue
        grouped.setdefault(str(node.get("plane", "")), []).append(str(node.get("id", "")))
    if grouped != by_plane:
        errors.append("by_plane must match nodes grouped by plane")
    for key in ("source_doc", "source_version", "generated_by", "generated_at"):
        if not atlas.get(key):
            errors.append(f"{key} is required")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="validate projection in memory without writing files")
    args = ap.parse_args()

    atlas = build_atlas()
    errors = _validate_atlas(atlas)
    if errors:
        for error in errors:
            print(f"[engine_atlas] FAIL: {error}", file=sys.stderr)
        return 1
    if args.check:
        print(f"[engine_atlas] OK {atlas['engine_count']} engines from {atlas['source_doc']}@{atlas['source_version']}")
        return 0

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(atlas, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# engine_atlas snapshot",
        "",
        f"- generated_at: {atlas['generated_at']}",
        f"- source_doc: {atlas['source_doc']}",
        f"- source_version: {atlas['source_version']}",
        f"- engine_count: {atlas['engine_count']}",
        "",
        "## by_plane",
        "",
    ]
    for plane, ids in sorted(atlas["by_plane"].items()):
        lines.append(f"- **{plane}**: {', '.join(ids)}")
    lines.append("")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"[engine_atlas] wrote {OUT_JSON.relative_to(BASE_DIR)} + {OUT_MD.relative_to(BASE_DIR)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
