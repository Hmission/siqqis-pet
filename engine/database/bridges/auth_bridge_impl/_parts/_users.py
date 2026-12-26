"""Users mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeUsersMixin:
    # ── Users ─────────────────────────────────────────────────────────

    def upsert_user(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_users (
                    user_id, username, email, email_verified_at, phone,
                    password_hash, password_algo, password_updated_at, display_name,
                    status, hardware_fingerprint, license_key_hash, license_bound_at,
                    license_status, platform_role, avatar_url, created_at, deleted_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (user_id) DO UPDATE SET
                    username = EXCLUDED.username,
                    email = EXCLUDED.email,
                    email_verified_at = EXCLUDED.email_verified_at,
                    phone = EXCLUDED.phone,
                    password_hash = EXCLUDED.password_hash,
                    password_algo = EXCLUDED.password_algo,
                    password_updated_at = EXCLUDED.password_updated_at,
                    display_name = EXCLUDED.display_name,
                    status = EXCLUDED.status,
                    hardware_fingerprint = EXCLUDED.hardware_fingerprint,
                    license_key_hash = EXCLUDED.license_key_hash,
                    license_bound_at = EXCLUDED.license_bound_at,
                    license_status = EXCLUDED.license_status,
                    platform_role = EXCLUDED.platform_role,
                    avatar_url = EXCLUDED.avatar_url,
                    deleted_at = EXCLUDED.deleted_at
                """,
                (
                    row["user_id"],
                    row["username"],
                    row["email"],
                    row.get("email_verified_at"),
                    row.get("phone"),
                    row["password_hash"],
                    row.get("password_algo", "sha256"),
                    row.get("password_updated_at"),
                    row.get("display_name") or row.get("username"),
                    row.get("status", "active"),
                    row.get("hardware_fingerprint"),
                    row.get("license_key_hash"),
                    row.get("license_bound_at"),
                    row.get("license_status", "unbound"),
                    row.get("platform_role", "user"),
                    row.get("avatar_url"),
                    row.get("created_at") or datetime.utcnow().isoformat(),
                    row.get("deleted_at"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def update_user_avatar(self, user_id: str, avatar_url: Optional[str]) -> bool:
        """Update auth_users.avatar_url for a single user. Returns True if a row was updated."""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE auth_users SET avatar_url = %s WHERE user_id = %s AND deleted_at IS NULL",
                (avatar_url, user_id),
            )
            updated = cur.rowcount > 0
            cur.close()
            conn.commit()
            return updated
        finally:
            conn.close()

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_users WHERE user_id = %s", (user_id,)
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_users WHERE username = %s AND deleted_at IS NULL",
                (username,),
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_users WHERE email = %s AND deleted_at IS NULL",
                (email,),
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def list_users(self, limit: int = 2000) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_users WHERE deleted_at IS NULL LIMIT %s", (limit,)
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def memberships_for_users_batch(
        self, user_ids: List[str]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """批量获取多个用户的 membership（消除 N+1）。
        返回 { user_id: [membership_dict, ...] }。
        """
        if not user_ids:
            return {}
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT m.*, t.slug AS tenant_slug, t.display_name AS tenant_name
                FROM auth_memberships m
                JOIN auth_tenants t ON t.tenant_id = m.tenant_id
                WHERE m.user_id = ANY(%s)
                ORDER BY m.user_id, m.joined_at ASC, m.tenant_id ASC
                """,
                (user_ids,),
            )
            rows = cur.fetchall()
            cur.close()
            result: Dict[str, List[Dict[str, Any]]] = {}
            for r in rows:
                d = dict(r)
                uid = d["user_id"]
                if uid not in result:
                    result[uid] = []
                result[uid].append(d)
            return result
        finally:
            conn.close()

