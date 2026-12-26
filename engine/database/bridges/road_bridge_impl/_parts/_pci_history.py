"""PCI History mixin for _RoadBridge. Phase 7."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from ...common import _get_conn


class RoadBridgePciHistoryMixin:
    # ── PCI History ─────────────────────────────────────────────────

    def record_pci(
        self,
        segment_id: str,
        pci_score: float,
        pci_level: str,
        dr: Optional[float] = None,
        source: str = "computed",
    ) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO road_pci_history (segment_id, pci_score, pci_level, dr, recorded_at, source)
                VALUES (%s,%s,%s,%s,%s,%s)
                """,
                (segment_id, pci_score, pci_level, dr, date.today(), source),
            )
            conn.commit()
        finally:
            conn.close()

    def get_pci_trend(
        self, segment_id: str, months: int = 12
    ) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT * FROM road_pci_history
                WHERE segment_id = %s
                  AND recorded_at >= (CURRENT_DATE - INTERVAL '1 month' * %s)
                ORDER BY recorded_at DESC
                """,
                (segment_id, months),
            )
            rows = cur.fetchall()
            cur.close()
            return [_pci_history_row(r) for r in rows]
        finally:
            conn.close()

    def get_latest_pci(self, segment_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT * FROM road_pci_history
                WHERE segment_id = %s
                ORDER BY recorded_at DESC
                LIMIT 1
                """,
                (segment_id,),
            )
            r = cur.fetchone()
            cur.close()
            return _pci_history_row(r) if r else None
        finally:
            conn.close()


def _pci_history_row(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": r["id"],
        "segment_id": r["segment_id"],
        "pci_score": r["pci_score"],
        "pci_level": r["pci_level"],
        "dr": r.get("dr"),
        "recorded_at": r["recorded_at"].isoformat() if hasattr(r["recorded_at"], "isoformat") else str(r["recorded_at"]),
        "source": r["source"],
    }
