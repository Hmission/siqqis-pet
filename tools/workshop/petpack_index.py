"""Atomic petpack index upsert. Refuse to reset an unreadable index."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def upsert_pack(index_path: Path, entry: dict[str, Any]) -> None:
    pack_id = str(entry.get("id") or "").strip()
    if not pack_id:
        raise ValueError("pack entry missing id")
    if index_path.exists():
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"petpack index unreadable, refuse to reset: {exc}") from exc
        if not isinstance(index, dict) or not isinstance(index.get("packs"), list):
            raise RuntimeError("petpack index invalid schema, refuse to reset")
    else:
        index = {"schema": "siqqis.petpacks.v1", "packs": []}
    packs = [
        item
        for item in index["packs"]
        if isinstance(item, dict) and item.get("id") != pack_id
    ]
    packs.append(dict(entry, id=pack_id))
    index["packs"] = packs
    tmp = index_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, index_path)