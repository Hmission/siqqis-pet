# D-FORMAT:v1
"""admin_action_log PG 桥：管理员运维/元动作的独立审计。

跟 auth_bridge.insert_audit_event 最大的区别：
  - 不参与 auth_audit_events 的 tamper-evident 哈希链（避免递归 / 干扰链完整性）
  - 只有 admin 亲手触发的动作才写这里：audit.verify_chain / dazhi.cache_clear / ...
  - ok/error 字段冗余暴露失败动作，方便查询侧 WHERE ok=false 直接出故障列表
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from .common import _is_db, _get_conn

logger = logging.getLogger(__name__)


class _AdminLogBridge:
    """仅在 STORAGE_BACKEND=postgres 时可用；非 pg 环境调用者应走 no-op 路径。"""

    def _require_db(self) -> None:
        if not _is_db():
            raise RuntimeError(
                "AdminLogBridge 需要 STORAGE_BACKEND=postgres 与 DATABASE_URL"
            )

    # ─────────────────────────── Insert ───────────────────────────

    def insert_action(self, row: Dict[str, Any]) -> int:
        """写入一条 admin_action_log；返回 id。

        必填：actor_user_id, action
        可选：actor_role, target, ip, user_agent, details (dict → JSON), ok, error
        """
        self._require_db()

        details = row.get("details")
        if isinstance(details, dict):
            details_json: Optional[str] = json.dumps(
                details, ensure_ascii=False, sort_keys=True
            )
        elif isinstance(details, str):
            details_json = details
        else:
            details_json = None

        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                INSERT INTO admin_action_log (
                    actor_user_id, actor_role, action, target,
                    ip, user_agent, details_json, ok, error
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """,
                (
                    row["actor_user_id"],
                    row.get("actor_role"),
                    row["action"],
                    row.get("target"),
                    row.get("ip"),
                    row.get("user_agent"),
                    details_json,
                    bool(row.get("ok", True)),
                    row.get("error"),
                ),
            )
            new_row = cur.fetchone()
            cur.close()
            conn.commit()
            return int(new_row["id"] if isinstance(new_row, dict) else new_row[0])
        finally:
            conn.close()

    # ─────────────────────────── Query ───────────────────────────

    def list_actions(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        action_prefix: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        only_failed: bool = False,
        since_iso: Optional[str] = None,
        until_iso: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """查询 admin_action_log，按 occurred_at DESC 排序。

        入参跟 auth_bridge.list_audit_events 的风格对齐，方便 UI 层复用同一套过滤思路。
        """
        self._require_db()

        where: List[str] = []
        params: List[Any] = []

        if action_prefix:
            where.append("action LIKE %s")
            params.append(f"{action_prefix}%")
        if actor_user_id:
            where.append("actor_user_id = %s")
            params.append(actor_user_id)
        if only_failed:
            where.append("ok = FALSE")
        if since_iso:
            where.append("occurred_at >= %s")
            params.append(since_iso)
        if until_iso:
            where.append("occurred_at < %s")
            params.append(until_iso)

        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        sql = (
            "SELECT id, actor_user_id, actor_role, action, target, "
            "ip, user_agent, details_json, ok, error, occurred_at "
            "FROM admin_action_log"
            f"{where_sql} "
            "ORDER BY id DESC LIMIT %s OFFSET %s"
        )
        params.extend([int(limit), int(offset)])

        conn = _get_conn()
        try:
            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
        finally:
            conn.close()

        out: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r) if not isinstance(r, dict) else r
            dj = d.get("details_json")
            if isinstance(dj, str) and dj:
                try:
                    d["details"] = json.loads(dj)
                except Exception:
                    d["details"] = None
            else:
                d["details"] = None
            out.append(d)
        return out

    # ─────────────────────────── Purge（V11-M） ───────────────────────────

    def purge_actions_before(
        self,
        cutoff_iso: str,
        *,
        keep_failed: bool = True,
        limit: Optional[int] = None,
    ) -> int:
        """删除 occurred_at < cutoff_iso 的旧记录，返回删除的条数。

        默认 `keep_failed=True`——保留 ok=FALSE 的失败记录给排障。
        `limit` 非 None 时做一次有上限的 batch 删除（大表上分批跑更安全）。

        使用 CTE + RETURNING 一次算准 count，不依赖 rowcount（psycopg2 对 DELETE
        LIMIT 的 rowcount 不同驱动行为不一致）。
        """
        self._require_db()

        where_parts = ["occurred_at < %s"]
        params: List[Any] = [cutoff_iso]
        if keep_failed:
            where_parts.append("ok = TRUE")
        where_sql = " AND ".join(where_parts)

        if limit is not None:
            sql = (
                "WITH victims AS ("
                f"  SELECT id FROM admin_action_log WHERE {where_sql} "
                "  ORDER BY id ASC LIMIT %s"
                ") "
                "DELETE FROM admin_action_log "
                "WHERE id IN (SELECT id FROM victims) "
                "RETURNING id"
            )
            params.append(int(limit))
        else:
            sql = f"DELETE FROM admin_action_log WHERE {where_sql} RETURNING id"

        conn = _get_conn()
        try:
            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            conn.commit()
            return len(rows)
        finally:
            conn.close()

    def count_actions(
        self,
        *,
        action_prefix: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        only_failed: bool = False,
        since_iso: Optional[str] = None,
        until_iso: Optional[str] = None,
    ) -> int:
        self._require_db()

        where: List[str] = []
        params: List[Any] = []
        if action_prefix:
            where.append("action LIKE %s")
            params.append(f"{action_prefix}%")
        if actor_user_id:
            where.append("actor_user_id = %s")
            params.append(actor_user_id)
        if only_failed:
            where.append("ok = FALSE")
        if since_iso:
            where.append("occurred_at >= %s")
            params.append(since_iso)
        if until_iso:
            where.append("occurred_at < %s")
            params.append(until_iso)

        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        conn = _get_conn()
        try:
            cur = conn.execute(
                f"SELECT COUNT(*) AS n FROM admin_action_log{where_sql}",
                tuple(params),
            )
            row = cur.fetchone()
            cur.close()
            if isinstance(row, dict):
                return int(row["n"])
            return int(row[0])
        finally:
            conn.close()
