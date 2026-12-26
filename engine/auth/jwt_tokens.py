# D-FORMAT:v1
"""JWT access / refresh 辅助（access 短、refresh 仅存 hash 于 DB）。"""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from utils.secret_resolver import resolve_secret_value

try:
    import jwt

    _HAS_JWT = True
except ImportError:
    jwt = None  # type: ignore[assignment]
    _HAS_JWT = False


def _secret() -> str:
    primary = (os.getenv("JWT_SECRET") or "").strip()
    if primary:
        return primary
    secondary = (os.getenv("SIQQIS_JWT_SECRET") or "").strip()
    if secondary:
        return secondary
    return resolve_secret_value(
        "JWT_SECRET",
        purpose="JWT signing secret",
        allow_dev_fallback=True,
    )


def _access_ttl_minutes() -> int:
    raw = (os.getenv("JWT_ACCESS_TTL_MINUTES") or "15").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return 15


def _refresh_ttl_days() -> int:
    raw = (os.getenv("JWT_REFRESH_TTL_DAYS") or "30").strip()
    try:
        return max(1, int(raw))
    except ValueError:
        return 30


def mint_access_token(
    *,
    user_id: str,
    session_id: str,
    tenant_id: Optional[str],
    tenant_roles: Optional[list],
    platform_role: Optional[str] = None,
    group_claims: Optional[list] = None,
    auth_mode: Optional[str] = None,
) -> str:
    if not _HAS_JWT:
        raise RuntimeError("PyJWT 未安装，请 pip install PyJWT")
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=_access_ttl_minutes())
    payload: Dict[str, Any] = {
        "sub": user_id,
        "sid": session_id,
        "tid": tenant_id,
        "roles": tenant_roles or [],
        "pr": platform_role or "user",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "typ": "access",
    }
    if auth_mode:
        payload["am"] = auth_mode
    if group_claims:
        payload["grps"] = group_claims
        # 与规划文档一致：前端展示用（鉴权仍以 roles 为准）
        payload["groups"] = group_claims
    return jwt.encode(payload, _secret(), algorithm="HS256")


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    if not _HAS_JWT:
        return None
    try:
        return jwt.decode(token, _secret(), algorithms=["HS256"])
    except Exception:
        return None


def is_likely_jwt(bearer_token: str) -> bool:
    t = (bearer_token or "").strip()
    if not t:
        return False
    parts = t.split(".")
    return len(parts) == 3 and len(t) > 40


def new_refresh_token_value() -> str:
    return secrets.token_urlsafe(48)


def refresh_token_hash(raw: str) -> str:
    import hashlib

    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def refresh_expires_at_iso() -> str:
    exp = datetime.now(timezone.utc) + timedelta(days=_refresh_ttl_days())
    return exp.isoformat()


def compute_device_fingerprint(*, user_agent: Optional[str], ip_address: Optional[str]) -> str:
    """
    设备指纹 = sha256(ua|ip)。
    目的：即便 refresh_token 被窃，异设备使用时 device_fingerprint 不一致，
    会被 rotate 链检测逻辑识别为可疑（不阻断，但记审计）。
    """
    import hashlib

    ua = (user_agent or "").strip()[:512]
    ip = (ip_address or "").strip()[:128]
    return hashlib.sha256(f"{ua}|{ip}".encode("utf-8")).hexdigest()[:32]
