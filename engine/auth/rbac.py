"""SEC-RBAC-1: 用户级 RBAC 角色权限检查。"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, List

from fastapi import HTTPException, Request, status

from auth.authorization import normalize_role
from auth.role_feature_matrix import features_dict_for_role

logger = logging.getLogger(__name__)

# ============================================================
# 角色配置加载
# ============================================================
_CONFIG_PATH = Path("config/user_roles.json")
_roles_cache: Dict[str, Dict] | None = None
_default_role: str = "editor"
_FEATURE_PERMISSION_MAP: Dict[str, List[str]] = {
    "dashboard": ["dashboard:view"],
    "studio": ["studio:view", "workflow:read", "workflow:write"],
    "review": ["review:view", "review:read", "review:write"],
    "videos": ["videos:view", "video:read", "video:write"],
    "scheduler": ["scheduler:view", "dispatch:read", "dispatch:write", "monitor:read"],
    "lab": ["lab:view", "workflow:read", "workflow:write"],
    "settings-siqqis": ["settings:view", "monitor:read"],
    "settings-security": ["settings:security", "admin:manage"],
}


def _merge_feature_permissions(role: str, permissions: List[str]) -> List[str]:
    merged = list(permissions or [])
    if "*" in merged:
        return ["*"]
    feature_flags = features_dict_for_role(role)
    seen = set(merged)
    for feature_name, enabled in feature_flags.items():
        if not enabled:
            continue
        for permission in _FEATURE_PERMISSION_MAP.get(feature_name, []):
            if permission in seen:
                continue
            seen.add(permission)
            merged.append(permission)
    return merged


def _load_roles() -> Dict[str, Dict]:
    """加载角色配置（带懒缓存）。"""
    global _roles_cache, _default_role
    if _roles_cache is not None:
        return _roles_cache
    try:
        if _CONFIG_PATH.exists():
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            raw_roles = cfg.get("roles", {})
            normalized_roles: Dict[str, Dict] = {}
            for role_name, role_cfg in raw_roles.items():
                canonical = normalize_role(role_name, default="")
                if not canonical:
                    continue
                bucket = normalized_roles.setdefault(
                    canonical,
                    {"description": role_cfg.get("description") or canonical, "permissions": []},
                )
                bucket["permissions"] = _merge_feature_permissions(
                    canonical,
                    list(bucket.get("permissions", [])) + list((role_cfg or {}).get("permissions", [])),
                )
            _roles_cache = normalized_roles
            _default_role = normalize_role(cfg.get("default_role", "editor"), default="editor")
        else:
            logger.warning("SEC-RBAC-1: %s 不存在，使用内置默认角色", _CONFIG_PATH)
            _roles_cache = {
                "owner": {"description": "租户所有者", "permissions": ["*"]},
                "admin": {"description": "管理员", "permissions": ["*"]},
                "pipeline_admin": {
                    "description": "流水线管理员",
                    "permissions": [
                        "workflow:read", "workflow:write",
                        "review:read", "review:write", "monitor:read",
                    ],
                },
                "editor": {
                    "description": "编辑者",
                    "permissions": [
                        "workflow:read", "workflow:write",
                        "review:read", "review:write", "monitor:read",
                    ],
                },
                "viewer": {
                    "description": "查看者",
                    "permissions": ["workflow:read", "review:read", "monitor:read"],
                },
            }
        for role_name, role_cfg in list((_roles_cache or {}).items()):
            role_cfg["permissions"] = _merge_feature_permissions(
                role_name,
                list((role_cfg or {}).get("permissions", [])),
            )
    except Exception as exc:
        logger.error("SEC-RBAC-1: 加载角色配置失败: %s", exc)
        _roles_cache = {}
    return _roles_cache


def reload_roles() -> None:
    """强制重新加载角色配置（热更新时调用）。"""
    global _roles_cache
    _roles_cache = None
    _load_roles()


# ============================================================
# 权限检查
# ============================================================

def has_permission(role: str, permission: str) -> bool:
    """
    检查指定角色是否拥有某项权限。

    支持通配符 ``"*"`` — 拥有此项即视为拥有所有权限。

    Args:
        role: 角色名称（如 ``"admin"``、``"editor"``）
        permission: 权限标识（如 ``"workflow:write"``）

    Returns:
        True 表示拥有权限
    """
    canonical_role = normalize_role(role, default=_default_role)
    roles = _load_roles()
    role_cfg = roles.get(canonical_role)
    if role_cfg is None:
        logger.warning("SEC-RBAC-1: 未知角色 '%s'，拒绝权限", canonical_role)
        return False

    perms: List[str] = role_cfg.get("permissions", [])
    if "*" in perms:
        return True
    return permission in perms


def has_any_role_permission(roles: List[str], permission: str) -> bool:
    """任一角色拥有权限即通过（租户 + 用户组并集语义）。"""
    for r in roles or []:
        if has_permission(r, permission):
            return True
    return False


def get_permissions(role: str) -> List[str]:
    """获取角色的全部权限列表。"""
    roles = _load_roles()
    role_cfg = roles.get(normalize_role(role, default=_default_role), {})
    return list(role_cfg.get("permissions", []))


# ============================================================
# FastAPI 依赖
# ============================================================

def require_permission(permission: str):
    """
    FastAPI 依赖工厂：检查 ``request.state.user_role`` 是否拥有指定权限。

    用法::

        @app.get("/api/workflows", dependencies=[Depends(require_permission("workflow:read"))])
        async def list_workflows(): ...

    若无权限，返回 HTTP 403。
    """
    async def _check(request: Request):
        trs = getattr(request.state, "tenant_roles", None)
        tr = getattr(request.state, "tenant_role", None)
        ur = getattr(request.state, "user_role", None)
        if trs and isinstance(trs, list) and len(trs) > 0:
            canon = [normalize_role(x, default=_default_role) for x in trs]
            if has_any_role_permission(canon, permission):
                return
        else:
            role = normalize_role(tr or ur, default=_default_role)
            if has_permission(role, permission):
                return
        logger.warning(
            "SEC-RBAC-1: 权限拒绝 tenant_roles=%s tenant_role=%s permission=%s path=%s",
            trs, tr, permission, request.url.path,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"权限不足：需要 {permission}",
        )
    return _check
