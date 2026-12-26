"""siqqis growth signal O-layer desensitized projection.

Only counts / ratios / status are projected. Detail lists, governance scores,
mother-repo paths, and private ledger content never leave this module.
Missing source -> {"status": "missing"} (truth contract, no healthy default).
"""

from __future__ import annotations

import json

from utils.storage_roots import PROJECT_ROOT

DATA = PROJECT_ROOT / "data"


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _skill_tree() -> dict:
    data = _read_json(DATA / "governance" / "skill_tree_scores.json")
    if not isinstance(data, dict):
        return {"status": "missing"}
    total = float(data.get("total_score") or 0)
    total_max = data.get("total_max") or 0
    pct = round(total / total_max * 100, 1) if total_max else None
    return {
        "status": "available",
        "total_score": total,
        "total_max": total_max,
        "percentage": pct,
        "data_available": bool(data.get("dimensions") or data.get("labels")),
    }


def _thinking() -> dict:
    tf = DATA / "thinking_framework"
    if not tf.exists():
        return {"status": "missing"}
    nodes_dir = tf / "nodes"
    nodes = len(list(nodes_dir.glob("*.yaml"))) if nodes_dir.exists() else 0
    edges = 0
    edges_file = tf / "edges.yaml"
    if edges_file.exists():
        try:
            import yaml

            doc = yaml.safe_load(edges_file.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                edges = len(doc.get("edges") or [])
            elif isinstance(doc, list):
                edges = len(doc)
        except Exception:
            edges = 0
    usage = 0
    usage_file = tf / "usage.jsonl"
    if usage_file.exists():
        usage = sum(1 for line in usage_file.read_text(encoding="utf-8").splitlines() if line.strip())
    return {
        "status": "available",
        "verdict": "active" if nodes else "quiet",
        "nodes_total": nodes,
        "edges_total": edges,
        "usage_total": usage,
    }


def _context_gain() -> dict:
    try:
        from siqqis_core.api.mother_projection_router import build_context_gain_snapshot

        snap = build_context_gain_snapshot(limit=12)
    except Exception:
        return {"status": "missing"}
    if not isinstance(snap, dict) or not snap.get("ok"):
        return {"status": "missing"}
    return {
        "status": "available",
        "note_count": snap.get("note_count"),
        "item_count": snap.get("item_count"),
        "clarity_score": snap.get("clarity_score"),
        "has_notes": snap.get("has_notes"),
    }


def _evolution() -> dict:
    path = DATA / "king_evolution" / "lineage.jsonl"
    if not path.exists():
        return {"status": "missing"}
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    total = len(entries)
    accepted = sum(1 for e in entries if e.get("accepted") is True)
    rejected = sum(1 for e in entries if e.get("accepted") is False)
    pending = sum(1 for e in entries if e.get("accepted") is None)
    rate = round(accepted / (accepted + rejected) * 100, 1) if (accepted + rejected) > 0 else None
    return {
        "status": "available",
        "total": total,
        "pending": pending,
        "accepted": accepted,
        "rejected": rejected,
        "acceptance_rate_pct": rate,
    }


def build_growth_projection() -> dict:
    return {
        "schema": "siqqis.growth.v1",
        "skill_tree": _skill_tree(),
        "thinking": _thinking(),
        "context_gain": _context_gain(),
        "evolution": _evolution(),
    }