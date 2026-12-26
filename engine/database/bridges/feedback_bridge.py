# D-FORMAT:v1
"""
SIQQIS_CORE 反馈事件 Bridge — feedback_events 表的 SQL 读写层。

修改前置条件:
- siqqis_core.feedback_events 表已通过 scripts/database/siqqis_core_db_migrate.py 创建

修改约束:
- 所有写入必须 commit 或 rollback，不可静默吞错
"""

import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from database.bridges.common import _get_conn, _json_parse

logger = logging.getLogger(__name__)

VALID_FEEDBACK_TYPES = frozenset([
    "spot_check", "deviation", "thinking_quality", "pitfall", "embodied_state",
])
VALID_SEVERITIES = frozenset(["info", "warning", "critical"])


# ── W1 切读：env 门控 SQLite 后端（默认 PG 路径不变；ADR-0424 单库）──

def _sqlite_enabled() -> bool:
    return os.environ.get("SIQQIS_CORE_STORE_BACKEND", "").strip().lower() == "sqlite"


def _sqlite_db_path() -> Path:
    raw = os.environ.get("SIQQIS_CORE_STORE_DB", "").strip()
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[2] / "data" / "siqqis_core.db"


def _get_sqlite_conn() -> sqlite3.Connection:
    p = _sqlite_db_path()
    if not p.exists():
        raise RuntimeError(f"SIQQIS_CORE_STORE_BACKEND=sqlite 但 SQLite 库不存在: {p}")
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    return conn


