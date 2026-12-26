"""Refresh tokens mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeRefreshTokensMixin:
    # ── Refresh tokens ────────────────────────────────────────────────

    def insert_refresh_token(self, row: Dict[str, Any]) -> None:
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_refresh_tokens (
                    token_hash, session_id, user_id, issued_at, expires_at,
                    rotated_to, revoked_at,
                    device_fingerprint, user_agent, ip_address,
                    reuse_detected_at, parent_hash
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["token_hash"],
                    row["session_id"],
                    row["user_id"],
                    row.get("issued_at") or datetime.utcnow().isoformat(),
                    row["expires_at"],
                    row.get("rotated_to"),
                    row.get("revoked_at"),
                    row.get("device_fingerprint"),
                    row.get("user_agent"),
                    row.get("ip_address"),
                    row.get("reuse_detected_at"),
                    row.get("parent_hash"),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def revoke_refresh_chain_for_session(self, session_id: str) -> None:
        """撤销一条 session 上所有未吊销的 refresh token；用于 reuse detection。"""
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                "UPDATE auth_refresh_tokens SET revoked_at = %s WHERE session_id = %s AND revoked_at IS NULL",
                (datetime.utcnow().isoformat(), session_id),
            )
            conn.commit()
        finally:
            conn.close()

    def mark_refresh_rotated(self, *, old_hash: str, new_hash: str) -> None:
        """把旧 token 的 rotated_to 指向新 token，同时 revoke 旧 token。"""
        self._require_db()
        conn = _get_conn()
        try:
            now = datetime.utcnow().isoformat()
            conn.execute(
                """
                UPDATE auth_refresh_tokens
                   SET rotated_to = %s, revoked_at = %s
                 WHERE token_hash = %s
                """,
                (new_hash, now, old_hash),
            )
            conn.commit()
        finally:
            conn.close()

    def mark_refresh_reuse(self, *, token_hash: str) -> None:
        """检测到已 rotated 的 token 再次提交 → 标记并触发整链 revoke。"""
        self._require_db()
        conn = _get_conn()
        try:
            now = datetime.utcnow().isoformat()
            conn.execute(
                """
                UPDATE auth_refresh_tokens
                   SET reuse_detected_at = %s
                 WHERE token_hash = %s
                """,
                (now, token_hash),
            )
            conn.commit()
        finally:
            conn.close()

