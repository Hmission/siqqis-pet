"""MFA factors mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeMfaMixin:
    # ── MFA factors ───────────────────────────────────────────────────

    def upsert_mfa_factor(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_mfa_factors (
                    factor_id, user_id, factor_type, secret_enc, verified_at, created_at
                ) VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (factor_id) DO UPDATE SET
                    secret_enc = EXCLUDED.secret_enc,
                    verified_at = EXCLUDED.verified_at
                """,
                (
                    row["factor_id"],
                    row["user_id"],
                    row.get("factor_type", "totp"),
                    row.get("secret_enc"),
                    row.get("verified_at"),
                    row.get("created_at") or datetime.utcnow().isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get_mfa_factor_for_user(
        self, user_id: str, factor_type: str = "totp"
    ) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                SELECT * FROM auth_mfa_factors
                WHERE user_id = %s AND factor_type = %s
                ORDER BY created_at DESC LIMIT 1
                """,
                (user_id, factor_type),
            )
            row = cur.fetchone()
            cur.close()
            return dict(row) if row else None
        finally:
            conn.close()

    def mark_mfa_verified(self, factor_id: str) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                "UPDATE auth_mfa_factors SET verified_at = %s WHERE factor_id = %s",
                (datetime.utcnow().isoformat(), factor_id),
            )
            conn.commit()
        finally:
            conn.close()

