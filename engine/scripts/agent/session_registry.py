"""ADR-0200: 跨窗口可见性 — session registry.

Reads Qoder's local.db chat_session table (SSOT for session titles)
and merges with SIQQIS_CORE session_anchor.json for cross-window awareness.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# ── Path constants ──────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent.parent.parent

_ANCHOR_DIR = BASE_DIR / "data" / "session_runtime"


def _qoder_local_db() -> Path:
    """Resolve Qoder local.db path (Windows APPDATA)."""
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return Path("nonexistent")
    return Path(appdata) / "QoderCN" / "SharedClientCache" / "cache" / "db" / "local.db"


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _ts_to_ms(ts: Optional[int]) -> int:
    """Normalise Qoder timestamp (seconds or milliseconds) → milliseconds."""
    if ts is None:
        return 0
    # Qoder stores gmt_modified as epoch seconds * 1000 (ms)
    if ts > 1e12:
        return ts
    return int(ts * 1000)


def _human_age(ts_ms: int) -> str:
    if not ts_ms:
        return "—"
    secs = int(time.time() - ts_ms / 1000)
    if secs < 0:
        return "just now"
    if secs < 60:
        return f"{secs}s ago"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"


# ── L2 Core: read local.db ─────────────────────────────

def list_active_sessions(
    project: str = "OneTakeMVP",
    stale_minutes: int = 120,
    limit: int = 10,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Query local.db chat_session for recently active Qoder sessions."""
    db = db_path or _qoder_local_db()
    if not db.exists():
        return []

    try:
        conn = sqlite3.connect(str(db))
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        cutoff_ms = int((time.time() - stale_minutes * 60) * 1000)

        cur.execute(
            """
            SELECT session_id, session_title, project_name,
                   session_type, mode, gmt_create, gmt_modified,
                   parent_session_id, extra
            FROM chat_session
            WHERE project_name = ?
              AND gmt_modified >= ?
            ORDER BY gmt_modified DESC
            LIMIT ?
            """,
            (project, cutoff_ms, limit),
        )

        rows = []
        for r in cur.fetchall():
            row = dict(r)
            row["gmt_modified_ms"] = _ts_to_ms(row.get("gmt_modified"))
            rows.append(row)
        conn.close()
        return rows
    except Exception:
        return []


def get_session_title(qoder_task_id: str, db_path: Optional[Path] = None) -> str:
    """Look up session_title from local.db by Qoder task ID."""
    db = db_path or _qoder_local_db()
    if not db.exists() or not qoder_task_id:
        return ""
    try:
        conn = sqlite3.connect(str(db))
        cur = conn.cursor()
        cur.execute(
            "SELECT session_title FROM chat_session WHERE session_id = ?",
            (qoder_task_id,),
        )
        row = cur.fetchone()
        conn.close()
        return row[0] if row else ""
    except Exception:
        return ""


# ── L2 Merge: Qoder DB + SIQQIS_CORE anchors ──────────────────

def _load_anchors(anchor_dir: Path) -> Dict[str, Dict]:
    """Load all session_anchor.json files, keyed by qoder_task_id."""
    anchors: Dict[str, Dict] = {}
    if not anchor_dir.is_dir():
        return anchors
    for anchor_file in anchor_dir.glob("*/session_anchor.json"):
        try:
            data = json.loads(anchor_file.read_text(encoding="utf-8"))
            qid = data.get("qoder_task_id", "")
            siqqis_core_sid = data.get("session_id", "")
            if qid:
                anchors[qid] = data
            elif siqqis_core_sid:
                anchors[siqqis_core_sid] = data
        except Exception:
            continue
    return anchors


def merge_with_anchors(
    qoder_sessions: List[Dict],
    anchor_dir: Optional[Path] = None,
) -> List[Dict]:
    """Enrich Qoder sessions with SIQQIS_CORE anchor data."""
    adir = anchor_dir or _ANCHOR_DIR
    anchors = _load_anchors(adir)

    for sess in qoder_sessions:
        sid = sess.get("session_id", "")
        anchor = anchors.get(sid, {})
        sess["siqqis_core_session_id"] = anchor.get("session_id", "")
        sess["agent_id"] = anchor.get("agent_id", "")
        sess["agent_name"] = anchor.get("agent_name", "")
        sess["siqqis_core_status"] = anchor.get("status", "unknown")
    return qoder_sessions


