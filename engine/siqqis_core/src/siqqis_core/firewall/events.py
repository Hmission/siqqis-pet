from __future__ import annotations

import datetime as dt
import json
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Mapping


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def is_synthetic(event: Mapping[str, Any]) -> bool:
    return event.get("synthetic") is True


def normalize_event(event: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(event)
    normalized.setdefault("schema", "siqqis_core.firewall.event.v1")
    normalized.setdefault("id", uuid.uuid4().hex[:12])
    normalized.setdefault("ts", _now())
    normalized.setdefault("source", "firewall")
    normalized["synthetic"] = is_synthetic(normalized)
    return normalized


def read_jsonl_tail(path: Path, max_lines: int = 500) -> dict[str, Any]:
    if not path.exists():
        return {"status": "unknown", "reason": "file_missing", "events": []}
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            lines = deque(handle, maxlen=max_lines)
    except OSError as exc:
        return {"status": "error", "reason": f"read_error:{type(exc).__name__}", "events": []}
    events = []
    malformed = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            value = json.loads(line)
            if isinstance(value, dict):
                events.append(value)
            else:
                malformed += 1
        except (TypeError, ValueError):
            malformed += 1
    return {
        "status": "ok",
        "events": events,
        "malformed_lines": malformed,
        "sampled_lines": len(lines),
        "truncated": len(lines) == max_lines,
    }


def write_event(event: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(normalize_event(event), ensure_ascii=False) + "\n")


def write_lineage(event: Mapping[str, Any]) -> None:
    import sys

    root = Path(__file__).resolve().parents[4]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from scripts.agent.evolution_lineage import _append

    _append(normalize_event(event))
