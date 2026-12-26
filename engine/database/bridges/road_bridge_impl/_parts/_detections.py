"""Detections mixin for _RoadBridge. Phase 7."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from ...common import _get_conn, _json_parse


class RoadBridgeDetectionsMixin:
    # ── Detections CRUD ─────────────────────────────────────────────

    def list_detections_by_segment(
        self, segment_id: str, annotation_status: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            sql = "SELECT * FROM road_detections WHERE segment_id = %s"
            params: List[Any] = [segment_id]

            if annotation_status:
                sql += " AND annotation_status = %s"
                params.append(annotation_status)

            sql += " ORDER BY created_at DESC"
            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            return [_row_to_detection(r) for r in rows]
        finally:
            conn.close()

    def get_detection(self, detection_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM road_detections WHERE detection_id = %s",
                (detection_id,),
            )
            r = cur.fetchone()
            cur.close()
            return _row_to_detection(r) if r else None
        finally:
            conn.close()

    def update_detection(self, detection_id: str, updates: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            sets = []
            params: List[Any] = []
            for k, v in updates.items():
                sets.append(f"{k} = %s")
                params.append(v)
            params.append(detection_id)

            sql = (
                f"UPDATE road_detections SET {', '.join(sets)}, updated_at = NOW() "
                "WHERE detection_id = %s"
            )
            conn.execute(sql, tuple(params))
            conn.commit()
        finally:
            conn.close()

    def count_detections(self) -> int:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM road_detections")
            r = cur.fetchone()
            cur.close()
            return r["cnt"] if r else 0
        finally:
            conn.close()


def _row_to_detection(r: Dict[str, Any]) -> Dict[str, Any]:
    """将 PG 行转换为检测结果格式。"""
    return {
        "detection_id": r["detection_id"],
        "segment_id": r["segment_id"],
        "type": r["disease_code"],
        "disease_name": r["disease_name"],
        "severity": r["severity"],
        "confidence": r["confidence"],
        "bbox": _json_parse(r["bbox"]),
        "location": {
            "stake": r["stake_position"],
            "lane": r["lane"],
        },
        "annotation_status": r["annotation_status"],
        "annotation_reviewer": r["annotation_reviewer"],
        "annotation_note": r["annotation_note"],
        "annotated_at": r["annotated_at"].isoformat() if r.get("annotated_at") else None,
    }
