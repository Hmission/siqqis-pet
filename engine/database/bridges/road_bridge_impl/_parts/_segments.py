"""Segments mixin for _RoadBridge. Phase 7."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn, _json_parse


class RoadBridgeSegmentsMixin:
    # ── Segments CRUD ────────────────────────────────────────────────

    def list_segments(
        self,
        route_name: Optional[str] = None,
        surface_type: Optional[str] = None,
        province: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 500,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            sql = "SELECT * FROM road_segments WHERE 1=1"
            params: List[Any] = []

            if route_name:
                sql += " AND route_name = %s"
                params.append(route_name)
            if surface_type:
                sql += " AND surface_type = %s"
                params.append(surface_type)
            if province:
                sql += " AND location_province = %s"
                params.append(province)
            if search:
                sql += " AND (name ILIKE %s OR route_name ILIKE %s OR location_city ILIKE %s)"
                pattern = f"%{search}%"
                params.extend([pattern, pattern, pattern])

            sql += " ORDER BY pci_score ASC NULLS LAST LIMIT %s OFFSET %s"
            params.extend([limit, offset])

            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            return [_row_to_segment(r) for r in rows]
        finally:
            conn.close()

    def get_segment(self, segment_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM road_segments WHERE id = %s", (segment_id,)
            )
            r = cur.fetchone()
            cur.close()
            return _row_to_segment(r) if r else None
        finally:
            conn.close()

    def upsert_segment(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            loc = row.get("location", {})
            conn.execute(
                """
                INSERT INTO road_segments (
                    id, name, route_name, route_class, start_stake, end_stake,
                    length_m, lane_count, surface_type, last_inspection,
                    pci_score, pci_level,
                    location_province, location_city, location_lat, location_lng,
                    path
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (id) DO UPDATE SET
                    name = EXCLUDED.name,
                    route_name = EXCLUDED.route_name,
                    route_class = EXCLUDED.route_class,
                    start_stake = EXCLUDED.start_stake,
                    end_stake = EXCLUDED.end_stake,
                    length_m = EXCLUDED.length_m,
                    lane_count = EXCLUDED.lane_count,
                    surface_type = EXCLUDED.surface_type,
                    last_inspection = EXCLUDED.last_inspection,
                    pci_score = EXCLUDED.pci_score,
                    pci_level = EXCLUDED.pci_level,
                    location_province = EXCLUDED.location_province,
                    location_city = EXCLUDED.location_city,
                    location_lat = EXCLUDED.location_lat,
                    location_lng = EXCLUDED.location_lng,
                    path = EXCLUDED.path,
                    updated_at = NOW()
                """,
                (
                    row["id"],
                    row.get("name", ""),
                    row.get("route_name", ""),
                    row.get("route_class", ""),
                    row.get("start_stake", ""),
                    row.get("end_stake", ""),
                    row.get("length_m", 0),
                    row.get("lane_count", 1),
                    row.get("surface_type", "asphalt"),
                    row.get("last_inspection", ""),
                    row.get("pci_score"),
                    row.get("pci_level"),
                    loc.get("province", ""),
                    loc.get("city", ""),
                    loc.get("lat"),
                    loc.get("lng"),
                    json.dumps(row.get("path", []), ensure_ascii=False),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def delete_segment(self, segment_id: str) -> bool:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute("DELETE FROM road_segments WHERE id = %s", (segment_id,))
            deleted = cur.rowcount > 0
            conn.commit()
            return deleted
        finally:
            conn.close()

    def count_segments(self) -> int:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM road_segments")
            r = cur.fetchone()
            cur.close()
            return r["cnt"] if r else 0
        finally:
            conn.close()


def _row_to_segment(r: Dict[str, Any]) -> Dict[str, Any]:
    """将 PG 行转换为 API 响应格式（含嵌套 location + path）。"""
    return {
        "id": r["id"],
        "name": r["name"],
        "route_name": r["route_name"],
        "route_class": r["route_class"],
        "start_stake": r["start_stake"],
        "end_stake": r["end_stake"],
        "length_m": r["length_m"],
        "lane_count": r["lane_count"],
        "surface_type": r["surface_type"],
        "last_inspection": r["last_inspection"],
        "pci_score": r["pci_score"],
        "pci_level": r["pci_level"],
        "location": {
            "province": r["location_province"],
            "city": r["location_city"],
            "lat": r["location_lat"],
            "lng": r["location_lng"],
        },
        "path": _json_parse(r["path"]),
    }
