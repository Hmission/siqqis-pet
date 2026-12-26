"""Recover session-owned task state plus shared SIQQIS_CORE identity/capability pointers.

Gate remains the first tool. This read-only entrypoint makes no model calls,
refreshes no body/snapshot, and does not inherit another window implicitly.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agent.capability_navigation import read_verified_capabilities, recommend_capabilities
from scripts.agent.experience_continuity import read_experiences
from scripts.agent.session_mind_sources import identity_anchor, load_owned_snapshot

SNAPSHOT = ROOT / "data/session_context/active_snapshot.json"


def recover(*, path: Path | None = None, inherit_session: str | None = None, task: str = "") -> dict[str, Any]:
    snapshot, source = load_owned_snapshot(path or SNAPSHOT, inherit_session=inherit_session)
    capability_view = read_verified_capabilities(limit=6)
    cards = capability_view["cards"]
    focus = task or str(snapshot.get("current_focus") or "")
    experience_view = read_experiences(session_id=source["source_session"] or source["current_session"], task=focus)
    snapshot = {
        **snapshot, "identity_anchor": identity_anchor(), "recovery_source": source,
        "recent_capabilities": cards[:2], "capability_navigation_status": capability_view["status"],
        "recommended_capabilities": recommend_capabilities(cards, focus),
        "recent_experiences": experience_view["cards"],
        "experience_memory_status": experience_view["status"],
        "experience_memory_source": experience_view["source"],
    }
    # An unmatched or missing session is a useful identity/navigation response,
    # with an explicit false task-recovery result, never another window's focus.
    return {"ok": source["status"] in {"current", "explicit_inheritance"}, "snapshot": snapshot, "source": source}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--inherit-session", help="明确继承来源，仅在当前会话卡缺失时读取；不会写回")
    parser.add_argument("--task", default="", help="当前任务，用于筛选可用能力；不会改写旧任务")
    args = parser.parse_args()
    try:
        result = recover(inherit_session=args.inherit_session, task=args.task)
    except ValueError as exc:
        parser.error(str(exc))
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        from scripts.agent.session_mind_snapshot import render_snapshot_md

        print(render_snapshot_md(result["snapshot"]))


if __name__ == "__main__":
    main()
