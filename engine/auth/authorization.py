"""
统一角色规范化与授权辅助。

修改前置条件:
- 角色判断相关改动需同步核对 `auth/middleware.py`、`auth/page_auth_middleware.py`、`api/auth_endpoints.py`。
- 前端若新增能力投影字段，需同步核对 `_partial_nav.html` 与 `settings_base.html` 的消费逻辑。

修改约束:
- 角色真相源只输出 canonical（Tenant 平面 + 扩展）：`owner/admin/pipeline_admin/editor/viewer/guest`。
- 兼容别名只能在本模块收口，禁止业务模块继续硬编码 `user->viewer` 或 `reviewer->viewer`。
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

# Tenant 成员关系（auth_memberships.role）允许出现的 canonical 集合（ADR-0031）
CANONICAL_ROLES: tuple[str, ...] = (
    "admin",
    "owner",
    "editor",
    "pipeline_admin",
    "viewer",
    "guest",
)
ROLE_ALIASES: dict[str, str] = {
    "user": "viewer",
    "member": "viewer",
    "reviewer": "viewer",
    "readonly": "viewer",
    "anonymous": "guest",
    # 美育创学 / 组织角色 → canonical
    "principal": "admin",
    "teacher": "editor",
    "head_teacher": "editor",
    "school_admin": "admin",
    "school_operator": "editor",
    "student": "viewer",
    "parent": "guest",
    "guardian": "viewer",
    "tenant_owner": "owner",
    # 课程开放平台角色 → canonical (ADR-0043)
    "platform_admin": "admin",
    "platform_reviewer": "viewer",
    "provider_admin": "admin",
    "provider_viewer": "viewer",
    # LTI 1.3 标准角色 → canonical (ADR-0084)
    "instructor": "editor",
    "administrator": "admin",
    "learner": "viewer",
    "contentdeveloper": "editor",
    "mentor": "viewer",
}
ROLE_DISPLAY_NAMES: dict[str, str] = {
    "owner": "租户所有者",
    "admin": "管理员",
    "pipeline_admin": "流水线管理员",
    "editor": "编辑者",
    "viewer": "查看者",
    "guest": "访客",
}
ROLE_HIERARCHY: dict[str, int] = {
    "guest": 10,
    "viewer": 50,
    "editor": 80,
    "pipeline_admin": 85,
    "admin": 100,
    "owner": 110,
}


def normalize_role(role: Optional[Any], default: str = "guest") -> str:
    if hasattr(role, "value"):
        role = getattr(role, "value")
    raw = str(role or "").strip().lower()
    if not raw:
        return default
    canonical = ROLE_ALIASES.get(raw, raw)
    if canonical in CANONICAL_ROLES:
        return canonical
    return default


def normalize_roles(roles: Optional[Iterable[Any]]) -> list[str]:
    if roles is None:
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for role in roles:
        canonical = normalize_role(role, default="")
        if not canonical or canonical in seen:
            continue
        seen.add(canonical)
        normalized.append(canonical)
    return normalized


def role_display_name(role: Optional[Any]) -> str:
    canonical = normalize_role(role)
    return ROLE_DISPLAY_NAMES.get(canonical, canonical or "访客")


def is_admin_role(role: Optional[Any]) -> bool:
    """租户「管理」能力：admin 与 owner 等价（与 ADR-0031 / ADR-0033 一致）。"""
    n = normalize_role(role)
    return n in ("admin", "owner")


def is_strict_tenant_admin_only(role: Optional[Any]) -> bool:
    """仅 true admin，不含 owner；仅在必须区分 owner 的管理路径使用。"""
    return normalize_role(role) == "admin"


def is_readonly_role(role: Optional[Any]) -> bool:
    return normalize_role(role) in {"viewer", "guest"}


def is_authenticated_role(role: Optional[Any]) -> bool:
    return normalize_role(role) != "guest"


def has_any_role(role: Optional[Any], allowed_roles: Optional[Iterable[Any]]) -> bool:
    allowed = set(normalize_roles(allowed_roles))
    if not allowed:
        return False
    return normalize_role(role) in allowed


def role_rank(role: Optional[Any]) -> int:
    return ROLE_HIERARCHY.get(normalize_role(role), 0)
