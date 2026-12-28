"""轻量 ReAct 自我管理工作台 · 会话持久层（SQLite）。

唯一会话真源：engine/data/chat/chat.db（env SIQQIS_CHAT_DB 可覆盖，测试隔离）。
独立于 siqqis_core.db / memories.db；data/chat/actions.jsonl 仍为系统动作审计。

边界：
- 本模块只做本地 SQLite 读写与状态机；不调用模型、不执行系统动作。
- 单写者事务；同一会话同时只允许一个 running run；软删默认，purge 显式级联。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ENGINE = Path(__file__).resolve().parents[5]
DEFAULT_DB = ENGINE / "data" / "chat" / "chat.db"
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
MODES = ("assistant", "governance", "readonly", "patrol")
PERMISSIONS = ("readonly", "standard")
TODO_STATUSES = ("pending", "in_progress", "done", "cancelled")
APPROVAL_TTL_S = 1800
DEFAULT_TITLE = "新对话"
VALID_ROLES = ("user", "assistant", "system")

_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY: set[str] = set()
_RUN_LOCK = threading.Lock()


class SessionBusy(RuntimeError):
    """同一会话已有 running run。"""


class ApprovalStateError(RuntimeError):
    """审批不存在/已过期/非 pending。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def db_path(path: Optional[Path | str] = None) -> Path:
    if path is not None and str(path).strip():
        return Path(str(path))
    raw = os.environ.get("SIQQIS_CHAT_DB", "").strip()
    return Path(raw) if raw else DEFAULT_DB


def new_session_id() -> str:
    return f"chat_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _clip(text: Any, limit: int) -> str:
    s = str(text or "").strip()
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def _parse_json(raw: Any, fallback: Any) -> Any:
    if raw is None or raw == "":
        return fallback
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return fallback


