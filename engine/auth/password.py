# D-FORMAT:v1
"""密码哈希：argon2id（新）与 legacy sha256 校验与透明升级。"""

from __future__ import annotations

import hashlib
import logging
import os
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError

    _ph = PasswordHasher()
    _HAS_ARGON2 = True
except ImportError:
    _ph = None  # type: ignore[assignment]
    _HAS_ARGON2 = False


def hash_password_plain(password: str) -> Tuple[str, str]:
    """返回 (hash, algo)。新用户默认 argon2id。"""
    if _HAS_ARGON2 and os.getenv("AUTH_FORCE_LEGACY_SHA256", "").lower() not in ("1", "true", "yes"):
        try:
            from observability.prom_metrics import Argon2Timer  # type: ignore
            with Argon2Timer():
                return _ph.hash(password), "argon2id"
        except Exception:
            return _ph.hash(password), "argon2id"
    return hashlib.sha256(password.encode("utf-8")).hexdigest(), "sha256"


def verify_password(password: str, stored_hash: str, algo: Optional[str]) -> bool:
    """校验密码；algo 为 None 时按 64 位 hex 推断为 sha256。"""
    a = (algo or "").strip().lower()
    if a == "argon2id" and _HAS_ARGON2:
        try:
            try:
                from observability.prom_metrics import Argon2Timer  # type: ignore
                with Argon2Timer():
                    _ph.verify(stored_hash, password)
            except Exception:
                _ph.verify(stored_hash, password)
            return True
        except VerifyMismatchError:
            return False
        except Exception as e:
            logger.warning("argon2 verify error: %s", e)
            return False
    # legacy sha256 (hex digest)
    return hashlib.sha256(password.encode("utf-8")).hexdigest() == stored_hash


def should_upgrade_hash(algo: Optional[str]) -> bool:
    a = (algo or "sha256").strip().lower()
    return a == "sha256" and _HAS_ARGON2


def upgrade_hash_if_needed(password: str, stored_hash: str, algo: Optional[str]) -> Optional[Tuple[str, str]]:
    """
    若当前为 legacy sha256 且校验通过，返回新的 (argon2_hash, 'argon2id')；
    否则返回 None。
    """
    if not should_upgrade_hash(algo):
        return None
    if hashlib.sha256(password.encode("utf-8")).hexdigest() != stored_hash:
        return None
    if not _HAS_ARGON2:
        return None
    return _ph.hash(password), "argon2id"
