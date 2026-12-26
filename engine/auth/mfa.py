# D-FORMAT:v1
"""
TOTP MFA（可选依赖 pyotp）+ Fernet 信封加密存储 MFA 秘钥。

存储格式（auth_mfa_factors.secret_enc TEXT）：
- 历史格式：base32 明文（`JBSWY3DPEB...`）
- 新格式：`fernet:v1:<fernet-token>`
- `decrypt_secret_from_storage()` 透明兼容两者；一旦用户下一次 verify
  成功就会被升级到新格式（由 api/auth_endpoints.mfa_verify 负责）。

主密钥来源（按优先级）：
1. 环境变量 `AUTH_MFA_KEY`（base64-urlsafe Fernet key，32 字节解码后）
2. 环境变量 `AUTH_MFA_KEY_PASSPHRASE`（任意长度，PBKDF2-HMAC-SHA256 派生）
3. 开发/测试回退：从 `JWT_SECRET` 派生（仅非生产环境）

生产 preflight 会把 `AUTH_MFA_KEY` 列为硬约束（见 scripts/preflight_auth.py）。
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

try:
    import pyotp

    _HAS_PYOTP = True
except ImportError:
    pyotp = None  # type: ignore[assignment]
    _HAS_PYOTP = False

try:
    from cryptography.fernet import Fernet, InvalidToken
    _HAS_FERNET = True
except ImportError:
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment,misc]
    _HAS_FERNET = False


# ─────────────────────────  TOTP 基础  ─────────────────────────


def totp_available() -> bool:
    return _HAS_PYOTP


def generate_totp_secret() -> str:
    if not _HAS_PYOTP:
        raise RuntimeError("pyotp 未安装，无法启用 TOTP。pip install pyotp")
    return pyotp.random_base32()


def build_provisioning_uri(*, secret: str, email: str, issuer: str = "OneTake") -> str:
    if not _HAS_PYOTP:
        raise RuntimeError("pyotp 未安装")
    return pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name=issuer)


def verify_totp(secret: str, code: str, *, valid_window: int = 1) -> bool:
    if not _HAS_PYOTP:
        return False
    try:
        return bool(pyotp.TOTP(secret).verify(code, valid_window=valid_window))
    except Exception as e:
        logger.warning("TOTP verify error: %s", e)
        return False


# ─────────────────────────  Fernet 信封  ─────────────────────────


_FERNET_PREFIX = "fernet:v1:"
_cached_fernet: Optional["Fernet"] = None


def _env_is_prod() -> bool:
    return (os.getenv("ENVIRONMENT") or "").strip().lower() in ("production", "prod")


def _derive_key_from_passphrase(passphrase: str, salt: bytes = b"onetake-mfa-v1") -> bytes:
    """PBKDF2 派生一把 Fernet 主密钥。salt 固定在代码中（非随机），配合
    passphrase 高熵可接受；真正强随机密钥请走 AUTH_MFA_KEY。"""
    derived = hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=32
    )
    return base64.urlsafe_b64encode(derived)


def _load_fernet() -> Optional["Fernet"]:
    """Lazy + memo；缺 cryptography 返回 None（mfa 降级为明文 base32）。"""
    global _cached_fernet
    if _cached_fernet is not None:
        return _cached_fernet
    if not _HAS_FERNET:
        return None

    raw_key = (os.getenv("AUTH_MFA_KEY") or "").strip()
    if raw_key:
        try:
            key = raw_key.encode("ascii") if isinstance(raw_key, str) else raw_key
            _cached_fernet = Fernet(key)
            return _cached_fernet
        except Exception as e:
            logger.warning("AUTH_MFA_KEY 无效（应为 base64url 32B Fernet key）: %s", e)

    passphrase = os.getenv("AUTH_MFA_KEY_PASSPHRASE", "").strip()
    if passphrase:
        _cached_fernet = Fernet(_derive_key_from_passphrase(passphrase))
        return _cached_fernet

    if _env_is_prod():
        return None

    jwt_secret = os.getenv("JWT_SECRET", "").strip()
    if jwt_secret and len(jwt_secret) >= 16:
        logger.warning(
            "AUTH_MFA_KEY 未设置，开发环境下从 JWT_SECRET 派生 MFA 主密钥；"
            "生产必须显式设置 AUTH_MFA_KEY。"
        )
        _cached_fernet = Fernet(_derive_key_from_passphrase("mfa:" + jwt_secret))
        return _cached_fernet

    return None


def mfa_key_available() -> bool:
    """供 preflight / 健康检查读取。"""
    return _load_fernet() is not None


def encrypt_secret_for_storage(raw: str) -> str:
    """
    新写入统一走 Fernet；缺 key / cryptography 时降级返回原值（兼容旧数据）。
    """
    if not raw:
        return raw
    f = _load_fernet()
    if f is None:
        return raw
    token = f.encrypt(raw.encode("utf-8")).decode("ascii")
    return _FERNET_PREFIX + token


def decrypt_secret_from_storage(stored: str) -> str:
    """
    读取时透明解密：
    - 带 `fernet:v1:` 前缀 → 解密返回明文 base32
    - 否则视为历史 base32 明文，原样返回
    解密失败抛 ValueError，调用方应按“secret 损坏”处理。
    """
    if not stored:
        return stored
    if not stored.startswith(_FERNET_PREFIX):
        return stored
    f = _load_fernet()
    if f is None:
        raise ValueError(
            "存在 Fernet 加密的 MFA secret，但未提供 AUTH_MFA_KEY（或 cryptography 未安装）"
        )
    token = stored[len(_FERNET_PREFIX):]
    try:
        return f.decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as e:
        raise ValueError(f"MFA secret 解密失败（密钥轮换/损坏）: {e}") from e


def needs_reencrypt(stored: str) -> bool:
    """旧格式（无前缀）或空 → 下次 verify 后应重写。"""
    return bool(stored) and not stored.startswith(_FERNET_PREFIX)


def admin_must_use_mfa(platform_role: str) -> bool:
    return str(platform_role or "").lower() in ("super_admin", "admin")
