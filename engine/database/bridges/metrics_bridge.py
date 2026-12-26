# D-FORMAT:v1
"""
SIQQIS_CORE 指标 Bridge — 全维度数据的 SQL 读写层。

SQL 唯一真相源，无 JSON 降级。写入失败直接抛异常。

修改前置条件:
- 读 docs/platform/SIQQIS_DATA_GOVERNANCE_DESIGN.md
- siqqis_core schema 已通过 scripts/database/siqqis_core_db_migrate.py 创建

修改约束:
- 禁止添加 JSON 降级逻辑
- 所有写入必须 commit 或 rollback，不可静默吞错
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database.bridges.feedback_bridge import _get_sqlite_conn, _sqlite_enabled
from database.bridges.common import _get_conn, _json_parse

logger = logging.getLogger(__name__)

VALID_METRIC_TYPES = frozenset([
    "maturity_711", "efficiency", "gate_stats",
    "cursor_health", "thinking_quality", "skill_tree", "decoupling",
    "event_health", "memory_utilization", "predictive_governance",
])


class _SiqqisCoreMetricsBridge:
    """SIQQIS_CORE 指标存储桥。默认 PostgreSQL；SIQQIS_CORE_STORE_BACKEND=sqlite 时走本地单库。"""

    def save_snapshot(self, metric_type: str, score: float, data: dict) -> int:
        """写入一条指标快照，返回 id。"""
        if metric_type not in VALID_METRIC_TYPES:
            raise ValueError(f"未知 metric_type: {metric_type!r}，合法值: {VALID_METRIC_TYPES}")
        if _sqlite_enabled():
            return self._save_snapshot_sqlite(metric_type, score, data)
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT INTO siqqis_core.metric_snapshots (metric_type, score, data) "
                "VALUES (%s, %s, %s) RETURNING id",
                (metric_type, score, json.dumps(data, ensure_ascii=False, default=str))
            )
            row = cur.fetchone()
            conn.commit()
            return row["id"]
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_latest(self, metric_type: str) -> Optional[Dict[str, Any]]:
        """获取某类型最新快照。无数据返回 None。"""
        if _sqlite_enabled():
            return self._get_latest_sqlite(metric_type)
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id, ts, metric_type, score, data "
                "FROM siqqis_core.metric_snapshots "
                "WHERE metric_type = %s ORDER BY ts DESC LIMIT 1",
                (metric_type,)
            ).fetchone()
            if not row:
                return None
            return _row_to_dict(row)
        finally:
            conn.close()

    def get_latest_all(self) -> Dict[str, Dict[str, Any]]:
        """获取所有类型的最新快照，返回 {metric_type: snapshot}。"""
        if _sqlite_enabled():
            return self._get_latest_all_sqlite()
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT DISTINCT ON (metric_type) id, ts, metric_type, score, data "
                "FROM siqqis_core.metric_snapshots "
                "ORDER BY metric_type, ts DESC"
            ).fetchall()
            return {r["metric_type"]: _row_to_dict(r) for r in rows}
        finally:
            conn.close()

    def get_history(self, metric_type: str, hours: int = 24) -> List[Dict[str, Any]]:
        """获取最近 N 小时的快照列表。"""
        if _sqlite_enabled():
            return self._get_history_sqlite(metric_type, hours)
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT id, ts, metric_type, score, data "
                "FROM siqqis_core.metric_snapshots "
                "WHERE metric_type = %s AND ts >= NOW() - INTERVAL '%s hours' "
                "ORDER BY ts DESC",
                (metric_type, hours)
            ).fetchall()
            return [_row_to_dict(r) for r in rows]
        finally:
            conn.close()

    def get_daily_trend(self, metric_type: str, days: int = 7) -> List[Dict[str, Any]]:
        """获取日聚合趋势。"""
        if _sqlite_enabled():
            return self._get_daily_trend_sqlite(metric_type, days)
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT day, metric_type, avg_score, min_score, max_score, sample_count, trend "
                "FROM siqqis_core.daily_agg "
                "WHERE metric_type = %s AND day >= CURRENT_DATE - INTERVAL '%s days' "
                "ORDER BY day DESC",
                (metric_type, days)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def aggregate_hourly(self) -> None:
        if _sqlite_enabled():
            self._aggregate_hourly_sqlite()
            return
        conn = _get_conn()
        try:
            conn.execute("SELECT siqqis_core.aggregate_hourly()")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def aggregate_daily(self) -> None:
        if _sqlite_enabled():
            self._aggregate_daily_sqlite()
            return
        conn = _get_conn()
        try:
            conn.execute("SELECT siqqis_core.aggregate_daily()")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def cleanup_expired(self) -> None:
        if _sqlite_enabled():
            self._cleanup_expired_sqlite()
            return
        conn = _get_conn()
        try:
            conn.execute("SELECT siqqis_core.cleanup_expired()")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ── SQLite 后端实现（SIQQIS_CORE_STORE_BACKEND=sqlite；ADR-0424 W1 切读）──

    @staticmethod
    def _parse_ts(value):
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
        return dt

    @staticmethod
    def _to_float(value):
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _snapshot_dict(self, row) -> Dict[str, Any]:
        return {
            "id": int(row["id"]) if row["id"] is not None else None,
            "ts": str(row["ts"]) if row["ts"] is not None else None,
            "metric_type": row["metric_type"],
            "score": self._to_float(row["score"]),
            "data": _json_parse(row["data"]),
        }

    def _save_snapshot_sqlite(self, metric_type: str, score: float, data: dict) -> int:
        conn = _get_sqlite_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS nid FROM metric_snapshots").fetchone()
            new_id = int(row["nid"])
            conn.execute(
                "INSERT INTO metric_snapshots (id, ts, metric_type, score, data) VALUES (?, ?, ?, ?, ?)",
                (new_id, datetime.now(timezone.utc).isoformat(), metric_type, str(score),
                 json.dumps(data, ensure_ascii=False, default=str)),
            )
            conn.commit()
            return new_id
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _fetch_snapshots_sqlite(self, metric_type: Optional[str] = None):
        conn = _get_sqlite_conn()
        try:
            if metric_type is None:
                rows = conn.execute(
                    "SELECT id, ts, metric_type, score, data FROM metric_snapshots"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, ts, metric_type, score, data FROM metric_snapshots WHERE metric_type = ?",
                    (metric_type,),
                ).fetchall()
        finally:
            conn.close()
        return rows

    def _get_latest_sqlite(self, metric_type: str) -> Optional[Dict[str, Any]]:
        rows = self._fetch_snapshots_sqlite(metric_type)
        best = None
        for r in rows:
            dt = self._parse_ts(r["ts"])
            if dt is None:
                continue
            key = (dt, int(r["id"] or 0))
            if best is None or key > best[0]:
                best = (key, r)
        if best is None:
            return None
        return self._snapshot_dict(best[1])

    def _get_latest_all_sqlite(self) -> Dict[str, Dict[str, Any]]:
        rows = self._fetch_snapshots_sqlite(None)
        best: Dict[str, tuple] = {}
        for r in rows:
            dt = self._parse_ts(r["ts"])
            if dt is None:
                continue
            mt = r["metric_type"]
            key = (dt, int(r["id"] or 0))
            if mt not in best or key > best[mt][0]:
                best[mt] = (key, r)
        return {mt: self._snapshot_dict(pair[1]) for mt, pair in best.items()}

    def _get_history_sqlite(self, metric_type: str, hours: int) -> List[Dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=float(hours))
        rows = self._fetch_snapshots_sqlite(metric_type)
        picked = []
        for r in rows:
            dt = self._parse_ts(r["ts"])
            if dt is None or dt < cutoff:
                continue
            picked.append((dt, int(r["id"] or 0), r))
        picked.sort(key=lambda t: (t[0], t[1]), reverse=True)
        return [self._snapshot_dict(r) for _dt, _id, r in picked]

    def _get_daily_trend_sqlite(self, metric_type: str, days: int) -> List[Dict[str, Any]]:
        min_day = (datetime.now(timezone.utc).date() - timedelta(days=int(days))).isoformat()
        conn = _get_sqlite_conn()
        try:
            rows = conn.execute(
                "SELECT day, metric_type, avg_score, min_score, max_score, sample_count, trend "
                "FROM daily_agg WHERE metric_type = ? AND day >= ? ORDER BY day DESC",
                (metric_type, min_day),
            ).fetchall()
        finally:
            conn.close()
        out = []
        for r in rows:
            out.append({
                "day": r["day"],
                "metric_type": r["metric_type"],
                "avg_score": self._to_float(r["avg_score"]),
                "min_score": self._to_float(r["min_score"]),
                "max_score": self._to_float(r["max_score"]),
                "sample_count": int(r["sample_count"] or 0),
                "trend": r["trend"],
            })
        return out

    def _aggregate_hourly_sqlite(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=2)
        rows = self._fetch_snapshots_sqlite(None)
        groups: Dict[tuple, List[float]] = {}
        for r in rows:
            dt = self._parse_ts(r["ts"])
            if dt is None or dt < cutoff:
                continue
            score = self._to_float(r["score"])
            if score is None:
                continue
            bucket = dt.replace(minute=0, second=0, microsecond=0).isoformat()
            groups.setdefault((bucket, r["metric_type"]), []).append(score)
        conn = _get_sqlite_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            next_id_row = conn.execute("SELECT COALESCE(MAX(id), 0) AS nid FROM hourly_agg").fetchone()
            next_id = int(next_id_row["nid"]) + 1
            for (bucket, mt), vals in groups.items():
                avg_v = f"{sum(vals) / len(vals):.2f}"
                min_v = f"{min(vals):.2f}"
                max_v = f"{max(vals):.2f}"
                exist = conn.execute(
                    "SELECT id FROM hourly_agg WHERE hour = ? AND metric_type = ?", (bucket, mt)
                ).fetchone()
                if exist:
                    conn.execute(
                        "UPDATE hourly_agg SET avg_score = ?, min_score = ?, max_score = ?, sample_count = ? "
                        "WHERE id = ?",
                        (avg_v, min_v, max_v, len(vals), exist["id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO hourly_agg (id, hour, metric_type, avg_score, min_score, max_score, sample_count) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (next_id, bucket, mt, avg_v, min_v, max_v, len(vals)),
                    )
                    next_id += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _aggregate_daily_sqlite(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=2)
        conn = _get_sqlite_conn()
        try:
            hourly = conn.execute(
                "SELECT hour, metric_type, avg_score, min_score, max_score, sample_count FROM hourly_agg"
            ).fetchall()
            groups: Dict[tuple, Dict[str, Any]] = {}
            for r in hourly:
                dt = self._parse_ts(r["hour"])
                if dt is None or dt < cutoff:
                    continue
                day = dt.date().isoformat()
                avg_v = self._to_float(r["avg_score"])
                min_v = self._to_float(r["min_score"])
                max_v = self._to_float(r["max_score"])
                if avg_v is None or min_v is None or max_v is None:
                    continue
                g = groups.setdefault(
                    (day, r["metric_type"]),
                    {"sum": 0.0, "n": 0, "min": min_v, "max": max_v, "cnt": 0},
                )
                g["sum"] += avg_v
                g["n"] += 1
                g["min"] = min(g["min"], min_v)
                g["max"] = max(g["max"], max_v)
                g["cnt"] += int(r["sample_count"] or 0)
            conn.execute("BEGIN IMMEDIATE")
            next_id_row = conn.execute("SELECT COALESCE(MAX(id), 0) AS nid FROM daily_agg").fetchone()
            next_id = int(next_id_row["nid"]) + 1
            for (day, mt), g in groups.items():
                avg_v = f"{g['sum'] / g['n']:.2f}"
                min_v = f"{g['min']:.2f}"
                max_v = f"{g['max']:.2f}"
                exist = conn.execute(
                    "SELECT id FROM daily_agg WHERE day = ? AND metric_type = ?", (day, mt)
                ).fetchone()
                if exist:
                    conn.execute(
                        "UPDATE daily_agg SET avg_score = ?, min_score = ?, max_score = ?, sample_count = ? "
                        "WHERE id = ?",
                        (avg_v, min_v, max_v, g["cnt"], exist["id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO daily_agg (id, day, metric_type, avg_score, min_score, max_score, sample_count, trend) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                        (next_id, day, mt, avg_v, min_v, max_v, g["cnt"]),
                    )
                    next_id += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _cleanup_expired_sqlite(self) -> None:
        now = datetime.now(timezone.utc)
        snap_cut = now - timedelta(days=30)
        hour_cut = now - timedelta(days=90)
        day_cut = (now.date() - timedelta(days=365)).isoformat()
        conn = _get_sqlite_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            snaps = conn.execute("SELECT id, ts FROM metric_snapshots").fetchall()
            del_snap = [r["id"] for r in snaps
                        if (self._parse_ts(r["ts"]) is not None and self._parse_ts(r["ts"]) < snap_cut)]
            conn.executemany("DELETE FROM metric_snapshots WHERE id = ?", [(i,) for i in del_snap])
            hours = conn.execute("SELECT id, hour FROM hourly_agg").fetchall()
            del_h = [r["id"] for r in hours
                     if (self._parse_ts(r["hour"]) is not None and self._parse_ts(r["hour"]) < hour_cut)]
            conn.executemany("DELETE FROM hourly_agg WHERE id = ?", [(i,) for i in del_h])
            conn.execute("DELETE FROM daily_agg WHERE day < ?", (day_cut,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _row_to_dict(row) -> Dict[str, Any]:
    """将 DB row 转为标准字典，自动解析 JSONB data 字段。"""
    d = dict(row)
    if "data" in d:
        d["data"] = _json_parse(d["data"])
    if "ts" in d:
        d["ts"] = str(d["ts"])
    return d
