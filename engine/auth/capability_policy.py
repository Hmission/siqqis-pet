"""
统一能力投影与页面访问策略。

修改前置条件:
- 设置页或页面门禁改动需同步核对 `api/auth_endpoints.py`、`api/settings_router.py`、`auth/page_auth_middleware.py`。
- 功能矩阵改动需同步核对 `auth/role_feature_matrix.py` 与 `config/access_control.json`。

修改约束:
- 本模块是 settings/page capability 的单一事实源，禁止其他模块再手写 settings page 列表。
- 角色只使用 canonical（Tenant 平面，见 auth/authorization.CANONICAL_ROLES）。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from auth.authorization import (
    is_admin_role,
    is_readonly_role,
    normalize_role,
    normalize_roles,
)
from auth.rbac import get_permissions
from auth.role_feature_matrix import features_dict_for_role


SETTINGS_PAGE_RULES: Dict[str, Dict[str, Any]] = {
    "siqqis": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    "events": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    "trace": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    "api": {"roles": ["admin"]},
    "governance": {"roles": ["admin"]},
    "plana-governance": {"roles": ["admin"]},
    "aigc-labeling": {"roles": ["admin"]},
    "data": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    "database": {"roles": ["admin"]},
    "notifications": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    "kg": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    "dna": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    # 2026-04-22 · 攻性防壁独立管理中心（非弹窗、非硅炁内嵌；admin-only · 高危武器台账）
    "firewall": {"roles": ["admin"]},
    # v1.4 · G33 · 合判反馈专页（仍 admin-only · 与主 firewall 页权限对齐）
    "firewall-correlation-feedback": {"roles": ["admin"]},
    # V13 Phase 2b-β：security 已完全吸收入 people（走 _ABSORBED_PAGES 301），此处无需条目
    # 历史旧入口 admin-tenants / tenant-members / user-groups 同理（保留条目仅为向后兼容 301 旧链路）
    "account": {"roles": ["admin", "editor", "viewer", "guest"]},
    "admin-tenants": {"roles": ["admin"]},
    "tenant-members": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    "user-groups": {"roles": ["admin"]},
    # V13 Phase 2b-β · 人与组统一入口（五 tab：成员·租户·用户池·角色权限·设备审批）
    #   注：editor 角色可访问页面骨架，但用户池/角色/设备三 tab 的 API 端点由后端 RBAC 强制 admin-only，
    #        前端 UI 会显示加载失败；Phase 2c 计划补 tab 级 capability gating（隐藏 editor 不可用 tab）
    "people": {"roles": ["admin", "owner", "editor", "pipeline_admin"]},
    # V13 Phase 2a · 主权补录独立页（历史项目/任务/调度认领）
    "sovereignty-claim": {"roles": ["admin"]},
    # Phase 2 W2-front · 计费控制台（admin/owner/editor · 查看用量/余额/预算不设管理员锁，调价/审批仍 admin-only）
    "billing-usage": {"roles": ["admin", "owner", "editor"]},
    # 三链路 Link A · 本地管理员用量控制台（超级管理员专用）
    "billing-local-admin": {"roles": ["admin", "owner"]},
    # 在线用户状态查看（管理员可看本租户，系统管理员通过 API 分流看全量）
    "online-users": {"roles": ["admin", "owner"]},
    # ADR-0084 · 课程外部 SSO 入口 · 公开可访问
    "course-external-entry": {"roles": ["admin", "owner", "editor", "pipeline_admin", "viewer", "guest"]},
}

PAGE_ROUTE_RULES: Dict[str, List[str]] = {
    "/lab": ["admin", "editor"],
    "/monitor": ["admin"],
    "/aisy": ["admin"],
    "/courses/market": ["school_admin", "school_operator", "teacher", "parent", "platform_admin"],
    "/courses/provider": ["provider_admin", "provider_viewer", "platform_admin"],
    "/courses/ops": ["platform_admin", "platform_reviewer"],
    "/courses/learn": ["student", "guardian", "teacher", "platform_admin"],
    "/courses/external/entry": ["admin", "owner", "editor", "pipeline_admin", "viewer", "guest"],
}


def get_settings_permissions() -> Dict[str, List[str]]:
    return {
        page_id: normalize_roles(rule.get("roles"))
        for page_id, rule in SETTINGS_PAGE_RULES.items()
    }


def get_accessible_settings_pages(role: Any) -> List[str]:
    canonical_role = normalize_role(role, default="guest")
    pages: List[str] = []
    for page_id, allowed_roles in get_settings_permissions().items():
        if canonical_role in allowed_roles:
            pages.append(page_id)
    return pages


def can_access_settings_page(role: Any, page_id: str) -> bool:
    allowed_roles = get_settings_permissions().get(str(page_id or "").strip(), [])
    return normalize_role(role, default="guest") in allowed_roles


def get_page_role_permissions() -> Dict[str, List[str]]:
    return {
        path_prefix: normalize_roles(roles)
        for path_prefix, roles in PAGE_ROUTE_RULES.items()
    }


def get_required_roles_for_path(path: str) -> List[str] | None:
    normalized_path = str(path or "").strip()
    for path_prefix, roles in get_page_role_permissions().items():
        if normalized_path.startswith(path_prefix):
            return roles
    return None


def can_access_module(tenant_id: Optional[str], module_id: str) -> bool:
    """K9 · 在角色能力之前叠租户模块 entitlement。"""
    try:
        from services.tenant_entitlements import is_module_enabled

        return is_module_enabled(tenant_id, module_id)
    except Exception:
        # 默认 fail-open；是否 fail-closed 由 service 内 env 开关统一控制
        return True


def build_capabilities_payload(role: Any, tenant_id: Optional[str] = None) -> Dict[str, Any]:
    canonical_role = normalize_role(role, default="guest")
    features = features_dict_for_role(canonical_role)
    try:
        from services.tenant_entitlements import module_feature_overlay

        features = module_feature_overlay(tenant_id, features)
    except Exception:
        pass
    accessible_settings_pages = get_accessible_settings_pages(canonical_role)
    return {
        "role": canonical_role,
        "permissions": get_permissions(canonical_role),
        "features": features,
        "is_admin": is_admin_role(canonical_role),
        "is_readonly": is_readonly_role(canonical_role),
        "can_access_settings": canonical_role
        in {"admin", "owner", "editor", "pipeline_admin", "viewer"},
        "task_visibility_scope": "all" if is_admin_role(canonical_role) else "owned_or_shared",
        "accessible_settings_pages": accessible_settings_pages,
    }


def capability_names_for_role(role: Any) -> Iterable[str]:
    return tuple(
        key for key, enabled in build_capabilities_payload(role).get("features", {}).items() if enabled
    )
