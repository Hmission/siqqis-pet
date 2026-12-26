# D-FORMAT:v1
"""AUTH_BACKEND 灰度：json | dual | pg"""

import os
from typing import Literal

AuthBackendMode = Literal["json", "dual", "pg"]


def get_auth_backend() -> AuthBackendMode:
    raw = (os.getenv("AUTH_BACKEND") or "json").strip().lower()
    if raw in ("json", "dual", "pg"):
        return raw  # type: ignore[return-value]
    return "json"


def is_pg_primary() -> bool:
    return get_auth_backend() in ("dual", "pg")


def is_dual_write() -> bool:
    return get_auth_backend() == "dual"
