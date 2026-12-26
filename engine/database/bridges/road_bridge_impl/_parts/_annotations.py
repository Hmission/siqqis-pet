"""Annotations mixin for _RoadBridge. Phase 7."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ...common import _get_conn


class RoadBridgeAnnotationsMixin:
    # ── Annotations CRUD ────────────────────────────────────────────

    def create_annotation(self, row: Dict[str, Any]) -> Dict[str, Any]:
        self._require_db()
        conn = _get_conn()
        try:
            segment_id = row.get("segment_id", "")
            detection_id = row.get("detection_id", "")
            # Fix: if segment_id is not a valid segment (e.g. frontend passed pageId),
            # derive it from the detection record
            if segment_id and detection_id:
                cur = conn.execute(
                    "SELECT segment_id FROM road_detections WHERE detection_id = %s",
                    (detection_id,),
                )
                det_row = cur.fetchone()
                cur.close()
                if det_row and det_row.get("segment_id"):
                    real_seg_id = det_row["segment_id"]
                    if segment_id != real_seg_id:
                        segment_id = real_seg_id
            # Fix: serialize geometry_data if dict
            geometry_data = row.get("geometry_data", None)
            if isinstance(geometry_data, dict):
                import json as _json
                geometry_data = _json.dumps(geometry_data)
            cur = conn.execute(
                """
                INSERT INTO road_annotations (
                    annotation_id, detection_id, segment_id,
                    disease_code, disease_name, severity,
                    status, reviewer, note,
                    annotation_source, confidence,
                    geometry_data, geometry_type
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING *
                """,
                (
                    row["annotation_id"],
                    row["detection_id"],
                    segment_id,
                    row.get("disease_code", ""),
                    row.get("disease_name", ""),
                    row.get("severity", "moderate"),
                    row.get("status", "confirmed"),
                    row.get("reviewer", ""),
                    row.get("note", ""),
                    row.get("annotation_source", "ai_draft"),
                    row.get("confidence", None),
                    geometry_data,
                    row.get("geometry_type", None),
                ),
            )
            r = cur.fetchone()
            cur.close()
            conn.commit()
            return dict(r) if r else row
        finally:
            conn.close()

    def get_annotation(self, annotation_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM road_annotations WHERE annotation_id = %s",
                (annotation_id,),
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def list_annotations_by_segment(self, segment_id: str) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM road_annotations WHERE segment_id = %s ORDER BY created_at DESC",
                (segment_id,),
            )
            rows = cur.fetchall()
            cur.close()
            # 转换 datetime → ISO 字符串（JSON 序列化兼容）
            result = []
            for r in rows:
                d = dict(r)
                for k, v in list(d.items()):
                    if hasattr(v, 'isoformat'):
                        d[k] = v.isoformat()
                result.append(d)
            return result
        finally:
            conn.close()

    def list_annotations(
        self,
        segment_id: Optional[str] = None,
        detection_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 200,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """列出标注，支持按路段/检测/状态筛选。"""
        self._require_db()
        conn = _get_conn()
        try:
            conditions = []
            params = []
            if segment_id:
                conditions.append("segment_id = %s")
                params.append(segment_id)
            if detection_id:
                conditions.append("detection_id = %s")
                params.append(detection_id)
            if status:
                conditions.append("status = %s")
                params.append(status)
            where = ""
            if conditions:
                where = "WHERE " + " AND ".join(conditions)
            sql = f"SELECT * FROM road_annotations {where} ORDER BY created_at DESC LIMIT %s OFFSET %s"
            params.append(limit)
            params.append(offset)
            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            # 转换 datetime → ISO 字符串（JSON 序列化兼容）
            result = []
            for r in rows:
                d = dict(r)
                for k, v in list(d.items()):
                    if hasattr(v, 'isoformat'):
                        d[k] = v.isoformat()
                result.append(d)
            return result
        finally:
            conn.close()

    def count_annotations(self) -> int:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM road_annotations")
            r = cur.fetchone()
            cur.close()
            return r["cnt"] if r else 0
        finally:
            conn.close()
