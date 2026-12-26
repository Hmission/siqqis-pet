"""Product Subscriptions mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeProductSubscriptionsMixin:
    # ── Product Subscriptions ─────────────────────────────────────────

    def upsert_product_subscription(self, row: Dict[str, Any]) -> None:
        """插入或更新产品订阅。"""
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_tenant_product_subscriptions (
                    tenant_id, product_key, enabled, plan_meta
                ) VALUES (%s,%s,%s,%s)
                ON CONFLICT (tenant_id, product_key) DO UPDATE SET
                    enabled = EXCLUDED.enabled,
                    plan_meta = EXCLUDED.plan_meta,
                    updated_at = now()
                """,
                (
                    row["tenant_id"],
                    row["product_key"],
                    row.get("enabled", True),
                    json.dumps(row.get("plan_meta", {})),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def list_product_subscriptions(
        self, tenant_id: str
    ) -> List[Dict[str, Any]]:
        """查询某个租户的所有产品订阅。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """SELECT * FROM auth_tenant_product_subscriptions
                   WHERE tenant_id = %s ORDER BY product_key""",
                (tenant_id,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(x) for x in rows]
        finally:
            conn.close()

    def set_product_subscriptions_bulk(
        self, tenant_id: str, product_keys: List[str]
    ) -> None:
        """批量设置租户产品订阅：删除旧记录，插入新记录。"""
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                "DELETE FROM auth_tenant_product_subscriptions WHERE tenant_id = %s",
                (tenant_id,),
            )
            for pk in product_keys:
                conn.execute(
                    """
                    INSERT INTO auth_tenant_product_subscriptions
                        (tenant_id, product_key, enabled)
                    VALUES (%s, %s, true)
                    """,
                    (tenant_id, pk),
                )
            conn.commit()
        finally:
            conn.close()

    def delete_product_subscriptions_by_tenant(
        self, tenant_id: str
    ) -> None:
        """删除某个租户的所有产品订阅（级联用）。"""
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                "DELETE FROM auth_tenant_product_subscriptions WHERE tenant_id = %s",
                (tenant_id,),
            )
            conn.commit()
        finally:
            conn.close()
