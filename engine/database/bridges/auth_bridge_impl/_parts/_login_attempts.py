"""Login attempts (PG) mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeLoginAttemptsMixin:
    # ── Login attempts (PG) ───────────────────────────────────────────

    def get_login_attempt(self, identifier: str) -> Optional[Dict[str, Any]]:
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT * FROM auth_login_attempts WHERE identifier = %s",
                (identifier,),
            )
            r = cur.fetchone()
            cur.close()
            return dict(r) if r else None
        finally:
            conn.close()

    def upsert_login_attempt(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_login_attempts (
                    identifier, fail_count, first_attempt, last_attempt, locked_until, ip, updated_at
                ) VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (identifier) DO UPDATE SET
                    fail_count = EXCLUDED.fail_count,
                    first_attempt = EXCLUDED.first_attempt,
                    last_attempt = EXCLUDED.last_attempt,
                    locked_until = EXCLUDED.locked_until,
                    ip = EXCLUDED.ip,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    row["identifier"],
                    row["fail_count"],
                    row.get("first_attempt"),
                    row.get("last_attempt"),
                    row.get("locked_until"),
                    row.get("ip"),
                    row.get("updated_at") or datetime.utcnow().isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def delete_login_attempt(self, identifier: str) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                "DELETE FROM auth_login_attempts WHERE identifier = %s", (identifier,)
            )
            conn.commit()
        finally:
            conn.close()

