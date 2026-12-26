# D-FORMAT:v1
"""Agent / Inbox / System State 存储桥。"""

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from .common import _is_db, _get_conn, _json_parse
from utils.storage_roots import get_data_root

logger = logging.getLogger(__name__)


class _AgentBridge:
    """Agent inbox 和 system state 存储桥。"""

    def load_system_state(self) -> Dict[str, Any]:
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT state FROM system_state WHERE id = 1"
                ).fetchone()
                return _json_parse(row["state"]) if row else {}
            finally:
                conn.close()
        p = get_data_root() / "agent_inbox" / "system_state.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_system_state(self, data: Dict[str, Any]) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                state_json = json.dumps(data, ensure_ascii=False, default=str)
                conn.execute("""
                    INSERT INTO system_state (id, state, updated_at)
                    VALUES (1, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        state=excluded.state, updated_at=excluded.updated_at
                """, (state_json, datetime.now().isoformat()))
                conn.commit()
                return True
            except Exception as e:
                logger.error("save_system_state DB error: %s", e)
                conn.rollback()
                return False
            finally:
                conn.close()
        p = get_data_root() / "agent_inbox" / "system_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True

    def load_routing_state(self) -> Dict[str, Any]:
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM routing_state WHERE id = 1"
                ).fetchone()
                if not row:
                    return {}
                state = _json_parse(row["state"]) or {}
                state["current_agent"] = row["current_agent"]
                state["routed_at"] = row["routed_at"]
                return state
            finally:
                conn.close()
        p = get_data_root() / "king_evolution" / "agent_routing_state.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_routing_state(self, data: Dict[str, Any]) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                state_json = json.dumps(data, ensure_ascii=False, default=str)
                conn.execute("""
                    INSERT INTO routing_state (id, current_agent, state, updated_at)
                    VALUES (1, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        current_agent=excluded.current_agent,
                        state=excluded.state,
                        updated_at=excluded.updated_at
                """, (
                    data.get("current_agent"),
                    state_json,
                    datetime.now().isoformat(),
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error("save_routing_state DB error: %s", e)
                conn.rollback()
                return False
            finally:
                conn.close()
        p = get_data_root() / "king_evolution" / "agent_routing_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True

    def append_routing_log(self, record: Dict[str, Any]) -> None:
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("""
                    INSERT INTO routing_log (event, agent_id, agent_name,
                        duration_seconds, status, trace_id)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    record.get("event", "unknown"),
                    record.get("agent", record.get("agent_id", "unknown")),
                    record.get("agent_name", ""),
                    record.get("duration_seconds"),
                    record.get("status"),
                    record.get("trace_id"),
                ))
                conn.commit()
            finally:
                conn.close()
            return
        p = get_data_root() / "king_evolution" / "agent_routing_log.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def list_routing_log(self, limit: int = 50) -> List[Dict[str, Any]]:
        """列出最近路由日志（审计用）。"""
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    "SELECT id, event, agent_id, agent_name, duration_seconds, status, trace_id, created_at "
                    "FROM routing_log ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [
                    {
                        "timestamp": r.get("created_at"),
                        "agent": r.get("agent_name") or r.get("agent_id", "-"),
                        "action": r.get("event", "route"),
                        "details": r.get("status", "-"),
                        "trace_id": r.get("trace_id", ""),
                        "duration": r.get("duration_seconds"),
                    }
                    for r in rows
                ]
            finally:
                conn.close()
        p = get_data_root() / "king_evolution" / "agent_routing_log.jsonl"
        if not p.exists():
            return []
        lines = p.read_text(encoding="utf-8").strip().splitlines()
        results = []
        for line in reversed(lines[-limit:]):
            try:
                r = json.loads(line)
                results.append({
                    "timestamp": r.get("routed_at", r.get("returned_at", r.get("timestamp", "-"))),
                    "agent": r.get("agent_name", r.get("agent_id", r.get("agent", "-"))),
                    "action": r.get("event", r.get("action", "route")),
                    "details": r.get("status", "-"),
                    "trace_id": r.get("trace_id", ""),
                    "duration": r.get("duration_seconds"),
                })
            except Exception:
                continue
        return results

    def list_inbox(self, status_filter: str = "pending") -> List[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM inbox_messages WHERE status = ? ORDER BY created_at DESC",
                    (status_filter,),
                ).fetchall()
                return [self._inbox_row_to_dict(r) for r in rows]
            finally:
                conn.close()
        d = get_data_root() / "agent_inbox" / status_filter
        if not d.exists():
            return []
        results = []
        for p in sorted(d.glob("*.json"), reverse=True):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    results.append(json.load(f))
            except Exception:
                continue
        return results

    def save_inbox_message(self, msg: Dict[str, Any]) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("""
                    INSERT INTO inbox_messages
                        (id, source, priority, title, body, message_type, status,
                         action_required, dedup_key, extra, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        status=excluded.status, updated_at=excluded.updated_at
                """, (
                    msg.get("id", ""),
                    msg.get("source", ""),
                    msg.get("priority", "normal"),
                    msg.get("title", ""),
                    msg.get("body"),
                    msg.get("message_type"),
                    msg.get("status", "pending"),
                    1 if msg.get("action_required") else 0,
                    msg.get("dedup_key"),
                    json.dumps(msg.get("extra"), ensure_ascii=False) if msg.get("extra") else None,
                    msg.get("created_at", datetime.now().isoformat()),
                    datetime.now().isoformat(),
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error("save_inbox_message DB error: %s", e)
                conn.rollback()
                return False
            finally:
                conn.close()
        # JSON — 只允许 pending 和 acked 两个目录
        status = msg.get("status", "pending")
        canonical = "acked" if status not in ("pending",) else "pending"
        d = get_data_root() / "agent_inbox" / canonical
        d.mkdir(parents=True, exist_ok=True)
        msg_id = msg.get("id", "unknown")
        with open(d / f"{msg_id}.json", "w", encoding="utf-8") as f:
            json.dump(msg, f, ensure_ascii=False, indent=2)
        return True

    def _inbox_row_to_dict(self, row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "source": row["source"],
            "priority": row["priority"],
            "title": row["title"],
            "body": row["body"],
            "message_type": row["message_type"],
            "status": row["status"],
            "action_required": bool(row["action_required"]),
            "dedup_key": row["dedup_key"],
            "extra": _json_parse(row["extra"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
