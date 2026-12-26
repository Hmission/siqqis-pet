"""
auth/billing_visibility.py — 用户计费可见性规则

决定某用户是否应在 UI 上看到余额胶囊 / 充值引导 / 计费页面。
SSOT: config/billing_group_settings.json

规则优先级（从高到低）：
1. guest / anonymous → 始终 False
2. user 所在的任一 group slug 在 billing_disabled_groups → False
3. billing_enabled_for_all_non_guest=true → True（默认）
4. 否则 → False

Admin 可通过 PUT /api/admin/billing/group-settings 管理 billing_disabled_groups。
"""

from __future__ import annotations

import json
import os
from typing import List, Optional

_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "config",
    "billing_group_settings.json",
)

_GUEST_ROLES = {"guest", "anonymous", ""}


def _load_settings() -> dict:
    try:
        with open(_CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"billing_enabled_for_all_non_guest": True, "billing_disabled_groups": []}


def get_billing_visible(user_role: Optional[str], group_slugs: Optional[List[str]] = None) -> bool:
    """
    Return True if the user should see billing UI (balance badge, topup modal, etc.).
    """
    role = (user_role or "").lower().strip()
    if role in _GUEST_ROLES:
        return False

    settings = _load_settings()
    disabled_groups: List[str] = settings.get("billing_disabled_groups") or []

    if disabled_groups and group_slugs:
        disabled_set = set(disabled_groups)
        for slug in (group_slugs or []):
            if slug and slug in disabled_set:
                return False

    return bool(settings.get("billing_enabled_for_all_non_guest", True))


def save_settings(billing_disabled_groups: List[str]) -> None:
    """Persist updated billing group settings. Admin-only; caller must verify authorization."""
    current = _load_settings()
    current["billing_disabled_groups"] = list(billing_disabled_groups)
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)


def get_all_settings() -> dict:
    return _load_settings()
