#!/usr/bin/env python3
"""memory_graph 查询面：similar_sessions / concept_timeline / bug_history / carry_forward。

用法：
  python scripts/agent/memory_graph_query.py --what similar_sessions --file scripts/agent/memory_bus.py
  python scripts/agent/memory_graph_query.py --what concept_timeline --concept "MCP 阻塞"
  python scripts/agent/memory_graph_query.py --what bug_history --file scripts/agent/memory_bus.py
  python scripts/agent/memory_graph_query.py --what carry_forward --since 2026-03-01
  python scripts/agent/memory_graph_query.py --what summary
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:
    pass

from scripts.agent.memory_graph_paths import (  # noqa: E402
    EDGES_PATH,
    INDEX_DIR,
    NODES_PATH,
)


def _iter_jsonl(path: Path):
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _load_nodes_by_id() -> dict[str, dict]:
    return {n["id"]: n for n in _iter_jsonl(NODES_PATH)}


def _sessions_by_file(path_str: str) -> list[str]:
    h = hashlib.sha256(path_str.encode("utf-8")).hexdigest()[:12]
    idx = INDEX_DIR / "by-file" / f"{h}.json"
    if not idx.exists():
        return []
    try:
        return json.loads(idx.read_text(encoding="utf-8")).get("sessions") or []
    except json.JSONDecodeError:
        return []


def _sessions_by_concept(label: str) -> list[str]:
    h = hashlib.sha256(label.encode("utf-8")).hexdigest()[:12]
    idx = INDEX_DIR / "by-concept" / f"{h}.json"
    if not idx.exists():
        return []
    try:
        return json.loads(idx.read_text(encoding="utf-8")).get("sessions") or []
    except json.JSONDecodeError:
        return []


def _session_brief(nodes: dict[str, dict], sid: str) -> dict:
    n = nodes.get(sid) or {}
    p = n.get("props") or {}
    return {
        "id": sid,
        "uuid": p.get("uuid"),
        "mtime_start": p.get("mtime_start"),
        "bytes": p.get("bytes"),
        "line_count": p.get("line_count"),
        "intent": p.get("intent"),
        "outcome": p.get("outcome"),
        "llm_summary": p.get("llm_summary"),
        "sources_head": (n.get("sources") or [])[:1],
    }


def cmd_similar_sessions(file_path: str) -> dict[str, Any]:
    file_path = file_path.strip().replace("\\", "/")
    sids = _sessions_by_file(file_path)
    nodes = _load_nodes_by_id()
    briefs = [_session_brief(nodes, s) for s in sids]
    briefs.sort(key=lambda b: (b.get("mtime_start") or ""), reverse=True)
    return {"file": file_path, "count": len(briefs), "sessions": briefs}


def cmd_concept_timeline(concept: str) -> dict[str, Any]:
    sids = _sessions_by_concept(concept)
    nodes = _load_nodes_by_id()
    briefs = [_session_brief(nodes, s) for s in sids]
    briefs.sort(key=lambda b: (b.get("mtime_start") or ""))
    return {"concept": concept, "count": len(briefs), "sessions": briefs}


def cmd_bug_history(file_path: str) -> dict[str, Any]:
    """在给定文件上出现过的 Bug/Fix 会话。通过 SESSION_TOUCHED_FILE 交 SESSION_DISCUSSED_BUG/FIX。"""
    file_path = file_path.strip().replace("\\", "/")
    touched = set(_sessions_by_file(file_path))
    bugs: list[dict] = []
    fixes: list[dict] = []
    nodes = _load_nodes_by_id()
    for e in _iter_jsonl(EDGES_PATH):
        k = e.get("kind")
        if k not in ("SESSION_DISCUSSED_BUG", "SESSION_DISCUSSED_FIX"):
            continue
        src = e.get("src")
        dst = e.get("dst")
        if src not in touched:
            continue
        node = nodes.get(dst) or {}
        entry = {"session": src, "kind": node.get("kind"), "props": node.get("props")}
        if k == "SESSION_DISCUSSED_BUG":
            bugs.append(entry)
        else:
            fixes.append(entry)
    return {"file": file_path, "bugs": bugs, "fixes": fixes}


def cmd_carry_forward(since: str) -> dict[str, Any]:
    """自 since 以来 intent=question / outcome=todo 的会话。"""
    nodes = _load_nodes_by_id()
    out: list[dict] = []
    for nid, n in nodes.items():
        if n.get("kind") != "Session":
            continue
        p = n.get("props") or {}
        ts = p.get("mtime_start") or ""
        if ts < since:
            continue
        if p.get("outcome") == "todo" or p.get("intent") == "question":
            out.append(_session_brief(nodes, nid))
    out.sort(key=lambda b: (b.get("mtime_start") or ""), reverse=True)
    return {"since": since, "count": len(out), "sessions": out}


def cmd_summary() -> dict[str, Any]:
    counts_by_kind: dict[str, int] = {}
    edges_by_kind: dict[str, int] = {}
    for n in _iter_jsonl(NODES_PATH):
        counts_by_kind[n.get("kind", "?")] = counts_by_kind.get(n.get("kind", "?"), 0) + 1
    for e in _iter_jsonl(EDGES_PATH):
        edges_by_kind[e.get("kind", "?")] = edges_by_kind.get(e.get("kind", "?"), 0) + 1
    return {
        "nodes": sum(counts_by_kind.values()),
        "edges": sum(edges_by_kind.values()),
        "by_kind_node": counts_by_kind,
        "by_kind_edge": edges_by_kind,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--what",
        required=True,
        choices=[
            "similar_sessions",
            "concept_timeline",
            "bug_history",
            "carry_forward",
            "summary",
        ],
    )
    ap.add_argument("--file", default="")
    ap.add_argument("--concept", default="")
    ap.add_argument("--since", default="")
    args = ap.parse_args()

    if args.what == "similar_sessions":
        r = cmd_similar_sessions(args.file)
    elif args.what == "concept_timeline":
        r = cmd_concept_timeline(args.concept)
    elif args.what == "bug_history":
        r = cmd_bug_history(args.file)
    elif args.what == "carry_forward":
        r = cmd_carry_forward(args.since or "1970-01-01")
    else:
        r = cmd_summary()

    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