# ── ID Bridging ────────────────────────────────────────

def resolve_qoder_task_id(
    siqqis_core_session_id: str,
    anchor_dir: Optional[Path] = None,
) -> str:
    """Resolve SIQQIS_CORE hex session ID → Qoder task ID.

    Strategy (ADR-0200 §3.3):
      A) env var QODER_TASK_ID  (zero-cost, preferred)
      B) session_anchor.json cached qoder_task_id
      C) JSONL filename match in SharedClientCache
    """
    # A: env var
    env_task = os.environ.get("QODER_TASK_ID", "")
    if env_task:
        return env_task

    # B: anchor cache
    adir = anchor_dir or _ANCHOR_DIR
    anchor_file = adir / siqqis_core_session_id / "session_anchor.json"
    if anchor_file.exists():
        try:
            data = json.loads(anchor_file.read_text(encoding="utf-8"))
            qid = data.get("qoder_task_id", "")
            if qid:
                return qid
        except Exception:
            pass

    # C: JSONL filename match
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        cli_dir = (
            Path(appdata)
            / "QoderCN"
            / "SharedClientCache"
            / "cli"
            / "projects"
        )
        if cli_dir.is_dir():
            # Find project dirs that match OneTakeMVP
            for proj_dir in cli_dir.iterdir():
                if not proj_dir.is_dir():
                    continue
                for f in proj_dir.glob("*.session.execution.jsonl"):
                    # filename: task-XXXX.session.execution.jsonl
                    task_id = f.name.split(".session.")[0]
                    if task_id.startswith("task-"):
                        # Check if this JSONL was modified recently (< 10min)
                        try:
                            mtime = f.stat().st_mtime
                            if time.time() - mtime < 600:
                                return task_id
                        except Exception:
                            continue

    return ""


# ── L3: Gate injection API ─────────────────────────────

def get_cross_window_brief(
    current_session_id: str,
    project: str = "OneTakeMVP",
    max_peers: int = 5,
    stale_minutes: int = 120,
) -> str:
    """Generate cross-window visibility summary for gate auto_brief."""
    sessions = list_active_sessions(
        project=project, stale_minutes=stale_minutes
    )
    if not sessions:
        return "cross_window: 无其他活跃窗口"

    sessions = merge_with_anchors(sessions)

    # Exclude self
    peers = [
        s for s in sessions
        if s.get("siqqis_core_session_id") != current_session_id
    ]

    if not peers:
        return "cross_window: 无其他活跃窗口"

    lines = [f"cross_window: {len(peers)} 个同级窗口"]
    for p in peers[:max_peers]:
        title = (p.get("session_title") or "未命名")[:24]
        agent = p.get("agent_name") or "—"
        age = _human_age(p.get("gmt_modified_ms", 0))
        qid = p.get("session_id", "")[:16]
        lines.append(f"  - [{title}] {agent} ({age}) {qid}")

    return "\n".join(lines)


def get_cross_window_dict(
    current_session_id: str,
    project: str = "OneTakeMVP",
    max_peers: int = 5,
    stale_minutes: int = 120,
) -> Dict[str, Any]:
    """Return structured dict for gate auto_brief JSON injection."""
    sessions = list_active_sessions(
        project=project, stale_minutes=stale_minutes
    )
    if not sessions:
        return {"total_peers": 0, "peers": []}

    sessions = merge_with_anchors(sessions)

    peers = [
        s for s in sessions
        if s.get("siqqis_core_session_id") != current_session_id
    ]

    result_peers = []
    for p in peers[:max_peers]:
        result_peers.append({
            "task_id": p.get("session_id", "")[:16],
            "title": (p.get("session_title") or "未命名")[:30],
            "agent": p.get("agent_name") or "—",
            "age": _human_age(p.get("gmt_modified_ms", 0)),
        })

    return {"total_peers": len(peers), "peers": result_peers}


