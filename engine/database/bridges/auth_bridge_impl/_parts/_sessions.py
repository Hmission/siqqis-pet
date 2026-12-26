"""Sessions mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeSessionsMixin:
    # ── Sessions ──────────────────────────────────────────────────────

    def upsert_session(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_sessions (
                    session_id, user_id, active_tenant_id, issued_at, expires_at,
                    ip, user_agent, device_id, auth_source, revoked_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (session_id) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    active_tenant_id = EXCLUDED.active_tenant_id,
                    issued_at = EXCLUDED.issued_at,
                    expires_at = EXCLUDED.expires_at,
                    ip = EXCLUDED.ip,
                    user_agent = EXCLUDED.user_agent,
                    device_id = EXCLUDED.device_id,
                    auth_source = EXCLUDED.auth_source,
                    revoked_at = EXCLUDED.revoked_at
                """,
                (
                    row["session_id"],
                    row["user_id"],
                    row.get("active_tenant_id"),
                    row.get("issued_at") or datetime.utcnow().isoformat(),
                    row["expires_at"],
                    row.get("ip"),
                    row.get("user_agent"),
                    row.get("device_id"),
                    row.get("auth_source"),
                    row.get("revoked_at"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_sessions WHERE session_id = %s", (session_id,)
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def delete_session(self, session_id: str) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM auth_sessions WHERE session_id = %s", (session_id,))
            conn.commit()
        finally:
            conn.close()

    def revoke_sessions_for_user(self, user_id: str) -> int:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM auth_sessions WHERE user_id = %s RETURNING session_id",
                (user_id,),
            )
            rows = cur.fetchall()
            conn.commit()
            cur.close()
            return len(rows)
        finally:
            conn.close()

    def is_session_alive(self, session_id: str) -> bool:
        """Wave B-3 · 校验 session 是否仍"活"（未 revoke 且未过期）。

        注意：`revoke_sessions_for_user` 实际 DELETE 而非 UPDATE set revoked_at ·
        查不到记录即视为 not alive。

        返回：
            True  · auth_sessions 存在该 session_id · 且 revoked_at IS NULL · 且 expires_at > NOW()
            False · 查不到 / 已 revoke / 已过期

        被 auth/middleware.py JWT 路径调用 · 外层带 60s 进程内 TTL 缓存。
        """
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT 1 FROM auth_sessions
                WHERE session_id = %s
                  AND (revoked_at IS NULL)
                  AND (expires_at IS NULL OR expires_at > NOW())
                LIMIT 1
                """,
                (session_id,),
            )
            row = cur.fetchone()
            cur.close()
            return row is not None
        finally:
            conn.close()

    def list_sessions_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_sessions WHERE user_id = %s AND revoked_at IS NULL",
                (user_id,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def list_all_sessions(self, limit: int = 50000) -> List[Dict[str, Any]]:
        """加载未吊销的会话（用于内存缓存同步）。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT * FROM auth_sessions
                WHERE revoked_at IS NULL
                ORDER BY expires_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

