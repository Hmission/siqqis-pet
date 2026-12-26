"""Quotas / usage mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeQuotasMixin:
    # ── Quotas / usage ────────────────────────────────────────────────

    def get_quota(self, tenant_id: str, dimension: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_quotas WHERE tenant_id = %s AND dimension = %s",
                (tenant_id, dimension),
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def bump_usage(
        self, tenant_id: str, user_id: Optional[str], dimension: str, window_key: str, delta: int
    ) -> None:
        self._require_db()
        uid = user_id if user_id is not None else ""
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_usage_counters (tenant_id, user_id, dimension, window_key, value)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (tenant_id, user_id, dimension, window_key)
                DO UPDATE SET value = auth_usage_counters.value + EXCLUDED.value
                """,
                (tenant_id, uid, dimension, window_key, delta),
            )
            conn.commit()
        finally:
            conn.close()