def _parse_created_at(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class _SiqqisCoreFeedbackBridge:
    """SIQQIS_CORE 反馈事件存储桥。只写 PostgreSQL。"""

    def save_feedback(
        self,
        trace_id: str,
        agent_id: str,
        feedback_type: str,
        severity: str = "info",
        data: Optional[dict] = None,
    ) -> int:
        """写入一条反馈事件，返回 id。"""
        if feedback_type not in VALID_FEEDBACK_TYPES:
            raise ValueError(
                f"未知 feedback_type: {feedback_type!r}，"
                f"合法值: {VALID_FEEDBACK_TYPES}"
            )
        if severity not in VALID_SEVERITIES:
            raise ValueError(
                f"未知 severity: {severity!r}，合法值: {VALID_SEVERITIES}"
            )
        payload = data if data is not None else {}
        if _sqlite_enabled():
            return self._save_feedback_sqlite(trace_id, agent_id, feedback_type, severity, payload)
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT INTO siqqis_core.feedback_events "
                "(trace_id, agent_id, feedback_type, severity, data) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (
                    trace_id,
                    agent_id,
                    feedback_type,
                    severity,
                    json.dumps(payload, ensure_ascii=False, default=str),
                ),
            )
            row = cur.fetchone()
            conn.commit()
            return row["id"]
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_feedback(
        self,
        trace_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        feedback_type: Optional[str] = None,
        severity: Optional[str] = None,
        hours: int = 24,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """查询反馈事件，支持多条件过滤。"""
        if _sqlite_enabled():
            return self._get_feedback_sqlite(trace_id, agent_id, feedback_type, severity, hours, limit)
        conditions = ["created_at > NOW() - INTERVAL '1 hour' * %s"]
        params: List[Any] = [hours]
        if trace_id is not None:
            conditions.append("trace_id = %s")
            params.append(trace_id)
        if agent_id is not None:
            conditions.append("agent_id = %s")
            params.append(agent_id)
        if feedback_type is not None:
            conditions.append("feedback_type = %s")
            params.append(feedback_type)
        if severity is not None:
            conditions.append("severity = %s")
            params.append(severity)
        where_clause = " AND ".join(conditions)
        params.append(limit)
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT id, trace_id, agent_id, feedback_type, severity, data, created_at "
                f"FROM siqqis_core.feedback_events WHERE {where_clause} "
                "ORDER BY created_at DESC LIMIT %s",
                tuple(params),
            ).fetchall()
            return [_feedback_row_to_dict(r) for r in rows]
        finally:
            conn.close()

    def cleanup(self, days: int = 90) -> int:
        """清理 created_at 早于 days 天前的反馈事件。返回删除行数。"""
        if _sqlite_enabled():
            return self._cleanup_sqlite(days)
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM siqqis_core.feedback_events "
                "WHERE created_at < NOW() - INTERVAL '1 day' * %s",
                (days,),
            )
            deleted = cur.rowcount if hasattr(cur, "rowcount") else 0
            conn.commit()
            return deleted
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_feedback_stats(self, days: int = 7) -> dict:
        """获取反馈统计摘要。"""
        if _sqlite_enabled():
            return self._get_feedback_stats_sqlite(days)
        conn = _get_conn()
        try:
            total_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM siqqis_core.feedback_events "
                "WHERE created_at >= CURRENT_DATE - INTERVAL '1 day' * %s",
                (days,),
            ).fetchone()
            by_type_rows = conn.execute(
                "SELECT feedback_type, COUNT(*) AS cnt "
                "FROM siqqis_core.feedback_events "
                "WHERE created_at >= CURRENT_DATE - INTERVAL '1 day' * %s "
                "GROUP BY feedback_type",
                (days,),
            ).fetchall()
            by_severity_rows = conn.execute(
                "SELECT severity, COUNT(*) AS cnt "
                "FROM siqqis_core.feedback_events "
                "WHERE created_at >= CURRENT_DATE - INTERVAL '1 day' * %s "
                "GROUP BY severity",
                (days,),
            ).fetchall()
            by_agent_rows = conn.execute(
                "SELECT agent_id, COUNT(*) AS cnt "
                "FROM siqqis_core.feedback_events "
                "WHERE created_at >= CURRENT_DATE - INTERVAL '1 day' * %s "
                "GROUP BY agent_id",
                (days,),
            ).fetchall()
            return {
                "total": total_row["cnt"] or 0,
                "by_type": {r["feedback_type"] or "": r["cnt"] for r in by_type_rows},
                "by_severity": {r["severity"] or "": r["cnt"] for r in by_severity_rows},
                "by_agent": {r["agent_id"] or "": r["cnt"] for r in by_agent_rows},
            }
        finally:
            conn.close()

    # ── SQLite 后端实现（SIQQIS_CORE_STORE_BACKEND=sqlite）──

    def _save_feedback_sqlite(self, trace_id, agent_id, feedback_type, severity, payload) -> int:
        conn = _get_sqlite_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS nid FROM feedback_events").fetchone()
            new_id = int(row["nid"])
            created_at = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO feedback_events "
                "(id, trace_id, agent_id, feedback_type, severity, data, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (new_id, trace_id, agent_id, feedback_type, severity,
                 json.dumps(payload, ensure_ascii=False, default=str), created_at),
            )
            conn.commit()
            return new_id
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _get_feedback_sqlite(self, trace_id, agent_id, feedback_type, severity, hours, limit) -> List[Dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=float(hours))
        conn = _get_sqlite_conn()
        try:
            sql = ("SELECT id, trace_id, agent_id, feedback_type, severity, data, created_at "
                   "FROM feedback_events")
            conds, params = [], []
            for col, val in (("trace_id", trace_id), ("agent_id", agent_id),
                             ("feedback_type", feedback_type), ("severity", severity)):
                if val is not None:
                    conds.append(f"{col} = ?")
                    params.append(val)
            if conds:
                sql += " WHERE " + " AND ".join(conds)
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        picked = []
        for r in rows:
            dt = _parse_created_at(r["created_at"])
            if dt is None or dt < cutoff:
                continue
            picked.append((dt, int(r["id"] or 0), r))
        picked.sort(key=lambda t: (t[0], t[1]), reverse=True)
        return [_feedback_row_to_dict(r) for _dt, _id, r in picked[: int(limit)]]

    def _cleanup_sqlite(self, days: int) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(days=float(days))
        conn = _get_sqlite_conn()
        try:
            rows = conn.execute("SELECT id, created_at FROM feedback_events").fetchall()
            stale_ids = []
            for r in rows:
                dt = _parse_created_at(r["created_at"])
                if dt is not None and dt < cutoff:
                    stale_ids.append(r["id"])
            if not stale_ids:
                return 0
            conn.executemany("DELETE FROM feedback_events WHERE id = ?", [(i,) for i in stale_ids])
            conn.commit()
            return len(stale_ids)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _get_feedback_stats_sqlite(self, days: int) -> dict:
        cutoff = datetime.now(timezone.utc) - timedelta(days=float(days))
        conn = _get_sqlite_conn()
        try:
            rows = conn.execute(
                "SELECT feedback_type, severity, agent_id, created_at FROM feedback_events"
            ).fetchall()
        finally:
            conn.close()
        total = 0
        by_type: Dict[str, int] = {}
        by_severity: Dict[str, int] = {}
        by_agent: Dict[str, int] = {}
        for r in rows:
            dt = _parse_created_at(r["created_at"])
            if dt is None or dt < cutoff:
                continue
            total += 1
            by_type[r["feedback_type"] or ""] = by_type.get(r["feedback_type"] or "", 0) + 1
            by_severity[r["severity"] or ""] = by_severity.get(r["severity"] or "", 0) + 1
            by_agent[r["agent_id"] or ""] = by_agent.get(r["agent_id"] or "", 0) + 1
        return {"total": total, "by_type": by_type, "by_severity": by_severity, "by_agent": by_agent}


def _feedback_row_to_dict(row) -> Dict[str, Any]:
    """将 DB row 转为标准字典，自动解析 JSONB data 字段。"""
    d = dict(row)
    if "data" in d:
        d["data"] = _json_parse(d["data"])
    if "created_at" in d and d["created_at"] is not None:
        d["created_at"] = str(d["created_at"])
    return d
