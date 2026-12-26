# D-FORMAT:v1
"""
租户内「成员角色 ∪ 用户组角色」并集，映射到 canonical RBAC 角色。

组内角色 maintainer/member/observer → editor/viewer/guest（用于与 user_roles.json 对齐）。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from auth.authorization import ROLE_HIERARCHY, normalize_role, normalize_roles

logger = logging.getLogger(__name__)

# 组内角色 → 与租户 RBAC 对齐的 canonical 角色
GROUP_ROLE_TO_CANONICAL: Dict[str, str] = {
    "maintainer": "editor",
    "member": "viewer",
    "observer": "guest",
}


def _map_group_role(raw: Optional[str]) -> str:
    r = (raw or "member").strip().lower()
    return GROUP_ROLE_TO_CANONICAL.get(r, GROUP_ROLE_TO_CANONICAL.get("member", "viewer"))


def _parse_ts(v: Any) -> Optional[datetime]:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


def _membership_role_respecting_lifecycle(m: Optional[Dict[str, Any]]) -> str:
    """K10 · membership 行若不在有效窗口或非 active · 基础角色视为 viewer。"""
    if not m:
        return "viewer"
    try:
        from utils.env_flags import env_truthy

        if not env_truthy("SIQQIS_MEMBERSHIP_EXPIRE_DOWNGRADE", default=True):
            return normalize_role(m.get("role"), default="viewer")
        state = str(m.get("lifecycle_state") or "active").lower()
        now = datetime.now(timezone.utc)
        vf = _parse_ts(m.get("valid_from"))
        vu = _parse_ts(m.get("valid_until"))
        if vf and vf.tzinfo is None:
            vf = vf.replace(tzinfo=timezone.utc)
        if vu and vu.tzinfo is None:
            vu = vu.replace(tzinfo=timezone.utc)
        active_window = (vf is None or now >= vf) and (vu is None or now < vu)
        if state != "active" or not active_window:
            return "viewer"
    except Exception:
        return normalize_role(m.get("role"), default="viewer")
    return normalize_role(m.get("role"), default="viewer")


def strongest_role(roles: List[str]) -> str:
    """并集中取权限层级最高者（用于单一 tenant_role 展示）。"""
    best = "guest"
    for r in roles:
        c = normalize_role(r, default="guest")
        if ROLE_HIERARCHY.get(c, 0) > ROLE_HIERARCHY.get(best, 0):
            best = c
    return best


def effective_tenant_roles_union(
    user_id: str, tenant_id: Optional[str]
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """
    返回 (canonical 角色并集列表, 前端展示用 groups claim)。

    无 PG / 表未迁移时降级为仅 membership 角色。
    """
    if not tenant_id:
        return [], []

    try:
        from database.storage_bridge import storage

        if not storage.is_db:
            return [], []

        ad = storage.auth_domain
        m = ad.get_membership(tenant_id, user_id)
        base = _membership_role_respecting_lifecycle(m)

        try:
            grows = ad.list_group_roles_for_user(tenant_id, user_id)
        except Exception as exc:
            logger.debug("list_group_roles_for_user 降级: %s", exc)
            grows = []

        mapped = [_map_group_role(x.get("group_role")) for x in grows]
        union = normalize_roles([base] + mapped)
        if not union:
            union = [base]

        claims = [
            {"id": x.get("group_id"), "role": x.get("group_role")}
            for x in grows
            if x.get("group_id")
        ]
        return union, claims
    except Exception as exc:
        logger.debug("effective_tenant_roles_union: %s", exc)
        return [], []


def effective_roles_for_jwt(
    user_id: str, tenant_id: Optional[str], fallback_user_role: Optional[str]
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """供登录 / refresh / switch-tenant 签发 JWT。

    波 C-4 · ADR-0013：fallback 改 **viewer 硬默认** · 不再读入参 fallback_user_role。

    原因：fallback_user_role 的来源是 `user.role`（或 mids[0].get("role")）· 这正是
    V14-E 事故的漂值根源。如果某 user 在某 tenant 没有 membership · 绝不能让上游
    传入的漂值当作 JWT 的 roles · 否则会签出一个 "admin" token 给一个实际没任何
    membership 的用户（最坏情况）。

    契约变更：
      · 有 membership ∪ group_roles → 走 union（与之前一致）
      · 无任何 tenant 绑定 → 硬降 viewer · 不论 fallback_user_role 是啥
      · fallback_user_role 入参保留 · 防签名爆裂 · 但不再参与计算（deprecated kwarg）
    """
    roles, claims = effective_tenant_roles_union(user_id, tenant_id)
    if roles:
        try:
            from observability.prom_metrics import record_effective_role_union_size

            record_effective_role_union_size(len(roles))
        except Exception:
            pass
        return roles, claims

    # 波 C-4 · 硬默认 viewer · 不再信任 fallback_user_role
    # 这里不读 fallback_user_role 参数 · 留着只是为了向后兼容接口签名
    logger.warning(
        "effective_roles_for_jwt[ADR-0013 C-4]: user=%s tenant=%s 无 membership · "
        "JWT 硬降 viewer · 原 fallback_user_role=%r 已忽略",
        user_id,
        tenant_id,
        fallback_user_role,
    )
    try:
        import observability.prom_metrics as _pm
        _pm.record_effective_role_union_size(1)
        _pm.record_effective_role_fallback_hit(user_id=user_id, tenant_id=tenant_id or "")
    except Exception:
        # metric 未注册时跳过 · 不阻断签发
        pass
    return ["viewer"], []
