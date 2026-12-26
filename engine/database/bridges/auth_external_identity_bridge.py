# D-FORMAT:v1
"""外部身份关联存储桥 · auth_external_identities 表 · OAuth2/LTI 1.3 身份映射"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .common import _is_db, _get_conn

logger = logging.getLogger(__name__)


class ExternalIdentityBridge:
    """外部身份 ↔ 本地用户 映射持久化层。

    仅在 STORAGE_BACKEND=postgres 时可用。
    若 JSON 后端则降级为空操作（外部用户无法在 JSON 模式下创建，不影响本地登录）。
    """

    def _require_db(self) -> None:
        if not _is_db():
            raise RuntimeError("ExternalIdentityBridge 需要 STORAGE_BACKEND=postgres 与 DATABASE_URL")

    # ── 查 ─────────────────────────────────────────────────────────────

    def find_local_user(self, provider: str, external_id: str) -> Optional[Dict[str, Any]]:
        """按 provider + external_id 查找已绑定的本地用户。返回 None 表示首次登录。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """SELECT id, external_id, provider, local_user_id, claims_json,
                          linked_at, last_login_at
                   FROM auth_external_identities
                   WHERE provider = %s AND external_id = %s""",
                (provider, external_id),
            )
            r = cur.fetchone()
            cur.close()
            if r is None:
                return None
            d = dict(r)
            if isinstance(d.get("claims_json"), str):
                try:
                    d["claims_json"] = json.loads(d["claims_json"])
                except (json.JSONDecodeError, TypeError):
                    d["claims_json"] = None
            return d
        finally:
            conn.close()

    def list_identities_for_user(self, local_user_id: str) -> list[Dict[str, Any]]:
        """列出某个本地用户绑定的所有外部身份。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                """SELECT id, external_id, provider, local_user_id, claims_json,
                          linked_at, last_login_at
                   FROM auth_external_identities
                   WHERE local_user_id = %s
                   ORDER BY linked_at DESC""",
                (local_user_id,),
            )
            rows = cur.fetchall()
            cur.close()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # ── 写 ─────────────────────────────────────────────────────────────

    def link_identity(
        self,
        provider: str,
        external_id: str,
        local_user_id: str,
        claims: Optional[Dict[str, Any]] = None,
    ) -> None:
        """建立 外部身份 → 本地用户 绑定。首次登录时调用。"""
        self._require_db()
        now = datetime.now(timezone.utc).isoformat()
        claims_str = json.dumps(claims, ensure_ascii=False) if claims else None
        conn = _get_conn()
        try:
            conn.execute(
                """INSERT INTO auth_external_identities
                   (external_id, provider, local_user_id, claims_json, linked_at, last_login_at)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (provider, external_id) DO NOTHING""",
                (external_id, provider, local_user_id, claims_str, now, now),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_last_login(self, provider: str, external_id: str) -> None:
        """更新最近登录时间。"""
        self._require_db()
        now = datetime.now(timezone.utc).isoformat()
        conn = _get_conn()
        try:
            conn.execute(
                """UPDATE auth_external_identities
                   SET last_login_at = %s
                   WHERE provider = %s AND external_id = %s""",
                (now, provider, external_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def unlink_identity(self, provider: str, external_id: str) -> bool:
        """解除外部身份绑定。返回 True 表示成功删除。"""
        self._require_db()
        conn = _get_conn()
        try:
            cur = conn.execute(
                "DELETE FROM auth_external_identities WHERE provider = %s AND external_id = %s",
                (provider, external_id),
            )
            deleted = cur.rowcount > 0
            conn.commit()
            cur.close()
            return deleted
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
