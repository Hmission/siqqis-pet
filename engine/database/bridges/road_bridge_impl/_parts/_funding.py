"""Funding mixin for _RoadBridge. Phase 7."""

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


class RoadBridgeFundingMixin:
    # ── Funding Panel ───────────────────────────────────────────────

    def get_funding_by_year(self, year: int) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM road_funding WHERE year = %s", (year,)
            )
            r = cur.fetchone()
            cur.close()
            return _row_dict(r) if r else None
        finally:
            conn.close()

    def list_funding(
        self, start_year: Optional[int] = None, end_year: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            sql = "SELECT * FROM road_funding WHERE 1=1"
            params: List[Any] = []

            if start_year is not None:
                sql += " AND year >= %s"
                params.append(start_year)
            if end_year is not None:
                sql += " AND year <= %s"
                params.append(end_year)

            sql += " ORDER BY year DESC"
            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            return [_row_dict(r) for r in rows]
        finally:
            conn.close()

    def upsert_funding(self, row: Dict[str, Any]) -> None:
        self._require_db()
        annual_budget = row.get("annual_budget", 0)
        executed_amount = row.get("executed_amount", 0)
        execution_rate = (executed_amount / annual_budget) if annual_budget > 0 else 0
        gap_amount = annual_budget - executed_amount

        if execution_rate >= 0.9:
            gap_warning = "normal"
        elif execution_rate >= 0.7:
            gap_warning = "alert"
        else:
            gap_warning = "critical"

        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO road_funding (year, annual_budget, executed_amount, execution_rate, gap_amount, gap_warning, notes)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (year) DO UPDATE SET
                    annual_budget = EXCLUDED.annual_budget,
                    executed_amount = EXCLUDED.executed_amount,
                    execution_rate = EXCLUDED.execution_rate,
                    gap_amount = EXCLUDED.gap_amount,
                    gap_warning = EXCLUDED.gap_warning,
                    notes = EXCLUDED.notes,
                    updated_at = NOW()
                """,
                (
                    row["year"],
                    annual_budget,
                    executed_amount,
                    execution_rate,
                    gap_amount,
                    gap_warning,
                    row.get("notes", ""),
                ),
            )
            conn.commit()
        finally:
            conn.close()
