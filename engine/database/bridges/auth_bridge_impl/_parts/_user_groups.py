"""User groups (tenant-scoped) mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeUserGroupsMixin:
    # ── User groups (tenant-scoped) ────────────────────────────────────

    def insert_group(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_groups (
                    group_id, tenant_id, parent_group_id, slug, display_name,
                    kind, description, visibility, created_by,
                    created_at, updated_at, deleted_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["group_id"],
                    row["tenant_id"],
                    row.get("parent_group_id"),
                    row["slug"],
                    row["display_name"],
                    row.get("kind", "class"),
                    row.get("description"),
                    row.get("visibility", "private"),
                    row.get("created_by"),
                    row.get("created_at") or datetime.utcnow().isoformat(),
                    row.get("updated_at") or datetime.utcnow().isoformat(),
                    row.get("deleted_at"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get_group(self, group_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute("SELECT * FROM auth_groups WHERE group_id = %s", (group_id,))
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def list_groups_for_tenant(
        self, tenant_id: str, *, include_deleted: bool = False
    ) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            if include_deleted:
                cur = conn.execute(
                    "SELECT * FROM auth_groups WHERE tenant_id = %s ORDER BY slug",
                    (tenant_id,),
                )
            else:
                cur = conn.execute(
                    """
                    SELECT * FROM auth_groups
                    WHERE tenant_id = %s AND deleted_at IS NULL
                    ORDER BY parent_group_id NULLS FIRST, slug
                    """,
                    (tenant_id,),
                )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def update_group(self, group_id: str, patch: Dict[str, Any]) -> None:
        """按 patch 中出现的键更新（允许 parent_group_id = NULL 解除父子关系）。"""
        self._require_db()
        allowed = {"display_name", "description", "visibility", "kind", "parent_group_id"}
        conn = _get_conn()
        try:
            sets: List[str] = ["updated_at = %s"]
            params: List[Any] = [datetime.utcnow().isoformat()]
            for k in allowed:
                if k not in patch:
                    continue
                sets.append(f"{k} = %s")
                params.append(patch[k])
            params.append(group_id)
            conn.execute(
                f"UPDATE auth_groups SET {', '.join(sets)} WHERE group_id = %s",
                tuple(params),
            )
            conn.commit()
        finally:
            conn.close()

    def soft_delete_group(self, group_id: str) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                UPDATE auth_groups
                   SET deleted_at = %s, updated_at = %s
                 WHERE group_id = %s
                """,
                (datetime.utcnow().isoformat(), datetime.utcnow().isoformat(), group_id),
            )
            conn.commit()
        finally:
            conn.close()

    def count_groups_for_tenant(self, tenant_id: str) -> int:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT COUNT(*) AS c FROM auth_groups
                WHERE tenant_id = %s AND deleted_at IS NULL
                """,
                (tenant_id,),
            )
            row = cur.fetchone()
            cur.close()
            return int((row or {}).get("c") or 0)
        finally:
            conn.close()

    def insert_group_member(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_group_members (
                    group_id, user_id, tenant_id, role, joined_at, added_by
                ) VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (group_id, user_id) DO UPDATE SET
                    role = EXCLUDED.role,
                    joined_at = EXCLUDED.joined_at,
                    added_by = EXCLUDED.added_by
                """,
                (
                    row["group_id"],
                    row["user_id"],
                    row["tenant_id"],
                    row.get("role", "member"),
                    row.get("joined_at") or datetime.utcnow().isoformat(),
                    row.get("added_by"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def delete_group_member(self, group_id: str, user_id: str) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                "DELETE FROM auth_group_members WHERE group_id = %s AND user_id = %s",
                (group_id, user_id),
            )
            conn.commit()
        finally:
            conn.close()

    def list_group_members(self, group_id: str) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT gm.*, u.username, u.email
                FROM auth_group_members gm
                JOIN auth_users u ON u.user_id = gm.user_id
                WHERE gm.group_id = %s
                ORDER BY gm.joined_at
                """,
                (group_id,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def list_group_roles_for_user(
        self, tenant_id: str, user_id: str
    ) -> List[Dict[str, Any]]:
        """组内原始角色（maintainer/member/observer），供 JWT / 并集鉴权。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT gm.group_id, gm.role AS group_role
                FROM auth_group_members gm
                INNER JOIN auth_groups g ON g.group_id = gm.group_id
                WHERE gm.tenant_id = %s AND gm.user_id = %s
                  AND g.deleted_at IS NULL
                """,
                (tenant_id, user_id),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def list_user_groups(self, tenant_id: str, user_id: str) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT g.group_id, g.slug, g.display_name, g.parent_group_id,
                       gm.role AS group_role
                FROM auth_group_members gm
                INNER JOIN auth_groups g ON g.group_id = gm.group_id
                WHERE gm.tenant_id = %s AND gm.user_id = %s AND g.deleted_at IS NULL
                ORDER BY g.slug
                """,
                (tenant_id, user_id),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def count_members_in_group(self, group_id: str) -> int:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT COUNT(*) AS c FROM auth_group_members WHERE group_id = %s",
                (group_id,),
            )
            row = cur.fetchone()
            cur.close()
            return int((row or {}).get("c") or 0)
        finally:
            conn.close()