# ── Anchor update utility ──────────────────────────────

def update_anchor(sid: str, updates: Dict[str, Any]) -> None:
    """Incrementally update session_anchor.json (read-modify-write).

    Non-blocking: failures are silently ignored so anchor updates
    never interrupt the main gate/route/return flow.
    """
    anchor_file = _ANCHOR_DIR / sid / "session_anchor.json"
    if not anchor_file.exists():
        return
    try:
        data = json.loads(anchor_file.read_text(encoding="utf-8"))
        data.update(updates)
        if data.get("schema_version", "1.0") == "1.0":
            data["schema_version"] = "2.0"
        anchor_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


# ── Output formatting ──────────────────────────────────

def format_table(sessions: List[Dict], show_all: bool = False) -> str:
    """Format sessions as a human-readable table."""
    if not sessions:
        return "无活跃窗口"

    lines = [
        f"{'Qoder Task ID':<18s} {'Title':<26s} {'Agent':<12s} "
        f"{'SIQQIS_CORE SID':<10s} {'Age':>10s}"
    ]
    lines.append("-" * 80)

    count = len(sessions) if show_all else min(len(sessions), 10)
    for s in sessions[:count]:
        qid = (s.get("session_id") or "")[:16]
        title = (s.get("session_title") or "未命名")[:24]
        agent = s.get("agent_name") or "—"
        agent = agent[:10]
        siqqis_core = (s.get("siqqis_core_session_id") or "—")[:8]
        age = _human_age(s.get("gmt_modified_ms", 0))
        lines.append(f"{qid:<18s} {title:<26s} {agent:<12s} {siqqis_core:<10s} {age:>10s}")

    lines.append(f"\n总计 {len(sessions)} 个会话")
    return "\n".join(lines)


# ── CLI ─────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="ADR-0200: Cross-window session registry"
    )
    sub = parser.add_subparsers(dest="command")

    # list
    p_list = sub.add_parser("list", help="List active sessions")
    p_list.add_argument("--project", default="OneTakeMVP")
    p_list.add_argument("--stale-minutes", type=int, default=120)
    p_list.add_argument("--format", choices=["table", "json"], default="table")

    # get
    p_get = sub.add_parser("get", help="Get single session detail")
    p_get.add_argument("session_id")

    # update
    p_upd = sub.add_parser("update", help="Update local session anchor")
    p_upd.add_argument("--sid", required=True)
    p_upd.add_argument("--qoder-task-id", default="")
    p_upd.add_argument("--tab-name", default="")
    p_upd.add_argument("--status", default="")
    p_upd.add_argument("--agent-id", default="")
    p_upd.add_argument("--task-label", default="")

    # brief
    p_brief = sub.add_parser(
        "brief", help="Print cross-window brief (for gate injection)"
    )
    p_brief.add_argument("--current-sid", default="")
    p_brief.add_argument("--project", default="OneTakeMVP")

    args = parser.parse_args()

    if args.command == "list":
        sessions = list_active_sessions(
            project=args.project, stale_minutes=args.stale_minutes
        )
        sessions = merge_with_anchors(sessions)
        if args.format == "json":
            print(json.dumps(sessions, ensure_ascii=False, indent=2, default=str))
        else:
            print(format_table(sessions))

    elif args.command == "get":
        title = get_session_title(args.session_id)
        print(f"session_id: {args.session_id}")
        print(f"session_title: {title or '—'}")

    elif args.command == "update":
        updates: Dict[str, Any] = {"last_active_ts": _now_utc_iso()}
        if args.qoder_task_id:
            updates["qoder_task_id"] = args.qoder_task_id
        if args.tab_name:
            updates["tab_name"] = args.tab_name
        if args.status:
            updates["status"] = args.status
        if args.agent_id:
            updates["agent_id"] = args.agent_id
        if args.task_label:
            updates["task_label"] = args.task_label
        update_anchor(args.sid, updates)
        print(f"anchor updated: {args.sid}")

    elif args.command == "brief":
        print(get_cross_window_brief(
            current_session_id=args.current_sid,
            project=args.project,
        ))

    else:
        parser.print_help()
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
