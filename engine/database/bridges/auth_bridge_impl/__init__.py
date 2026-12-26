"""auth_bridge_impl — ADR-0230 Phase 1: _AuthBridge assembled from mixins."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from ..common import _is_db, _get_conn

logger = logging.getLogger(__name__)

from ._parts._tenants import _AuthBridgeTenantsMixin
from ._parts._users import _AuthBridgeUsersMixin
from ._parts._memberships import _AuthBridgeMembershipsMixin
from ._parts._sessions import _AuthBridgeSessionsMixin
from ._parts._refresh_tokens import _AuthBridgeRefreshTokensMixin
from ._parts._audit import _AuthBridgeAuditMixin
from ._parts._login_attempts import _AuthBridgeLoginAttemptsMixin
from ._parts._quotas import _AuthBridgeQuotasMixin
from ._parts._mfa import _AuthBridgeMfaMixin
from ._parts._user_groups import _AuthBridgeUserGroupsMixin
from ._parts._product_subscriptions import _AuthBridgeProductSubscriptionsMixin

class _AuthBridge(_AuthBridgeTenantsMixin, _AuthBridgeUsersMixin, _AuthBridgeMembershipsMixin, _AuthBridgeSessionsMixin, _AuthBridgeRefreshTokensMixin, _AuthBridgeAuditMixin, _AuthBridgeLoginAttemptsMixin, _AuthBridgeQuotasMixin, _AuthBridgeMfaMixin, _AuthBridgeUserGroupsMixin, _AuthBridgeProductSubscriptionsMixin):
    """Auth 域 PostgreSQL 桥。ADR-0230 Phase 1 — 方法分散在 _parts/ 各 mixin 中。"""

    def _require_db(self) -> None:
        if not _is_db():
            raise RuntimeError("AuthBridge 需要 STORAGE_BACKEND=postgres 与 DATABASE_URL")
