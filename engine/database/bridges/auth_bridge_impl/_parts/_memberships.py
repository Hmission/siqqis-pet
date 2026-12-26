"""Memberships mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeMembershipsMixin:
    # ── Memberships ───────────────────────────────────────────────────

    def upsert_membership(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_memberships (
                    tenant_id, user_id, role, projects_json, joined_at, invited_by,
                    status, left_at,
                    valid_from, valid_until, plan_meta, lifecycle_state
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)
                ON CONFLICT (tenant_id, user_id) DO UPDATE SET
                    role = EXCLUDED.role,
                    projects_json = EXCLUDED.projects_json,
                    invited_by = EXCLUDED.invited_by,
                    status = COALESCE(EXCLUDED.status, auth_memberships.status),
                    left_at = COALESCE(EXCLUDED.left_at, auth_memberships.left_at),
                    valid_from = COALESCE(EXCLUDED.valid_from, auth_memberships.valid_from),
                    valid_until = COALESCE(EXCLUDED.valid_until, auth_memberships.valid_until),
                    plan_meta = COALESCE(EXCLUDED.plan_meta, auth_memberships.plan_meta),
                    lifecycle_state = COALESCE(EXCLUDED.lifecycle_state, auth_memberships.lifecycle_state)
                """,
                (
                    row["tenant_id"],
                    row["user_id"],
                    row.get("role", "user"),
                    row.get("projects_json", "[]"),
                    row.get("joined_at") or datetime.utcnow().isoformat(),
                    row.get("invited_by"),
                    row.get("status", "active"),
                    row.get("left_at"),
                    row.get("valid_from"),
                    row.get("valid_until"),
                    json.dumps(row.get("plan_meta") or {}),
                    row.get("lifecycle_state", "active"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def memberships_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        """
        列出某 user 的所有 membership · 固定返回顺序。

        2026-04-21 V14-E-1 修复：
          原 SQL 无 ORDER BY → `mids[0]` 在 _pg_row_to_user 里被用作 primary_role 和
          default_tenant_id 的来源 → PG 每次 UPDATE 后 heap scan 顺序可变 → 多租户
          用户的 user.role 字段漂移 → _save_users 全量回写时把漂差灌回 PG → editor
          被意外降级。必须加 ORDER BY 固定 mids[0] 取样。
        """
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT m.*, t.slug AS tenant_slug, t.display_name AS tenant_name
                FROM auth_memberships m
                JOIN auth_tenants t ON t.tenant_id = m.tenant_id
                WHERE m.user_id = %s
                ORDER BY m.joined_at ASC, m.tenant_id ASC
                """,
                (user_id,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def get_membership(self, tenant_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_memberships WHERE tenant_id = %s AND user_id = %s",
                (tenant_id, user_id),
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def delete_membership(self, tenant_id: str, user_id: str) -> int:
        """删除单条 membership · 返回受影响行数。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM auth_memberships WHERE tenant_id = %s AND user_id = %s",
                (tenant_id, user_id),
            )
            n = cur.rowcount
            conn.commit()
            cur.close()
            return n
        finally:
            conn.close()

    def update_membership_valid_until(
        self, user_id: str, tenant_id: str, valid_until: str
    ) -> int:
        """更新 membership 的 valid_until 字段 · 返回受影响行数。

        valid_until: ISO 日期字符串 (YYYY-MM-DD) 或完整 ISO datetime。
        """
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                UPDATE auth_memberships
                   SET valid_until = %s
                 WHERE tenant_id = %s AND user_id = %s
                """,
                (valid_until, tenant_id, user_id),
            )
            n = cur.rowcount
            conn.commit()
            cur.close()
            return n
        finally:
            conn.close()

    def update_membership_status(
        self, user_id: str, tenant_id: str, status: str
    ) -> int:
        """更新 membership 的 status 字段 · 返回受影响行数。

        status: 'active' | 'disabled' | 'revoked' | 'left' 等。
        """
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                UPDATE auth_memberships
                   SET status = %s
                 WHERE tenant_id = %s AND user_id = %s
                """,
                (status, tenant_id, user_id),
            )
            n = cur.rowcount
            conn.commit()
            cur.close()
            return n
        finally:
            conn.close()

    def delete_memberships_by_tenant(self, tenant_id: str) -> int:
        """删除某租户全部 membership · 级联清理用 · 返回受影响行数。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM auth_memberships WHERE tenant_id = %s",
                (tenant_id,),
            )
            n = cur.rowcount
            conn.commit()
            cur.close()
            return n
        finally:
            conn.close()

    def list_tenant_members_overview(self, tenant_id: str) -> List[Dict[str, Any]]:
        """当前租户成员 + 未删除组数量（供「成员与邀请」页）。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT m.user_id, m.role AS membership_role, m.status,
                       u.username, u.email,
                       COALESCE(gc.c, 0)::bigint AS group_count
                FROM auth_memberships m
                JOIN auth_users u ON u.user_id = m.user_id
                    AND (u.deleted_at IS NULL OR u.deleted_at = '')
                LEFT JOIN (
                    SELECT gm.tenant_id, gm.user_id, COUNT(*)::bigint AS c
                    FROM auth_group_members gm
                    INNER JOIN auth_groups g
                        ON g.group_id = gm.group_id AND g.tenant_id = gm.tenant_id
                    WHERE g.deleted_at IS NULL
                    GROUP BY gm.tenant_id, gm.user_id
                ) gc ON gc.tenant_id = m.tenant_id AND gc.user_id = m.user_id
                WHERE m.tenant_id = %s
                ORDER BY u.username
                """,
                (tenant_id,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def list_tenant_module_entitlements(self, tenant_id: str) -> List[Dict[str, Any]]:
        """K9 · 租户模块开关（auth_tenant_module_entitlements）。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT tenant_id, module_id, enabled, valid_from, valid_until,
                       plan_meta, quota_meta, source, updated_at, updated_by
                FROM auth_tenant_module_entitlements
                WHERE tenant_id = %s
                ORDER BY module_id
                """,
                (tenant_id,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def upsert_tenant_module_entitlement(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_tenant_module_entitlements (
                    tenant_id, module_id, enabled, valid_from, valid_until,
                    plan_meta, quota_meta, source, updated_at, updated_by
                ) VALUES (%s,%s,%s,%s,%s,CAST(%s AS jsonb),CAST(%s AS jsonb),%s,now(),%s)
                ON CONFLICT (tenant_id, module_id) DO UPDATE SET
                    enabled = EXCLUDED.enabled,
                    valid_from = EXCLUDED.valid_from,
                    valid_until = EXCLUDED.valid_until,
                    plan_meta = EXCLUDED.plan_meta,
                    quota_meta = EXCLUDED.quota_meta,
                    source = EXCLUDED.source,
                    updated_at = now(),
                    updated_by = EXCLUDED.updated_by
                """,
                (
                    row["tenant_id"],
                    row["module_id"],
                    bool(row.get("enabled", True)),
                    row.get("valid_from"),
                    row.get("valid_until"),
                    json.dumps(row.get("plan_meta") or {}),
                    json.dumps(row.get("quota_meta") or {}),
                    row.get("source", "admin"),
                    row.get("updated_by"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def hard_delete_user_row(self, user_id: str) -> bool:
        """K10 · 物理删除 auth_users（CASCADE 成员/会话等）。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute("DELETE FROM auth_users WHERE user_id = %s", (user_id,))
            n = cur.rowcount
            cur.close()
            conn.commit()
            return n > 0
        finally:
            conn.close()

