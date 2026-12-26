"""Efficient tail reads for large JSONL logs (avoid full-file scans on hot paths)."""

from __future__ import annotations

import json
from pathlib import Path


def tail_text_lines(
    path: Path,
    *,
    max_lines: int,
    max_read_bytes: int | None = None,
    encoding: str = "utf-8",
) -> list[str]:
    """Return up to ``max_lines`` lines from the end of a text file.

    Reads only a trailing byte window (default derived from ``max_lines``), not the whole file.
    If the window is too small to capture ``max_lines`` lines, returns whatever fits in that window.
    """
    if max_lines <= 0 or not path.exists():
        return []
    try:
        size = path.stat().st_size
    except OSError:
        return []
    if size == 0:
        return []

    budget = max_read_bytes
    if budget is None:
        budget = min(64 * 1024 * 1024, max(512 * 1024, max_lines * 320))

    read_from = max(0, size - budget)
    try:
        with path.open("r", encoding=encoding, errors="replace") as fh:
            if read_from > 0:
                fh.seek(read_from)
                fh.readline()
            text = fh.read()
    except OSError:
        return []

    lines = text.splitlines()
    if len(lines) > max_lines:
        lines = lines[-max_lines:]
    return lines


def tail_jsonl_dicts(
    path: Path,
    *,
    max_lines: int,
    max_read_bytes: int | None = None,
) -> list[dict]:
    """Parse up to ``max_lines`` JSON objects from the tail of a JSONL file (dict rows only)."""
    raw = tail_text_lines(path, max_lines=max_lines, max_read_bytes=max_read_bytes)
    out: list[dict] = []
    for line in raw:
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out
