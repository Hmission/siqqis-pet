"""Zero-LLM navigation over explicit capabilities in the verified growth ledger.

Used by growth return, mind snapshot, bootstrap and query. Navigation is a
projection, not another registry. Reading a card never counts as verified reuse.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TAIL_BYTES = 128 * 1024
MAX_CARDS = 4
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


def normalize_capabilities(value: Any) -> list[dict[str, Any]]:
    """Require explicit name, invocation and use condition; do not infer from prose."""
    if not isinstance(value, list):
        return []
    cards = []
    seen = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        card = {key: str(item.get(key) or "").strip() for key in ("id", "name", "entrypoint", "when_to_use")}
        if not _ID.fullmatch(card["id"]) or card["id"] in seen or not all(card.values()):
            continue
        if any(len(card[key]) > limit for key, limit in (("name", 64), ("entrypoint", 240), ("when_to_use", 160))):
            continue
        if any("\n" in text or "\r" in text for text in card.values()):
            continue
        if any("data/private" in text.replace("\\", "/").casefold() or "nv_yao_inner" in text.casefold() or "[sealed-thought]" in text.casefold() for text in card.values()):
            continue
        tags = item.get("task_tags")
        card["task_tags"] = [str(tag).strip()[:32] for tag in tags[:8] if str(tag).strip()] if isinstance(tags, list) else []
        cards.append(card)
        seen.add(card["id"])
        if len(cards) >= MAX_CARDS:
            break
    return cards


def _local_reference(ref: str, root: Path) -> str | None:
    # Evidence refs can also be human-readable test results; only files count here.
    text = str(ref).strip().replace("\\", "/")
    text = re.sub(r":\d+$", "", text)
    try:
        path = Path(text)
        path = path if path.is_absolute() else root / path
        relative = path.resolve().relative_to(root.resolve())
        if "data/private" in relative.as_posix().casefold() or not path.is_file():
            return None
        return relative.as_posix()
    except (OSError, ValueError):
        return None


def _entrypoint_exists(entrypoint: str, root: Path) -> bool:
    # Navigation never executes entrypoints. Support documented local Python CLI
    # and file::symbol invocations; unsupported/stale targets are not advertised.
    match = re.match(r"^(?:python\s+)?([\w./\\-]+\.py)(?:::|\s|$)", entrypoint)
    return bool(match and _local_reference(match.group(1), root))


def read_verified_capabilities(
    path: Path | None = None, *, root: Path | None = None, limit: int = 2,
) -> dict[str, Any]:
    if path is None:
        from scripts.agent.verified_growth import default_verified_growth_path

        path = default_verified_growth_path()
    root = root or ROOT
    rows = []
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            offset = max(0, handle.tell() - TAIL_BYTES)
            handle.seek(offset)
            if offset:
                handle.readline()  # Drop a possibly partial first row.
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return {"status": "missing", "cards": [], "source_path": str(path)}
    except OSError:
        return {"status": "unreadable", "cards": [], "source_path": str(path)}
    for line in lines:
        try:
            row = json.loads(line)
            stamp = datetime.fromisoformat(str(row.get("ts") or "").replace("Z", "+00:00"))
            if not isinstance(row, dict) or row.get("validation") != "passed" or stamp.tzinfo is None:
                continue
        except (ValueError, TypeError, AttributeError):
            continue
        rows.append((stamp.timestamp(), row))
    cards, seen = [], set()
    for _, row in sorted(rows, key=lambda pair: pair[0], reverse=True):
        raw_refs = row.get("evidence_refs")
        refs = [_local_reference(ref, root) for ref in raw_refs if isinstance(ref, str)] if isinstance(raw_refs, list) else []
        refs = [ref for ref in refs if ref]
        for card in normalize_capabilities(row.get("capabilities")):
            if card["id"] in seen:
                continue
            seen.add(card["id"])
            if not refs or not _entrypoint_exists(card["entrypoint"], root):
                continue
            cards.append({**card, "verified_at": row["ts"], "evidence_refs": refs[:3], "source_session": row.get("session_id", ""), "trace_id": row.get("trace_id", "")})
            if len(cards) >= max(1, min(limit, 12)):
                return {"status": "available", "cards": cards, "source_path": str(path)}
    return {"status": "available" if cards else "empty", "cards": cards, "source_path": str(path)}


def recommend_capabilities(cards: list[dict[str, Any]], task: str, *, limit: int = 2) -> list[dict[str, Any]]:
    """Only recommend explicit task-tag matches; lack of a match is an empty result."""
    text = str(task).casefold()
    scored = [(sum(tag.casefold() in text for tag in card.get("task_tags", []) if tag), card) for card in cards]
    return [card for score, card in sorted(scored, key=lambda pair: pair[0], reverse=True) if score][:limit]
