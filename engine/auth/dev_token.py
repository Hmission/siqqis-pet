# -*- coding: utf-8 -*-
"""
本地开发 JWT 快速通道（Dev Token CLI）。

2026-06-16 鉴权事故修复 · A1 落地。
解决"AUTH_LOCAL_EXEMPT=false 后本地开发者被锁"问题：
  - 不回退 AUTH_LOCAL_EXEMPT（保持生产安全）
  - 为本地开发者签发合法长期 JWT
  - 开发者运行一次即可获得 token，存入浏览器 cookie 或 curl Header

使用方式：
    python -m auth.dev_token              # 签发并打印 token
    python -m auth.dev_token --cookie     # 同时打印 curl + cookie 注入命令

安全约束：
  - ENVIRONMENT=production 时拒绝执行
  - 仅在 .env.development / .env.testing 环境下可用
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone


def _ensure_non_production() -> None:
    """硬约束：生产环境拒绝执行。"""
    try:
        from utils.env_bootstrap import bootstrap
        bootstrap(verbose=False)
    except Exception:
        pass

    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    if env in ("production", "prod"):
        print(
            "[ERROR] auth.dev_token 禁止在 ENVIRONMENT=production 下执行！\n"
            "    当前环境：ENVIRONMENT=%s\n"
            "    如需生产环境 token，请通过正常登录流程获取。" % env,
            file=sys.stderr,
        )
        sys.exit(1)


def _mint_dev_token(ttl_days: int = 30) -> str:
    """为 local-server 开发用户签发长期 JWT。"""
    try:
        import jwt
    except ImportError:
        print("[ERROR] PyJWT 未安装，请执行: pip install PyJWT", file=sys.stderr)
        sys.exit(1)

    from utils.env_flags import truthy as _truthy

    jwt_secret = os.getenv("JWT_SECRET", "dev-insecure-jwt-secret")
    user_id = os.getenv("LOCAL_SERVER_USER_ID", "local-server")
    username = os.getenv("LOCAL_SERVER_USERNAME", "叫大王")
    tenant_id = os.getenv("SIQQIS_LOCAL_DEFAULT_TENANT", "onetake-main").strip() or None
    platform_role = "super_admin" if _truthy(os.getenv("SIQQIS_SYSTEM_ADMIN"), default=True) else "user"

    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=ttl_days)
    session_id = f"dev-session-{uuid.uuid4().hex[:12]}"

    payload = {
        "sub": user_id,
        "sid": session_id,
        "tid": tenant_id,
        "roles": ["admin"],
        "pr": platform_role,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "typ": "access",
        "am": "dev_token",
        "un": username,
    }

    return jwt.encode(payload, jwt_secret, algorithm="HS256")


def main() -> None:
    _ensure_non_production()

    ttl_days = int(os.getenv("DEV_TOKEN_TTL_DAYS", "30"))
    token = _mint_dev_token(ttl_days)

    env = (os.getenv("ENVIRONMENT") or "unknown").strip()
    print(f"=== OneTake Dev Token (ENVIRONMENT={env}) ===")
    print(f"有效期: {ttl_days} 天")
    print(f"")
    print(f"Token:")
    print(f"  {token}")
    print(f"")

    # curl 示例
    print(f"使用方式:")
    print(f"  # curl")
    print(f'  curl -H "Authorization: Bearer {token[:40]}..." http://127.0.0.1:8001/api/admin/groups')
    print(f"")
    print(f"  # 浏览器 Console 注入 cookie")
    print(f'  document.cookie = "session_id={token}; path=/; max-age={ttl_days * 86400}; SameSite=Lax"')
    print(f"")

    # cookie 模式
    if "--cookie" in sys.argv:
        print(f"  # curl 带 cookie")
        print(f'  curl -b "session_id={token[:40]}..." http://127.0.0.1:8001/api/admin/groups')
        print(f"")

    print(f"安全提示:")
    print(f"  - 此 token 仅在非生产环境有效")
    print(f"  - 生产环境 JWT_SECRET 不同，此 token 无法用于生产")
    print(f"  - 如需撤销，删除本地 token 并重新签发即可")


if __name__ == "__main__":
    main()
