"""Shared secret resolution policy for runtime components.

Rules:
- Production must provide explicit secrets via environment/config center.
- Development/test may use a derived fallback only when `SIQQIS_DEV_SECRET_SEED`
  is configured, so no plaintext default secret is baked in source code.
"""

from __future__ import annotations

import hashlib
import logging
import os

logger = logging.getLogger(__name__)

_DEV_ENV_VALUES = {"dev", "development", "test", "testing", "local"}


def is_dev_runtime() -> bool:
    env = (os.getenv("ENVIRONMENT") or os.getenv("SIQQIS_ENV") or "").strip().lower()
    if env in _DEV_ENV_VALUES:
        return True
    return bool(os.getenv("PYTEST_CURRENT_TEST"))


def _derive_dev_secret(seed: str, env_name: str, purpose: str) -> str:
    material = f"{seed}|{env_name}|{purpose}|onetake-dev-fallback-v1"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def resolve_secret_value(
    env_name: str,
    *,
    purpose: str,
    allow_dev_fallback: bool = True,
) -> str:
    raw = (os.getenv(env_name) or "").strip()
    if raw:
        return raw
    if allow_dev_fallback and is_dev_runtime():
        seed = (os.getenv("SIQQIS_DEV_SECRET_SEED") or "").strip()
        if seed:
            logger.warning(
                "%s 未设置，使用 SIQQIS_DEV_SECRET_SEED 派生开发密钥（仅开发/测试）",
                env_name,
            )
            return _derive_dev_secret(seed, env_name, purpose)
    raise RuntimeError(
        f"{env_name} 未设置；请通过环境变量或配置中心注入。"
        " 开发环境如需临时派生，请设置 SIQQIS_DEV_SECRET_SEED。"
    )
