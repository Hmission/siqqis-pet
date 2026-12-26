"""Tenants mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeTenantsMixin:
    # ── Tenants ───────────────────────────────────────────────────────

    def upsert_tenant(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_tenants (
                    tenant_id, slug, display_name, plan, status, license_key_hash,
                    owner_user_id, created_at, deleted_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (tenant_id) DO UPDATE SET
                    slug = EXCLUDED.slug,
                    display_name = EXCLUDED.display_name,
                    plan = EXCLUDED.plan,
                    status = EXCLUDED.status,
                    license_key_hash = EXCLUDED.license_key_hash,
                    owner_user_id = EXCLUDED.owner_user_id,
                    deleted_at = EXCLUDED.deleted_at
                """,
                (
                    row["tenant_id"],
                    row["slug"],
                    row.get("display_name", ""),
                    row.get("plan", "standard"),
                    row.get("status", "active"),
                    row.get("license_key_hash"),
                    row.get("owner_user_id"),
                    row.get("created_at") or datetime.utcnow().isoformat(),
                    row.get("deleted_at"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get_tenant(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_tenants WHERE tenant_id = %s", (tenant_id,)
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def get_tenant_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_tenants WHERE slug = %s", (slug,)
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def list_tenants(self, limit: int = 500) -> List[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_tenants WHERE deleted_at IS NULL ORDER BY created_at DESC LIMIT %s",
                (limit,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

