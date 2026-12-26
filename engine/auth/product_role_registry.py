# D-FORMAT:v1
"""
产品域角色注册表 SSOT。

从 config/product_definition.yaml 加载各产品域的允许角色集合与显示名。
提供角色查询、显示名映射、产品域门禁校验。

修改前置条件:
- 角色规范化仍以 auth/authorization.py 的 CANONICAL_ROLES 为准。
- 本模块仅做产品域投影，不引入新的 canonical 角色。

修改约束:
- fail-open：未知 product_key 回退到全部 CANONICAL_ROLES（与 tenant_entitlements 一致）。
- 缓存 yaml 加载结果，进程内单例。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from auth.authorization import CANONICAL_ROLES, ROLE_DISPLAY_NAMES, ROLE_HIERARCHY

logger = logging.getLogger(__name__)

_YAML_PATH = Path(__file__).resolve().parents[1] / "config" / "product_definition.yaml"

_LOCK = threading.Lock()
_CACHE: Optional[Dict[str, Any]] = None


def _load() -> Dict[str, Any]:
    """加载并缓存 product_definition.yaml 的 products 节。"""
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    with _LOCK:
        if _CACHE is not None:
            return _CACHE
        try:
            with open(_YAML_PATH, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            _CACHE = data.get("products", {})
        except Exception as e:
            logger.warning("product_role_registry: failed to load yaml: %s", e)
            _CACHE = {}
        return _CACHE


def _resolve_canonical(role_name: str, role_def: Dict[str, Any]) -> str:
    """返回角色的 canonical 名：优先取 role_def['canonical']，否则取 role_name 本身。"""
    return role_def.get("canonical") or role_name


def get_roles_for_product(product_key: str) -> List[Dict[str, Any]]:
    """返回产品域允许的角色列表（含 display_name / canonical / hierarchy）。

    未知 product_key 回退到全部 CANONICAL_ROLES。
    """
    products = _load()
    product = products.get(product_key)
    if not product or "roles" not in product:
        # fail-open: 返回全部 canonical 角色
        return [
            {
                "name": r,
                "canonical": r,
                "display_name": ROLE_DISPLAY_NAMES.get(r, r),
                "hierarchy": ROLE_HIERARCHY.get(r, 0),
            }
            for r in CANONICAL_ROLES
        ]

    result: List[Dict[str, Any]] = []
    for role_name, role_def in product["roles"].items():
        canonical = _resolve_canonical(role_name, role_def)
        result.append({
            "name": role_name,
            "canonical": canonical,
            "display_name": role_def.get("display_name", ROLE_DISPLAY_NAMES.get(canonical, canonical)),
            "hierarchy": role_def.get("hierarchy", ROLE_HIERARCHY.get(canonical, 0)),
        })
    # 按 hierarchy 降序排列
    result.sort(key=lambda r: r["hierarchy"], reverse=True)
    return result


def get_allowed_canonical_roles(product_key: str) -> set[str]:
    """返回产品域允许的 canonical 角色集合。"""
    return {r["canonical"] for r in get_roles_for_product(product_key)}


def get_display_name(product_key: str, canonical_role: str) -> str:
    """返回产品域下某 canonical 角色的显示名。

    若产品域有多个 domain-role 映射到同一 canonical（如 head_teacher 和 teacher
    都映射 editor），返回第一个匹配的 display_name。
    """
    products = _load()
    product = products.get(product_key)
    if product and "roles" in product:
        for role_name, role_def in product["roles"].items():
            if _resolve_canonical(role_name, role_def) == canonical_role:
                return role_def.get("display_name", ROLE_DISPLAY_NAMES.get(canonical_role, canonical_role))
    return ROLE_DISPLAY_NAMES.get(canonical_role, canonical_role)


def get_all_display_names(product_key: str, canonical_role: str) -> List[str]:
    """返回产品域下映射到同一 canonical 的所有显示名列表。

    例：edu-center + "editor" → ["班主任", "教师"]
    """
    products = _load()
    product = products.get(product_key)
    if not product or "roles" not in product:
        return [ROLE_DISPLAY_NAMES.get(canonical_role, canonical_role)]

    names: List[str] = []
    for role_name, role_def in product["roles"].items():
        if _resolve_canonical(role_name, role_def) == canonical_role:
            dn = role_def.get("display_name", ROLE_DISPLAY_NAMES.get(canonical_role, canonical_role))
            if dn not in names:
                names.append(dn)
    return names or [ROLE_DISPLAY_NAMES.get(canonical_role, canonical_role)]


def validate_role_for_product(product_key: str, role: str) -> bool:
    """校验 role（canonical 或 domain 名）是否属于产品域的允许集合。

    fail-open：未知 product_key 允许所有 canonical 角色。
    """
    products = _load()
    product = products.get(product_key)
    if not product or "roles" not in product:
        # fail-open
        from auth.authorization import normalize_role
        return normalize_role(role, "") in CANONICAL_ROLES

    for role_name, role_def in product["roles"].items():
        canonical = _resolve_canonical(role_name, role_def)
        if role_name == role or canonical == role:
            return True
    return False


def get_product_for_tenant(tenant_id: str) -> Optional[str]:
    """通过 auth_tenant_product_subscriptions 查询租户对应的 product_key。

    返回 None 表示未找到（调用方应 fail-open）。
    """
    try:
        from database.storage_bridge import storage
        if not getattr(storage, "is_db", False):
            return None
        rows = storage.auth_domain.list_product_subscriptions(tenant_id)
        for row in rows or []:
            if row.get("enabled", True):
                return str(row.get("product_key", ""))
    except Exception as e:
        logger.debug("get_product_for_tenant(%s): %s", tenant_id, e)
    return None


def validate_role_for_tenant(tenant_id: str, role: str) -> bool:
    """校验 role 是否属于租户对应产品域的允许集合。

    若找不到 product_key，fail-open 回退到全局校验。
    """
    product_key = get_product_for_tenant(tenant_id)
    if not product_key:
        # fail-open: 回退到全局 canonical 校验
        from auth.authorization import normalize_role
        return normalize_role(role, "") in CANONICAL_ROLES
    return validate_role_for_product(product_key, role)


def to_api_response(product_key: str) -> Dict[str, Any]:
    """返回适合 API 响应的结构。"""
    roles = get_roles_for_product(product_key)
    return {
        "product_key": product_key,
        "roles": roles,
    }
