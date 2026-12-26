"""Inspections mixin for _RoadBridge. Phase 7."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _get_conn


def _row_dict(r):
    """psycopg2 RealDictRow → plain dict, datetime → ISO string."""
    d = dict(r)
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


class RoadBridgeInspectionsMixin:
    # ── Inspections CRUD ────────────────────────────────────────────

    def list_inspections(
        self,
        status: Optional[str] = None,
        segment_id: Optional[str] = None,
        limit: int = 500,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            sql = "SELECT * FROM road_inspections WHERE 1=1"
            params: List[Any] = []

            if status:
                sql += " AND status = %s"
                params.append(status)
            if segment_id:
                sql += " AND segment_id = %s"
                params.append(segment_id)

            sql += " ORDER BY created_at DESC LIMIT %s"
            params.append(limit)

            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            return [_row_dict(r) for r in rows]
        finally:
            conn.close()

    def get_inspection(self, inspection_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM road_inspections WHERE inspection_id = %s",
                (inspection_id,),
            )
            r = cur.fetchone()
            cur.close()
            return _row_dict(r) if r else None
        finally:
            conn.close()

    def create_inspection(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                INSERT INTO road_inspections (
                    inspection_id, segment_id, segment_name, date, type,
                    status, disease_count, operator, method, inspector
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING *
                """,
                (
                    row["inspection_id"],
                    row["segment_id"],
                    row.get("segment_name", ""),
                    row.get("date", ""),
                    row.get("type", "auto"),
                    row.get("status", "pending"),
                    row.get("disease_count", 0),
                    row.get("operator", ""),
                    row.get("method", "vehicle"),
                    row.get("inspector"),
                ),
            )
            r = cur.fetchone()
            cur.close()
            conn.commit()
            return _row_dict(r) if r else row
        finally:
            conn.close()

    def count_inspections(self, status: Optional[str] = None) -> int:
        self._require_db()
        conn = _get_conn()
        try:
            if status:
                cur = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM road_inspections WHERE status = %s",
                    (status,),
                )
            else:
                cur = conn.execute("SELECT COUNT(*) AS cnt FROM road_inspections")
            r = cur.fetchone()
            cur.close()
            return r["cnt"] if r else 0
        finally:
            conn.close()