def _dumps(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return None


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_expired(iso: Any) -> bool:
    raw = str(iso or "").strip()
    if not raw:
        return True
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt <= datetime.now(timezone.utc)
    except ValueError:
        return True


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS chat_sessions (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '新对话',
  title_source TEXT NOT NULL DEFAULT 'auto',
  mode TEXT NOT NULL DEFAULT 'assistant',
  permission TEXT NOT NULL DEFAULT 'standard',
  status TEXT NOT NULL DEFAULT 'active',
  pinned INTEGER NOT NULL DEFAULT 0,
  summary TEXT NOT NULL DEFAULT '',
  summary_until_message_id INTEGER,
  message_count INTEGER NOT NULL DEFAULT 0,
  context_tokens_est INTEGER NOT NULL DEFAULT 0,
  last_run_at TEXT,
  closed_at TEXT,
  archived_at TEXT,
  deleted_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  metadata_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_status_updated ON chat_sessions(status, updated_at);
CREATE TABLE IF NOT EXISTS chat_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL DEFAULT '',
  reasoning TEXT,
  model TEXT,
  metadata_json TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session_id ON chat_messages(session_id, id);
CREATE TABLE IF NOT EXISTS chat_runs (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  user_message_id INTEGER,
  assistant_message_id INTEGER,
  phase TEXT NOT NULL DEFAULT 'recon',
  status TEXT NOT NULL DEFAULT 'running',
  iterations INTEGER NOT NULL DEFAULT 0,
  tool_calls INTEGER NOT NULL DEFAULT 0,
  approval_count INTEGER NOT NULL DEFAULT 0,
  usage_json TEXT,
  checkpoint_json TEXT,
  model TEXT,
  duration_ms INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_runs_session_created ON chat_runs(session_id, created_at);
CREATE TABLE IF NOT EXISTS chat_steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  session_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL,
  tool TEXT,
  args_json TEXT,
  result_text TEXT,
  duration_ms INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_steps_run_seq ON chat_steps(run_id, seq);
CREATE TABLE IF NOT EXISTS chat_approvals (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  run_id TEXT,
  tool TEXT NOT NULL,
  args_json TEXT,
  summary TEXT NOT NULL DEFAULT '',
  risk TEXT NOT NULL DEFAULT 'medium',
  status TEXT NOT NULL DEFAULT 'pending',
  expires_at TEXT,
  decided_at TEXT,
  result_json TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_approvals_session_status ON chat_approvals(session_id, status);
CREATE TABLE IF NOT EXISTS chat_todos (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  run_id TEXT,
  text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  source TEXT NOT NULL DEFAULT 'assistant',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_todos_session_status ON chat_todos(session_id, status);
CREATE TABLE IF NOT EXISTS chat_checkpoints (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  covers_until_message_id INTEGER,
  tokens_before INTEGER NOT NULL DEFAULT 0,
  tokens_after INTEGER NOT NULL DEFAULT 0,
  metadata_json TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_checkpoints_session_created ON chat_checkpoints(session_id, created_at);
CREATE TABLE IF NOT EXISTS chat_session_events (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  event TEXT NOT NULL,
  payload_json TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_session_events_session ON chat_session_events(session_id, created_at);
"""


def _connect(path: Optional[Path | str] = None) -> sqlite3.Connection:
    p = db_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
    except sqlite3.DatabaseError:
        pass
    key = str(p.resolve())
    if key not in _SCHEMA_READY:
        with _SCHEMA_LOCK:
            if key not in _SCHEMA_READY:
                conn.executescript(SCHEMA_SQL)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations(version, applied_at, note) VALUES (1, ?, ?)",
                    (_now_iso(), "chat workbench v1"),
                )
                # v2：移除未消费的 goal/plan 死字段；新增会话事件表
                cols = {row[1] for row in conn.execute("PRAGMA table_info(chat_sessions)").fetchall()}
                for col in ("goal_json", "plan_json"):
                    if col in cols:
                        try:
                            conn.execute(f"ALTER TABLE chat_sessions DROP COLUMN {col}")
                        except sqlite3.DatabaseError:
                            pass
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations(version, applied_at, note) VALUES (2, ?, ?)",
                    (_now_iso(), "remove unused goal/plan columns; add session events"),
                )
                conn.commit()
                _SCHEMA_READY.add(key)
    return conn


def _session_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["pinned"] = bool(d.get("pinned"))
    d["metadata"] = _parse_json(d.pop("metadata_json", None), {}) or {}
    return d


def _message_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["metadata"] = _parse_json(d.get("metadata_json"), {}) or {}
    return d


def _run_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["usage"] = _parse_json(d.pop("usage_json", None), {}) or {}
    d["checkpoint"] = _parse_json(d.pop("checkpoint_json", None), None)
    return d


def _approval_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["args"] = _parse_json(d.pop("args_json", None), {}) or {}
    d["result"] = _parse_json(d.pop("result_json", None), None)
    return d


def _todo_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return dict(row)


def _validate_session_id(session_id: Any) -> str:
    sid = str(session_id or "").strip()
    if not sid or not SESSION_ID_RE.match(sid):
        raise ValueError("invalid_session_id")
    return sid


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


def create_session(
    session_id: Optional[str] = None,
    *,
    title: Optional[str] = None,
    mode: str = "assistant",
    permission: str = "standard",
    metadata: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    sid = _validate_session_id(session_id) if session_id else new_session_id()
    mode_val = str(mode or "assistant").strip().lower()
    if mode_val not in MODES:
        raise ValueError(f"invalid_mode:{mode_val}")
    perm_val = str(permission or "standard").strip().lower()
    if perm_val not in PERMISSIONS:
        raise ValueError(f"invalid_permission:{perm_val}")
    now = _now_iso()
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO chat_sessions(id,title,title_source,mode,permission,status,pinned,message_count,"
                "context_tokens_est,created_at,updated_at,metadata_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sid, _clip(title or DEFAULT_TITLE, 80) or DEFAULT_TITLE, "user" if title else "auto",
                    mode_val, perm_val, "active", 0, 0, 0, now, now, _dumps(metadata or {}),
                ),
            )
        return get_session(sid, path=path) or {}
    finally:
        conn.close()


def get_session(session_id: str, *, include_deleted: bool = False, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    sid = str(session_id or "").strip()
    if not sid:
        return None
    conn = _connect(path)
    try:
        row = conn.execute("SELECT * FROM chat_sessions WHERE id = ?", (sid,)).fetchone()
        if row is None:
            return None
        d = _session_dict(row)
        if d.get("deleted_at") and not include_deleted:
            return None
        return d
    finally:
        conn.close()


def list_sessions(
    status: Optional[str] = None,
    q: str = "",
    limit: int = 50,
    offset: int = 0,
    *,
    include_deleted: bool = False,
    path: Optional[Path | str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    try:
        lim = max(1, min(int(limit or 50), 200))
    except (TypeError, ValueError):
        lim = 50
    try:
        off = max(0, int(offset or 0))
    except (TypeError, ValueError):
        off = 0
    where: List[str] = []
    params: List[Any] = []
    if not include_deleted:
        where.append("deleted_at IS NULL")
    st = str(status or "").strip().lower()
    if st in ("active", "archived"):
        where.append("status = ?")
        params.append(st)
    query = str(q or "").strip()
    if query:
        like = f"%{_escape_like(query)}%"
        where.append(
            "(title LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' OR EXISTS("
            "SELECT 1 FROM chat_messages m WHERE m.session_id=chat_sessions.id "
            "AND (m.content LIKE ? ESCAPE '\\' OR COALESCE(m.reasoning, '') LIKE ? ESCAPE '\\')) OR EXISTS("
            "SELECT 1 FROM chat_steps st WHERE st.session_id=chat_sessions.id "
            "AND (COALESCE(st.result_text, '') LIKE ? ESCAPE '\\' OR COALESCE(st.tool, '') LIKE ? ESCAPE '\\')))"
        )
        params.extend([like, like, like, like, like, like])
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    conn = _connect(path)
    try:
        total = int(conn.execute(f"SELECT COUNT(*) FROM chat_sessions{clause}", tuple(params)).fetchone()[0])
        rows = conn.execute(
            f"SELECT * FROM chat_sessions{clause} ORDER BY pinned DESC, updated_at DESC, created_at DESC LIMIT ? OFFSET ?",
            tuple(params + [lim, off]),
        ).fetchall()
        return [_session_dict(r) for r in rows], total
    finally:
        conn.close()


_SESSION_UPDATE_FIELDS = {
    "title", "title_source", "mode", "permission", "status", "pinned", "summary",
    "summary_until_message_id", "context_tokens_est", "last_run_at",
    "closed_at", "archived_at", "deleted_at", "metadata",
}


def update_session(session_id: str, *, path: Optional[Path | str] = None, **fields: Any) -> Optional[Dict[str, Any]]:
    sid = _validate_session_id(session_id)
    sets: List[str] = []
    params: List[Any] = []
    now = _now_iso()
    for key, val in fields.items():
        if key not in _SESSION_UPDATE_FIELDS:
            continue
        if key == "mode":
            val = str(val or "assistant").strip().lower()
            if val not in MODES:
                raise ValueError(f"invalid_mode:{val}")
        elif key == "permission":
            val = str(val or "standard").strip().lower()
            if val not in PERMISSIONS:
                raise ValueError(f"invalid_permission:{val}")
        elif key == "status":
            val = str(val or "active").strip().lower()
            if val not in ("active", "archived"):
                raise ValueError(f"invalid_status:{val}")
            if val == "archived":
                sets.append("archived_at = ?")
                params.append(now)
            else:
                sets.append("archived_at = NULL")
        elif key == "metadata":
            sets.append("metadata_json = ?")
            params.append(_dumps(val or {}))
            continue
        elif key == "pinned":
            val = 1 if val else 0
        elif key == "title":
            val = _clip(val or DEFAULT_TITLE, 80) or DEFAULT_TITLE
            sets.append("title_source = ?")
            params.append("user")
        sets.append(f"{key} = ?")
        params.append(val)
    if not sets:
        return get_session(sid, path=path)
    sets.append("updated_at = ?")
    params.append(now)
    conn = _connect(path)
    try:
        with conn:
            cur = conn.execute(f"UPDATE chat_sessions SET {', '.join(sets)} WHERE id = ? AND deleted_at IS NULL", tuple(params + [sid]))
        return get_session(sid, path=path) if cur.rowcount else None
    finally:
        conn.close()


def set_title_if_auto(session_id: str, first_message: str, *, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    sid = _validate_session_id(session_id)
    conn = _connect(path)
    try:
        row = conn.execute("SELECT title, title_source FROM chat_sessions WHERE id = ?", (sid,)).fetchone()
        if row is None or row["title_source"] != "auto" or (row["title"] not in ("", DEFAULT_TITLE)):
            return None
        line = ""
        for part in str(first_message or "").splitlines():
            if part.strip():
                line = part.strip()
                break
        title = _clip(line, 20) or DEFAULT_TITLE
        if title == row["title"]:
            return None
        with conn:
            conn.execute("UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?", (title, _now_iso(), sid))
        return {"id": sid, "title": title}
    finally:
        conn.close()


def delete_session(session_id: str, *, purge: bool = False, path: Optional[Path | str] = None) -> bool:
    sid = _validate_session_id(session_id)
    now = _now_iso()
    conn = _connect(path)
    try:
        with conn:
            if purge:
                for table in ("chat_steps", "chat_runs", "chat_approvals", "chat_todos", "chat_checkpoints", "chat_messages"):
                    conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (sid,))
                cur = conn.execute("DELETE FROM chat_sessions WHERE id = ?", (sid,))
                return bool(cur.rowcount)
            cur = conn.execute(
                "UPDATE chat_sessions SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now, now, sid),
            )
            return bool(cur.rowcount)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


def add_message(
    session_id: str,
    role: str,
    content: str,
    *,
    reasoning: Optional[str] = None,
    model: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    sid = _validate_session_id(session_id)
    role_val = str(role or "").strip().lower()
    if role_val not in VALID_ROLES:
        raise ValueError(f"invalid_role:{role_val}")
    now = _now_iso()
    conn = _connect(path)
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO chat_messages(session_id,role,content,reasoning,model,metadata_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (sid, role_val, str(content or ""), reasoning, model, _dumps(metadata or {}), now),
            )
            mid = int(cur.lastrowid)
            conn.execute(
                "UPDATE chat_sessions SET message_count = message_count + 1, updated_at = ? WHERE id = ?",
                (now, sid),
            )
        return get_message(mid, path=path) or {"id": mid}
    finally:
        conn.close()


def get_message(message_id: int, *, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    conn = _connect(path)
    try:
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (int(message_id),)).fetchone()
        return _message_dict(row) if row is not None else None
    finally:
        conn.close()


def count_messages(session_id: str, *, path: Optional[Path | str] = None) -> int:
    conn = _connect(path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM chat_messages WHERE session_id = ?", (session_id,)).fetchone()[0])
    finally:
        conn.close()


def list_messages(
    session_id: str,
    *,
    limit: int = 50,
    before_id: Optional[int] = None,
    after_id: Optional[int] = None,
    path: Optional[Path | str] = None,
) -> List[Dict[str, Any]]:
    sid = _validate_session_id(session_id)
    try:
        lim = max(1, min(int(limit or 50), 200))
    except (TypeError, ValueError):
        lim = 50
    conn = _connect(path)
    try:
        params: List[Any] = [sid]
        where = "session_id = ?"
        if before_id is not None:
            where += " AND id < ?"
            params.append(int(before_id))
        if after_id is not None:
            where += " AND id > ?"
            params.append(int(after_id))
        rows = conn.execute(
            f"SELECT * FROM chat_messages WHERE {where} ORDER BY id DESC LIMIT ?",
            tuple(params + [lim]),
        ).fetchall()
        rows = list(reversed(rows))
        return [_message_dict(r) for r in rows]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Runs / steps
# ---------------------------------------------------------------------------


def create_run(
    session_id: str,
    *,
    user_message_id: Optional[int] = None,
    phase: str = "recon",
    status: str = "running",
    model: Optional[str] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    sid = _validate_session_id(session_id)
    rid = _new_id("run")
    now = _now_iso()
    with _RUN_LOCK:
        conn = _connect(path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute(
                "SELECT id FROM chat_runs WHERE session_id = ? AND status = 'running' LIMIT 1", (sid,)
            ).fetchone()
            if active is not None:
                conn.rollback()
                raise SessionBusy(f"session_busy:{active['id']}")
            conn.execute(
                "INSERT INTO chat_runs(id,session_id,user_message_id,phase,status,model,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (rid, sid, user_message_id, phase, status, model, now, now),
            )
            conn.execute("UPDATE chat_sessions SET last_run_at = ?, updated_at = ? WHERE id = ?", (now, now, sid))
            conn.commit()
            return get_run(rid, path=path) or {}
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()


def get_run(run_id: str, *, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    conn = _connect(path)
    try:
        row = conn.execute("SELECT * FROM chat_runs WHERE id = ?", (str(run_id or ""),)).fetchone()
        return _run_dict(row) if row is not None else None
    finally:
        conn.close()


_RUN_UPDATE_FIELDS = {
    "user_message_id", "assistant_message_id", "phase", "status", "iterations",
    "tool_calls", "approval_count", "usage", "checkpoint", "duration_ms",
}


def update_run(run_id: str, *, path: Optional[Path | str] = None, **fields: Any) -> Optional[Dict[str, Any]]:
    if fields.get("status") not in (None, "running", "interrupted"):
        cur_run = get_run(run_id, path=path) or {}
        if cur_run.get("status") == "interrupted":
            fields = {k: v for k, v in fields.items() if k != "status"}
    sets: List[str] = []
    params: List[Any] = []
    for key, val in fields.items():
        if key not in _RUN_UPDATE_FIELDS:
            continue
        if key in ("usage", "checkpoint"):
            sets.append(f"{key}_json = ?")
            params.append(_dumps(val))
            continue
        sets.append(f"{key} = ?")
        params.append(val)
    if not sets:
        return get_run(run_id, path=path)
    sets.append("updated_at = ?")
    params.append(_now_iso())
    conn = _connect(path)
    try:
        with conn:
            conn.execute(f"UPDATE chat_runs SET {', '.join(sets)} WHERE id = ?", tuple(params + [str(run_id)]))
        return get_run(run_id, path=path)
    finally:
        conn.close()


def list_runs(session_id: str, *, limit: int = 20, path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    try:
        lim = max(1, min(int(limit or 20), 100))
    except (TypeError, ValueError):
        lim = 20
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT * FROM chat_runs WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (session_id, lim),
        ).fetchall()
        return [_run_dict(r) for r in rows]
    finally:
        conn.close()


def get_latest_run(session_id: str, *, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    runs = list_runs(session_id, limit=1, path=path)
    return runs[0] if runs else None


def add_step(
    run_id: str,
    session_id: str,
    kind: str,
    *,
    tool: Optional[str] = None,
    args: Any = None,
    result: Any = None,
    duration_ms: int = 0,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    now = _now_iso()
    result_text = result if isinstance(result, str) or result is None else _dumps(result)
    conn = _connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        seq = int(
            conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM chat_steps WHERE run_id = ?", (str(run_id),)).fetchone()[0]
        )
        cur = conn.execute(
            "INSERT INTO chat_steps(run_id,session_id,seq,kind,tool,args_json,result_text,duration_ms,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (str(run_id), str(session_id), seq, str(kind or "step"), tool, _dumps(args), result_text,
             int(duration_ms or 0), now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM chat_steps WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        d = dict(row) if row is not None else {"id": cur.lastrowid}
        d["args"] = _parse_json(d.pop("args_json", None), {}) or {}
        return d
    finally:
        conn.close()


def list_steps(run_id: str, *, path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    conn = _connect(path)
    try:
        rows = conn.execute("SELECT * FROM chat_steps WHERE run_id = ? ORDER BY seq ASC, id ASC", (str(run_id),)).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            d["args"] = _parse_json(d.pop("args_json", None), {}) or {}
            out.append(d)
        return out
    finally:
        conn.close()


def stop_active_runs(session_id: str, *, path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    sid = str(session_id or "").strip()
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT * FROM chat_runs WHERE session_id = ? AND status = 'running'", (sid,)
        ).fetchall()
        if not rows:
            return []
        now = _now_iso()
        with conn:
            conn.execute(
                "UPDATE chat_runs SET status = 'interrupted', checkpoint_json = ?, updated_at = ? "
                "WHERE session_id = ? AND status = 'running'",
                (_dumps({"reason": "user_stop"}), now, sid),
            )
        return [{"id": r["id"], "session_id": sid, "status": "interrupted"} for r in rows]
    finally:
        conn.close()


def recover_interrupted_runs(*, path: Optional[Path | str] = None) -> int:
    conn = _connect(path)
    try:
        with conn:
            cur = conn.execute(
                "UPDATE chat_runs SET status = 'interrupted', updated_at = ? WHERE status = 'running'",
                (_now_iso(),),
            )
            return int(cur.rowcount or 0)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------


def create_approval(
    session_id: str,
    run_id: Optional[str],
    tool: str,
    args: Any,
    summary: str,
    *,
    risk: str = "medium",
    ttl_s: int = APPROVAL_TTL_S,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    sid = _validate_session_id(session_id)
    aid = _new_id("appr")
    now = _now_iso()
    exp = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + max(1, int(ttl_s)), timezone.utc)
    expires = exp.isoformat(timespec="seconds").replace("+00:00", "Z")
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "UPDATE chat_approvals SET status = 'expired' WHERE session_id = ? AND status = 'pending'",
                (sid,),
            )
            conn.execute(
                "INSERT INTO chat_approvals(id,session_id,run_id,tool,args_json,summary,risk,status,expires_at,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (aid, sid, run_id, tool, _dumps(args or {}), str(summary or ""), str(risk or "medium"),
                 "pending", expires, now),
            )
        return get_approval(aid, path=path) or {"id": aid}
    finally:
        conn.close()


def get_approval(approval_id: str, *, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    conn = _connect(path)
    try:
        row = conn.execute("SELECT * FROM chat_approvals WHERE id = ?", (str(approval_id or ""),)).fetchone()
        if row is None:
            return None
        d = _approval_dict(row)
        if d.get("status") == "pending" and _is_expired(d.get("expires_at")):
            with conn:
                conn.execute("UPDATE chat_approvals SET status = 'expired' WHERE id = ? AND status = 'pending'", (d["id"],))
            d["status"] = "expired"
        return d
    finally:
        conn.close()


def get_pending_approval(session_id: str, *, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    sid = _validate_session_id(session_id)
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT * FROM chat_approvals WHERE session_id = ? AND status = 'pending' ORDER BY created_at DESC, rowid DESC",
            (sid,),
        ).fetchall()
        for row in rows:
            d = _approval_dict(row)
            if _is_expired(d.get("expires_at")):
                with conn:
                    conn.execute("UPDATE chat_approvals SET status = 'expired' WHERE id = ?", (d["id"],))
                continue
            return d
        return None
    finally:
        conn.close()


def decide_approval(approval_id: str, decision: str, *, path: Optional[Path | str] = None) -> Dict[str, Any]:
    dec = str(decision or "").strip().lower()
    if dec in ("approve", "approved", "confirm", "确认", "确认执行", "同意"):
        target = "approved"
    elif dec in ("reject", "rejected", "cancel", "取消"):
        target = "rejected"
    else:
        raise ApprovalStateError("invalid_decision")
    current = get_approval(approval_id, path=path)
    if current is None:
        raise ApprovalStateError("approval_not_found")
    if current.get("status") != "pending":
        raise ApprovalStateError(f"approval_not_pending:{current.get('status')}")
    now = _now_iso()
    conn = _connect(path)
    try:
        with conn:
            cur = conn.execute(
                "UPDATE chat_approvals SET status = ?, decided_at = ? WHERE id = ? AND status = 'pending'",
                (target, now, str(approval_id)),
            )
            if not cur.rowcount:
                raise ApprovalStateError("approval_race_lost")
        return get_approval(approval_id, path=path) or {}
    finally:
        conn.close()


def finish_approval(approval_id: str, ok: bool, result: Any, *, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "UPDATE chat_approvals SET status = ?, result_json = ? WHERE id = ?",
                ("executed" if ok else "failed", _dumps(result), str(approval_id)),
            )
        return get_approval(approval_id, path=path)
    finally:
        conn.close()


def list_approvals(session_id: str, *, limit: int = 50, path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT * FROM chat_approvals WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (session_id, max(1, min(int(limit or 50), 200))),
        ).fetchall()
        return [_approval_dict(r) for r in rows]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Todos / checkpoints / usage / summary
# ---------------------------------------------------------------------------


def list_todos(session_id: str, *, path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT * FROM chat_todos WHERE session_id = ? ORDER BY created_at ASC, rowid ASC", (session_id,)
        ).fetchall()
        return [_todo_dict(r) for r in rows]
    finally:
        conn.close()


def replace_todos(
    session_id: str,
    items: Iterable[Any],
    *,
    run_id: Optional[str] = None,
    source: str = "assistant",
    path: Optional[Path | str] = None,
) -> List[Dict[str, Any]]:
    sid = _validate_session_id(session_id)
    now = _now_iso()
    rows: List[Tuple[Any, ...]] = []
    for raw in items or []:
        if isinstance(raw, dict):
            text = str(raw.get("text") or raw.get("content") or "").strip()
            status = str(raw.get("status") or "pending").strip().lower()
            tid = str(raw.get("id") or _new_id("todo"))
        else:
            text, status, tid = str(raw or "").strip(), "pending", _new_id("todo")
        if not text:
            continue
        if status not in TODO_STATUSES:
            status = "pending"
        rows.append((tid, sid, run_id, text[:500], status, source, now, now))
    conn = _connect(path)
    try:
        with conn:
            conn.execute("DELETE FROM chat_todos WHERE session_id = ?", (sid,))
            conn.executemany(
                "INSERT INTO chat_todos(id,session_id,run_id,text,status,source,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                rows,
            )
        return list_todos(sid, path=path)
    finally:
        conn.close()


def update_todo(todo_id: str, *, status: Optional[str] = None, text: Optional[str] = None, path: Optional[Path | str] = None) -> Optional[Dict[str, Any]]:
    sets: List[str] = []
    params: List[Any] = []
    if status is not None:
        st = str(status).strip().lower()
        if st not in TODO_STATUSES:
            raise ValueError(f"invalid_todo_status:{st}")
        sets.append("status = ?")
        params.append(st)
    if text is not None:
        sets.append("text = ?")
        params.append(str(text).strip()[:500])
    if not sets:
        return None
    sets.append("updated_at = ?")
    params.append(_now_iso())
    conn = _connect(path)
    try:
        with conn:
            cur = conn.execute(f"UPDATE chat_todos SET {', '.join(sets)} WHERE id = ?", tuple(params + [str(todo_id)]))
            if not cur.rowcount:
                return None
            row = conn.execute("SELECT * FROM chat_todos WHERE id = ?", (str(todo_id),)).fetchone()
            return _todo_dict(row) if row is not None else None
    finally:
        conn.close()


def add_checkpoint(
    session_id: str,
    kind: str,
    summary: str,
    *,
    covers_until_message_id: Optional[int] = None,
    tokens_before: int = 0,
    tokens_after: int = 0,
    metadata: Optional[Dict[str, Any]] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    cid = _new_id("ckpt")
    now = _now_iso()
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO chat_checkpoints(id,session_id,kind,summary,covers_until_message_id,tokens_before,tokens_after,metadata_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (cid, _validate_session_id(session_id), str(kind or "manual_compact"), str(summary or ""),
                 covers_until_message_id, int(tokens_before or 0), int(tokens_after or 0), _dumps(metadata or {}), now),
            )
        return {
            "id": cid, "session_id": session_id, "kind": kind, "summary": summary,
            "covers_until_message_id": covers_until_message_id,
            "tokens_before": int(tokens_before or 0), "tokens_after": int(tokens_after or 0),
            "metadata": metadata or {}, "created_at": now,
        }
    finally:
        conn.close()


def list_checkpoints(session_id: str, *, limit: int = 20, path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT * FROM chat_checkpoints WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (session_id, max(1, min(int(limit or 20), 100))),
        ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["metadata"] = _parse_json(d.pop("metadata_json", None), {}) or {}
            out.append(d)
        return out
    finally:
        conn.close()


def session_usage(session_id: str, *, path: Optional[Path | str] = None) -> Dict[str, Any]:
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT usage_json, iterations, tool_calls, approval_count, duration_ms FROM chat_runs WHERE session_id = ?",
            (session_id,),
        ).fetchall()
        totals = {"input_tokens": 0, "output_tokens": 0, "cache_tokens": 0, "total_tokens": 0, "estimated": False}
        runs = 0
        iterations = 0
        tool_calls = 0
        approvals = 0
        duration_ms = 0
        for row in rows:
            runs += 1
            u = _parse_json(row["usage_json"], {}) or {}
            totals["input_tokens"] += int(u.get("input_tokens") or 0)
            totals["output_tokens"] += int(u.get("output_tokens") or 0)
            totals["cache_tokens"] += int(u.get("cache_tokens") or 0)
            totals["total_tokens"] += int(u.get("total_tokens") or 0)
            totals["estimated"] = bool(totals["estimated"] or u.get("estimated"))
            iterations += int(row["iterations"] or 0)
            tool_calls += int(row["tool_calls"] or 0)
            approvals += int(row["approval_count"] or 0)
            duration_ms += int(row["duration_ms"] or 0)
        return {
            "runs": runs,
            "iterations": iterations,
            "tool_calls": tool_calls,
            "approvals": approvals,
            "duration_ms": duration_ms,
            "input_tokens": totals["input_tokens"],
            "output_tokens": totals["output_tokens"],
            "cache_tokens": totals["cache_tokens"],
            "total_tokens": totals["total_tokens"],
            "estimated": totals["estimated"],
        }
    finally:
        conn.close()


def set_session_summary(
    session_id: str,
    summary: str,
    *,
    covers_until_message_id: Optional[int] = None,
    context_tokens_est: Optional[int] = None,
    path: Optional[Path | str] = None,
) -> Optional[Dict[str, Any]]:
    fields: Dict[str, Any] = {"summary": str(summary or "")}
    if covers_until_message_id is not None:
        fields["summary_until_message_id"] = int(covers_until_message_id)
    if context_tokens_est is not None:
        fields["context_tokens_est"] = int(context_tokens_est)
    return update_session(session_id, path=path, **fields)


def touch_context_estimate(session_id: str, tokens: int, *, path: Optional[Path | str] = None) -> None:
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "UPDATE chat_sessions SET context_tokens_est = ?, updated_at = ? WHERE id = ?",
                (int(tokens or 0), _now_iso(), session_id),
            )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Session events / global usage (v2)
# ---------------------------------------------------------------------------


def add_session_event(session_id: str, event: str, payload: Optional[Dict[str, Any]] = None, *, path: Optional[Path | str] = None) -> Dict[str, Any]:
    eid = _new_id("evt")
    now = _now_iso()
    conn = _connect(path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO chat_session_events(id,session_id,event,payload_json,created_at) VALUES(?,?,?,?,?)",
                (eid, str(session_id), str(event or "event"), _dumps(payload or {}), now),
            )
        return {"id": eid, "session_id": session_id, "event": event, "payload": payload or {}, "created_at": now}
    finally:
        conn.close()


def list_session_events(session_id: str, *, limit: int = 100, path: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    conn = _connect(path)
    try:
        rows = conn.execute(
            "SELECT * FROM chat_session_events WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (session_id, max(1, min(int(limit or 100), 300))),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            d["payload"] = _parse_json(d.pop("payload_json", None), {}) or {}
            out.append(d)
        return out
    finally:
        conn.close()


def global_usage(*, path: Optional[Path | str] = None) -> Dict[str, Any]:
    conn = _connect(path)
    try:
        sessions = int(conn.execute("SELECT COUNT(*) FROM chat_sessions WHERE deleted_at IS NULL").fetchone()[0])
        runs = conn.execute(
            "SELECT usage_json, iterations, tool_calls, approval_count, duration_ms FROM chat_runs"
        ).fetchall()
        totals = {"input_tokens": 0, "output_tokens": 0, "cache_tokens": 0, "total_tokens": 0, "estimated": False}
        iterations = tool_calls = approvals = duration_ms = 0
        for row in runs:
            u = _parse_json(row["usage_json"], {}) or {}
            totals["input_tokens"] += int(u.get("input_tokens") or 0)
            totals["output_tokens"] += int(u.get("output_tokens") or 0)
            totals["cache_tokens"] += int(u.get("cache_tokens") or 0)
            totals["total_tokens"] += int(u.get("total_tokens") or 0)
            totals["estimated"] = bool(totals["estimated"] or u.get("estimated"))
            iterations += int(row["iterations"] or 0)
            tool_calls += int(row["tool_calls"] or 0)
            approvals += int(row["approval_count"] or 0)
            duration_ms += int(row["duration_ms"] or 0)
        return {
            "sessions": sessions,
            "runs": len(runs),
            "iterations": iterations,
            "tool_calls": tool_calls,
            "approvals": approvals,
            "duration_ms": duration_ms,
            **totals,
        }
    finally:
        conn.close()
