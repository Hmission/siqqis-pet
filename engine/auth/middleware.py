"""
Authentication middleware for FastAPI.

豁免分为两层独立控制：
1. **回环豁免（AUTH_LOOPBACK_EXEMPT）**：127.0.0.1/localhost/::1 → 本机管理员通道，始终开放。
   本机管理员（通过浏览器直接访问或 nginx 反代且 X-Forwarded-For=127.0.0.1）无需登录。
   该豁免在任何 ENVIRONMENT 下均生效，不可关闭。

2. **私网豁免（AUTH_LOCAL_EXEMPT）**：RFC1918 私网地址（192.168.x.x/10.x.x.x/172.16-31.x.x）
   由 AUTH_LOCAL_EXEMPT 环境变量控制（默认 true）。
   ENVIRONMENT=production 时 hard-off（除非显式豁免），防止局域网内其他设备绕过登录。

AD-0221 v2 (2026-06-16)：拆分回环/私网豁免。
- 前提：19 个 start_*_server.py 全部 proxy_headers=True，X-Forwarded-For 正确传递真实 IP。
- 回环豁免永开：127.0.0.1 永远是本机管理员，不依赖 ENVIRONMENT 或 AUTH_LOCAL_EXEMPT。
- 私网豁免受控：非生产环境默认开，生产环境默认关（可通过 AUTH_LOCAL_EXEMPT=true 显式开启）。

修改前置条件:
- 登出相关接口与前端页面需共用同一套本地环境判定，避免前后端各自猜测。
- 系统管理类管理员判断必须复用统一身份上下文，禁止各接口各自拼接本地管理员逻辑。
"""

import logging
import os
from datetime import datetime, timezone
from dataclasses import dataclass
from fastapi import Request, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from typing import Optional

from auth.authorization import normalize_role
from auth.user_manager import get_user_manager, User, UserRole

from services.online_user_tracker import online_tracker, OnlineUserSnapshot


security = HTTPBearer(auto_error=False)

# ── 鉴权审计日志（2026-06-16 鉴权事故修复 · B1 落地） ────────────────
# 每次鉴权决策记录：auth_mode / ip / user / tenant / outcome
# LOG_LEVEL=WARNING 时静默（仅记异常），INFO 时全量记录
_auth_audit = logging.getLogger("onetake.auth.audit")

# 本地请求来源（与 page_auth_middleware 一致）
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}

# 2026-04-20 收敛 · 全仓唯一 env 判真入口 utils.env_flags.truthy
# 参见 .cursor/rules/env-flag-truthy-consistency.mdc
from utils.env_flags import truthy as _truthy_env_flag  # noqa: E402

# ═══════════════════════════════════════════════════════════════════
# ADR-0221 v2: 拆分回环豁免（永开）和私网豁免（受控）
# ═══════════════════════════════════════════════════════════════════
#
# AUTH_LOOPBACK_EXEMPT: 回环地址豁免 · 始终开放 · 不可关闭
#   127.0.0.1 / localhost / ::1 / 0.0.0.0 永远是本机管理员通道。
#   前提：19 个 start_*_server.py 已全部 proxy_headers=True，
#   X-Forwarded-For 正确传递远程真实 IP，远程攻击者无法伪造回环地址。
#
# AUTH_LOCAL_EXEMPT: 私网豁免 · 默认 true · production 默认关
#   RFC1918 私网地址（192.168.x.x / 10.x.x.x / 172.16-31.x.x）
#   非生产环境默认开放，生产环境默认关闭（可显式 AUTH_LOCAL_EXEMPT=true 开启）。
# ═══════════════════════════════════════════════════════════════════

AUTH_LOOPBACK_EXEMPT = True  # 回环豁免 · 永开 · 不可关闭

_AUTH_LOCAL_EXEMPT_RAW = _truthy_env_flag(os.getenv("AUTH_LOCAL_EXEMPT"), default=True)

# ENVIRONMENT 是值枚举（"production"/"prod"），非布尔 · env-flag-truthy-consistency:allow 值枚举
_ENV_PROD = (os.getenv("ENVIRONMENT") or "").strip().lower() in (
    "production",
    "prod",
)

# 私网豁免：production 且用户未显式设置 → 默认关；显式设置则尊重
if _ENV_PROD and os.getenv("AUTH_LOCAL_EXEMPT") is None:
    AUTH_LOCAL_EXEMPT = False
else:
    AUTH_LOCAL_EXEMPT = _AUTH_LOCAL_EXEMPT_RAW

# Wave B-3：JWT 路径查 auth_sessions.revoked_at · 60s 进程内缓存（防 DB 热点）
# env SIQQIS_JWT_SESSION_ALIVE_CHECK=false 立即关闭（逃生口 · 不需要重启）
_JWT_SESSION_ALIVE_CHECK = _truthy_env_flag(
    os.getenv("SIQQIS_JWT_SESSION_ALIVE_CHECK"), default=True
)
_JWT_SESSION_ALIVE_CACHE_TTL_S = 60
# 缓存结构：{sid: (is_alive: bool, expires_ts: float)}
_JWT_SESSION_ALIVE_CACHE: dict = {}


def _jwt_session_alive(session_id: str) -> bool:
    """查 session 是否仍活 · TTL 缓存 · DB 未启用则降级 True（不阻断合法流量）。

    Wave B-3 核心：消灭"revoke_sessions 对 JWT 路径不生效"的盲区。
    """
    if not _JWT_SESSION_ALIVE_CHECK or not session_id:
        return True
    try:
        import time as _t
        now = _t.time()
        hit = _JWT_SESSION_ALIVE_CACHE.get(session_id)
        if hit and hit[1] > now:
            return bool(hit[0])
        # cache miss or expired · 去 DB 查
        from database.storage_bridge import storage
        if not getattr(storage, "is_db", False):
            return True  # 非 PG 场景降级 · 不阻断
        alive = storage.auth_domain.is_session_alive(session_id)
        _JWT_SESSION_ALIVE_CACHE[session_id] = (alive, now + _JWT_SESSION_ALIVE_CACHE_TTL_S)
        return alive
    except Exception:
        # DB 临时故障 · 降级 True · 不让认证层变成单点故障
        return True


def _jwt_session_alive_cache_invalidate(session_id: Optional[str] = None) -> None:
    """测试 / 运维用 · 清理缓存。"""
    if session_id is None:
        _JWT_SESSION_ALIVE_CACHE.clear()
    else:
        _JWT_SESSION_ALIVE_CACHE.pop(session_id, None)

# 本地服务器固定身份（开发/测试环境共享）：用户可 @叫大王 发私信给本地服务器
LOCAL_SERVER_USER_ID = "local-server"
LOCAL_SERVER_USERNAME = "叫大王"

# 本地豁免 dev user 的默认租户（与本机 seed 脚本产出的主租户对齐）
# 可通过 SIQQIS_LOCAL_DEFAULT_TENANT 覆盖；若未 seed 任何租户则自动回退到 None
# 设计意图：让 /api/admin/groups /api/admin/tenant/members 等接口在本地豁免下
# 能解出一个可用的 tenant 上下文，而不是 400 "缺少租户上下文"。
LOCAL_DEV_DEFAULT_TENANT = os.getenv("SIQQIS_LOCAL_DEFAULT_TENANT", "onetake-main").strip() or None


def _parse_dt(v: Optional[str]):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


def _membership_lifecycle_enforce(
    user_id: Optional[str],
    tenant_id: Optional[str],
    tenant_role: Optional[str],
    tenant_roles: Optional[list],
) -> tuple[Optional[str], Optional[list]]:
    """K10 · runtime 生命周期判定。

    active && now ∈ [valid_from, valid_until) 才保留原角色；
    其余降为 viewer（可由 SIQQIS_MEMBERSHIP_EXPIRE_DOWNGRADE=false 关闭）。
    """
    from utils.env_flags import env_truthy

    if not user_id or not tenant_id:
        return tenant_role, tenant_roles
    if not env_truthy("SIQQIS_MEMBERSHIP_EXPIRE_DOWNGRADE", default=True):
        return tenant_role, tenant_roles
    try:
        from database.storage_bridge import storage

        if not getattr(storage, "is_db", False):
            return tenant_role, tenant_roles
        m = storage.auth_domain.get_membership(tenant_id, user_id)
        if not m:
            # 无 membership 行不代表“无权限”：可能仅组角色并集 · 交由上游 JWT/union 逻辑
            return tenant_role, tenant_roles
        state = str(m.get("lifecycle_state") or "active").lower()
        now = datetime.now(timezone.utc)
        vf = _parse_dt(m.get("valid_from"))
        vu = _parse_dt(m.get("valid_until"))
        if vf and vf.tzinfo is None:
            vf = vf.replace(tzinfo=timezone.utc)
        if vu and vu.tzinfo is None:
            vu = vu.replace(tzinfo=timezone.utc)
        active_window = (vf is None or now >= vf) and (vu is None or now < vu)
        if state != "active" or not active_window:
            return "viewer", ["viewer"]
    except Exception:
        return tenant_role, tenant_roles
    return tenant_role, tenant_roles

# 本地豁免时使用的默认开发用户（即本地服务器身份，最高权限）
_DEV_USER: Optional[User] = None


@dataclass
class AuthContext:
    """统一请求身份上下文。"""

    user: Optional[User]
    session_id: Optional[str] = None
    role: Optional[str] = None
    auth_mode: str = "anonymous"
    session_transport: Optional[str] = None
    actor_user_id: Optional[str] = None
    owner_user_id: Optional[str] = None
    is_authenticated: bool = False
    is_local_request: bool = False
    is_private_request: bool = False
    is_local_exempt: bool = False
    is_system_admin: bool = False
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    tenant_id: Optional[str] = None
    tenant_role: Optional[str] = None
    tenant_roles: Optional[list] = None  # canonical 并集，供 RBAC OR 语义
    # ───── 视角切换（view-as）─────
    # 仅用于"UI 渲染降级"，**不降级** role / tenant_role / tenant_roles——
    # 任何写操作的权限判定仍以真实角色为准。见 api/view_as_endpoints.py
    view_as_mode: Optional[str] = None         # "role" | "tenant" | "group"（已废弃） | None
    view_as_value: Optional[str] = None        # role name、tenant_id 或 group_id
    view_as_effective_role: Optional[str] = None  # 降级后的"展示角色"
    view_as_tenant_id: Optional[str] = None    # tenant 模式下的预览租户 ID（ADR-0124）
    # ───── 三链路计费角色分派 ─────
    # "local_admin" | "platform_admin" | "tenant_user" | None
    billing_link: Optional[str] = None


def _get_dev_user() -> User:
    global _DEV_USER
    if _DEV_USER is None:
        _DEV_USER = User(
            user_id=LOCAL_SERVER_USER_ID,
            username=LOCAL_SERVER_USERNAME,
            email="dev@localhost",
            password_hash="",
            role=UserRole.ADMIN.value,
            platform_role="super_admin",
            default_tenant_id=LOCAL_DEV_DEFAULT_TENANT,
        )
    return _DEV_USER


def _is_loopback(host: Optional[str]) -> bool:
    """回环地址判定 · 独立于 AUTH_LOCAL_EXEMPT · 永开。"""
    if not host:
        return False
    return host in LOCAL_HOSTS


def _is_private_ip(host: Optional[str]) -> bool:
    """RFC1918 私网地址判定。"""
    if not host:
        return False
    parts = host.split(".")
    if len(parts) != 4:
        return False
    try:
        octets = [int(part) for part in parts]
    except ValueError:
        return False
    if octets[0] == 10:
        return True
    if octets[0] == 172 and 16 <= octets[1] <= 31:
        return True
    if octets[0] == 192 and octets[1] == 168:
        return True
    return False


def _is_local_request(request: Request) -> bool:
    """判定是否为本地豁免请求（回环 或 私网）。

    ADR-0221 v2: 回环豁免永开（AUTH_LOOPBACK_EXEMPT=True），
    私网豁免受 AUTH_LOCAL_EXEMPT 控制。
    """
    client_host = request.client.host if request.client else None
    if AUTH_LOOPBACK_EXEMPT and _is_loopback(client_host):
        return True
    if AUTH_LOCAL_EXEMPT and _is_private_ip(client_host):
        return True
    return False


def is_local_or_private_request(request: Request) -> bool:
    """判定是否为本地或私网请求（用于登出禁止等场景）。"""
    return _is_local_request(request)


def _compute_is_system_admin(user: Optional[User]) -> bool:
    """Determine if a user has platform-level super_admin privileges."""
    if user is None:
        return False
    return str(getattr(user, "platform_role", "") or "").lower() == "super_admin"


def _role_value(user: Optional[User]) -> Optional[str]:
    role = getattr(user, "role", None)
    if hasattr(role, "value"):
        return role.value
    return normalize_role(role, default="")


def _extract_session_credentials(request: Request) -> tuple[Optional[str], Optional[str]]:
    authorization = request.headers.get("Authorization")
    if authorization and authorization.startswith("Bearer "):
        return authorization[7:], "authorization"
    session_id = request.cookies.get("session_id")
    if session_id:
        return session_id, "cookie"
    # ext_access_token cookie: OAuth2/LTI 外部认证回调落下的短期 JWT
    ext_token = request.cookies.get("ext_access_token")
    if ext_token:
        return ext_token, "ext_cookie"
    return None, None


def _external_identity_reverse_lookup(local_user_id: str) -> Optional[dict]:
    """从 auth_external_identities 表反查本地用户的外部身份记录（fail-safe）。

    仅在 STORAGE_BACKEND=postgres 下可用；JSON 后端或 DB 故障时静默降级返回 None。
    返回 {provider, external_id, claims_json, ...} 或 None。
    """
    try:
        from database.bridges.auth_external_identity_bridge import ExternalIdentityBridge
        bridge = ExternalIdentityBridge()
        identities = bridge.list_identities_for_user(local_user_id)
        return identities[0] if identities else None
    except Exception:
        return None


VIEW_AS_COOKIE_NAME = "onetake_view_as"
_VIEW_AS_ROLES = ("editor", "viewer", "guest")


def _augment_view_as(ctx: AuthContext, request: Request) -> None:
    """把 cookie onetake_view_as 解析到 AuthContext.view_as_* 字段。

    **应用层强校验**（ADR-0124 v3，2026-05-23）：
      - 必须真实 admin（platform_role='super_admin' 或 tenant_role='admin/owner' 或 local_exempt）
      - v2 之前的本机锁（client_host ∈ LOCAL_HOSTS）已**移除**：
          原本是为防 cookie 被偷的早期防御，但挡掉了远程合法 admin（含 super_admin 远程办公场景）；
          双因素已通过 set 端严格校验 + cookie TTL 24h + SameSite=Lax + 写路径不降级保障。

    只影响渲染展示（view_as_effective_role），**不改** role / tenant_role /
    tenant_roles——任何写操作仍以真实管理员身份执行。
    """
    try:
        raw = request.cookies.get(VIEW_AS_COOKIE_NAME)
        if not raw:
            return
        is_real_admin = bool(
            ctx.is_local_exempt
            or (ctx.tenant_role and str(ctx.tenant_role).lower() in ("admin", "owner"))
            or (
                ctx.user is not None
                and str(getattr(ctx.user, "platform_role", "") or "").lower() == "super_admin"
            )
        )
        if not is_real_admin:
            return
        mode, _, value = raw.partition(":")
        mode = (mode or "").strip().lower()
        value = (value or "").strip()
        if mode == "role" and value in _VIEW_AS_ROLES:
            ctx.view_as_mode = "role"
            ctx.view_as_value = value
            ctx.view_as_effective_role = value
        elif mode == "tenant" and value:
            # ADR-0124 v2 (2026-05-23) · ADR-0133 §修订 v2：
            # 「按租户预览」语义重定义为「租户能力域预览」——管理员看的是
            # "自身真实 role 在该租户的能力域"，而非降级为 viewer 角色。
            # 写操作仍按真实 role + 真实 tenant 生效（写路径不读 view_as_*）。
            ctx.view_as_mode = "tenant"
            ctx.view_as_value = value
            ctx.view_as_tenant_id = value
            # 不设 view_as_effective_role —— 让 me 端点回落到真实 role
        elif mode == "group" and value:
            # group 模式已废弃（ADR-0124），保留解析供旧 cookie 向后兼容
            ctx.view_as_mode = "group"
            ctx.view_as_value = value
            ctx.view_as_effective_role = "viewer"
    except Exception:  # noqa: BLE001
        return


def _audit_auth_decision(ctx: AuthContext, request: Request) -> None:
    """结构化鉴权审计日志 · 在 resolve_auth_context 出口统一调用。

    日志格式：onetake.auth.audit | auth_mode | ip | user_id | tenant_id | admin | transport
    - local_exempt / super_admin → INFO（生产环境不应出现 local_exempt）
    - anonymous（有 session_id 但认证失败）→ WARNING
    - anonymous（无 session_id）→ DEBUG（正常未登录）
    """
    try:
        ip = ctx.ip_address or "-"
        uid = (ctx.user.user_id if ctx.user else "-")
        tid = ctx.tenant_id or "-"
        admin = "super_admin" if ctx.is_system_admin else ("local_exempt" if ctx.is_local_exempt else "no")
        transport = ctx.session_transport or "-"
        path = request.url.path if hasattr(request, "url") else "-"

        if ctx.is_local_exempt:
            _auth_audit.info(
                "auth_decision | mode=%s | ip=%s | user=%s | tenant=%s | admin=%s | path=%s",
                ctx.auth_mode, ip, uid, tid, admin, path,
            )
            from auth.auth_monitor import record_auth_event, EVENT_LOCAL_EXEMPT
            record_auth_event(EVENT_LOCAL_EXEMPT, ip=ip, user_id=uid, auth_mode=ctx.auth_mode, path=path)
        elif ctx.auth_mode == "anonymous" and ctx.session_id:
            _auth_audit.warning(
                "auth_decision | mode=%s | ip=%s | user=%s | transport=%s | path=%s | **AUTH_FAIL**",
                ctx.auth_mode, ip, uid, transport, path,
            )
            from auth.auth_monitor import record_auth_event, EVENT_AUTH_FAIL
            record_auth_event(EVENT_AUTH_FAIL, ip=ip, user_id=uid, auth_mode=ctx.auth_mode, path=path)
        elif ctx.is_authenticated:
            _auth_audit.info(
                "auth_decision | mode=%s | ip=%s | user=%s | tenant=%s | admin=%s | path=%s",
                ctx.auth_mode, ip, uid, tid, admin, path,
            )
            from auth.auth_monitor import record_auth_event, EVENT_AUTH_SUCCESS, EVENT_SUPER_ADMIN
            record_auth_event(EVENT_AUTH_SUCCESS, ip=ip, user_id=uid, auth_mode=ctx.auth_mode, path=path)
            if ctx.is_system_admin:
                record_auth_event(EVENT_SUPER_ADMIN, ip=ip, user_id=uid, auth_mode=ctx.auth_mode, path=path)
        else:
            _auth_audit.debug(
                "auth_decision | mode=%s | ip=%s | path=%s",
                ctx.auth_mode, ip, path,
            )
    except Exception:  # noqa: BLE001
        pass  # 审计日志不应阻断请求


async def resolve_auth_context(
    request: Request,
    *,
    allow_local_exempt: bool = True,
) -> AuthContext:
    """
    统一解析请求身份上下文。

    allow_local_exempt=False 时，本地调试豁免不会直接注入开发用户，
    但仍会继续尝试读取真实 session。

    返回前会读取 view-as cookie（若命中）装饰 ctx.view_as_* 字段，
    供前端 UI 降级渲染使用；权限判定仍用 role/tenant_role。
    """
    cache_key = ("_auth_ctx_cache_key_v1", bool(allow_local_exempt))
    if getattr(request.state, "_auth_ctx_cache_key", None) == cache_key:
        cached = getattr(request.state, "_auth_ctx_cache_value", None)
        if cached is not None:
            return cached

    ctx = await _resolve_auth_context_core(request, allow_local_exempt=allow_local_exempt)
    _augment_view_as(ctx, request)
    # ── online presence tracking ────────────────────────────
    ctx.is_system_admin = _compute_is_system_admin(ctx.user)
    # ── 三链路计费角色分派 · billing_link ──
    if ctx.is_local_exempt or ctx.is_system_admin:
        ctx.billing_link = "local_admin"
    elif ctx.tenant_role and str(ctx.tenant_role).lower() in ("admin", "owner"):
        ctx.billing_link = "platform_admin"
    elif ctx.user:
        ctx.billing_link = "tenant_user"
    if ctx.is_authenticated and ctx.user:
        online_tracker.track(
            ctx.session_id,
            OnlineUserSnapshot(
                user_id=ctx.user.user_id,
                username=ctx.user.username,
                tenant_id=ctx.tenant_id,
                tenant_role=ctx.tenant_role,
                is_system_admin=ctx.is_system_admin,
            ),
        )
    request.state._auth_ctx_cache_key = cache_key
    request.state._auth_ctx_cache_value = ctx
    _audit_auth_decision(ctx, request)
    return ctx


async def _resolve_auth_context_core(
    request: Request,
    *,
    allow_local_exempt: bool = True,
) -> AuthContext:
    client_host = request.client.host if request.client else None
    local_request = _is_local_request(request)
    private_request = _is_private_ip(client_host)
    user_agent = request.headers.get("user-agent")

    if allow_local_exempt and _is_local_request(request):
        user = _get_dev_user()
        role = _role_value(user)
        # 本地豁免 dev user 的租户上下文（让 /api/admin/groups 等租户相关接口
        # 直接走得通，不再 400 "缺少租户上下文"）
        local_tid = getattr(user, "default_tenant_id", None) or LOCAL_DEV_DEFAULT_TENANT
        return AuthContext(
            user=user,
            role=role,
            auth_mode="local_exempt",
            actor_user_id=user.user_id,
            owner_user_id=user.user_id,
            is_authenticated=True,
            is_local_request=local_request,
            is_private_request=private_request,
            is_local_exempt=True,
            ip_address=client_host,
            user_agent=user_agent,
            tenant_id=local_tid,
            tenant_role="admin" if local_tid else None,
            tenant_roles=[normalize_role(role, default="admin")],
        )

    session_id, transport = _extract_session_credentials(request)
    if session_id:
        user_manager = get_user_manager()
        try:
            from auth.jwt_tokens import decode_access_token, is_likely_jwt

            if is_likely_jwt(session_id):
                payload = decode_access_token(session_id)
                if payload and payload.get("sub"):
                    # Wave B-3：JWT 合法解码后再查 session_alive · 若被 revoke 则视为未认证
                    # payload.sid 可能为 None（老 token 场景）· 那种情况不查（降级兼容）
                    sid_from_jwt = payload.get("sid")
                    if sid_from_jwt and not _jwt_session_alive(str(sid_from_jwt)):
                        # 未认证 · 强制前端走 refresh 或 login（Wave B-2 的 tryRefresh 路径会接管）
                        return AuthContext(
                            user=None,
                            auth_mode="anonymous",
                            is_local_request=local_request,
                            is_private_request=private_request,
                            ip_address=client_host,
                            user_agent=user_agent,
                        )
                    uid = str(payload["sub"])
                    user = user_manager.get_user(uid)
                    if user:
                        role = _role_value(user)
                        tid = payload.get("tid")
                        tr = None
                        tenant_roles: Optional[list] = None
                        pr_roles = payload.get("roles")
                        if tid and isinstance(pr_roles, list) and pr_roles:
                            from auth.group_roles import strongest_role

                            tenant_roles = [normalize_role(str(x), default="viewer") for x in pr_roles]
                            tr = strongest_role(tenant_roles)
                        elif tid:
                            try:
                                from auth.group_roles import (
                                    effective_tenant_roles_union,
                                    strongest_role,
                                )

                                tenant_roles, _ = effective_tenant_roles_union(uid, tid)
                                tr = (
                                    strongest_role(tenant_roles)
                                    if tenant_roles
                                    else normalize_role(role, default="viewer")
                                )
                            except Exception:
                                tr = role
                                tenant_roles = None
                        else:
                            tr = role
                        tr, tenant_roles = _membership_lifecycle_enforce(
                            uid, tid, tr or role, tenant_roles
                        )

                        # ── oauth / lti 外部认证分支 ──────────────────────────
                        # JWT 的 `am` claim 携带 auth_mode（mint_access_token 写入）
                        # 若为 oauth/lti：从 auth_external_identities 表反查外部身份，
                        # 注入 AuthContext；fail-safe——DB 不可用时仍正常通过（trust JWT）
                        am_claim = payload.get("am")
                        if am_claim in ("oauth", "lti"):
                            ext_identity = _external_identity_reverse_lookup(uid)
                            resolved_auth_mode = am_claim
                            # ext_identity 仅供审计/调试；角色/租户已由 JWT roles 携带
                            return AuthContext(
                                user=user,
                                session_id=payload.get("sid") or session_id,
                                role=tr or role,
                                auth_mode=resolved_auth_mode,
                                session_transport=transport,
                                actor_user_id=user.user_id,
                                owner_user_id=user.user_id,
                                is_authenticated=True,
                                is_local_request=local_request,
                                is_private_request=private_request,
                                ip_address=client_host,
                                user_agent=user_agent,
                                tenant_id=tid,
                                tenant_role=tr or role,
                                tenant_roles=tenant_roles,
                            )

                        return AuthContext(
                            user=user,
                            session_id=payload.get("sid") or session_id,
                            role=tr or role,
                            auth_mode="jwt",
                            session_transport=transport,
                            actor_user_id=user.user_id,
                            owner_user_id=user.user_id,
                            is_authenticated=True,
                            is_local_request=local_request,
                            is_private_request=private_request,
                            ip_address=client_host,
                            user_agent=user_agent,
                            tenant_id=tid,
                            tenant_role=tr or role,
                            tenant_roles=tenant_roles,
                        )
        except Exception:
            pass

        user = user_manager.get_user_from_session(session_id)
        if user:
            role = _role_value(user)
            tid = getattr(user, "default_tenant_id", None)
            tr = role
            tenant_roles: Optional[list] = None
            sess = user_manager.get_session(session_id)
            stid = getattr(sess, "active_tenant_id", None) if sess else None
            eff_tid = stid or tid
            if eff_tid:
                try:
                    from auth.group_roles import (
                        effective_tenant_roles_union,
                        strongest_role,
                    )

                    tenant_roles, _ = effective_tenant_roles_union(user.user_id, eff_tid)
                    tr = (
                        strongest_role(tenant_roles)
                        if tenant_roles
                        else normalize_role(role, default="viewer")
                    )
                except Exception:
                    try:
                        from database.storage_bridge import storage

                        if storage.is_db:
                            m = storage.auth_domain.get_membership(eff_tid, user.user_id)
                            if m:
                                tr = normalize_role(m.get("role"), default=role)
                    except Exception:
                        pass
            tr, tenant_roles = _membership_lifecycle_enforce(
                user.user_id, eff_tid, tr, tenant_roles
            )
            return AuthContext(
                user=user,
                session_id=session_id,
                role=tr,
                auth_mode="session",
                session_transport=transport,
                actor_user_id=user.user_id,
                owner_user_id=user.user_id,
                is_authenticated=True,
                is_local_request=local_request,
                is_private_request=private_request,
                ip_address=client_host,
                user_agent=user_agent,
                tenant_id=eff_tid,
                tenant_role=tr,
                tenant_roles=tenant_roles,
            )

    return AuthContext(
        user=None,
        session_id=session_id,
        role=None,
        auth_mode="anonymous",
        session_transport=transport,
        actor_user_id=None,
        owner_user_id=None,
        is_authenticated=False,
        is_local_request=local_request,
        is_private_request=private_request,
        ip_address=client_host,
        user_agent=user_agent,
    )


def is_logout_allowed(request: Request, user: Optional[User]) -> bool:
    user_id = getattr(user, "user_id", None)
    email = getattr(user, "email", None)
    if user_id == LOCAL_SERVER_USER_ID or email == "dev@localhost":
        return False
    # 本地/私网调试环境统一禁止登出，避免切走调试入口后出现坏状态。
    if is_local_or_private_request(request):
        return False
    return True


def _sync_tenant_context(ctx: "AuthContext") -> None:
    """
    把 AuthContext.tenant_id 同步到 database.session 的 ContextVar，
    供 database/bridges/common.py._get_conn() 注入 PG GUC。
    """
    try:
        from database.session import set_tenant_context
        set_tenant_context(ctx.tenant_id)
    except Exception:
        pass


async def get_current_user(
    request: Request
) -> Optional[User]:
    """
    Get current user from request.
    本地请求且开启 AUTH_LOCAL_EXEMPT 时直接返回开发用户，不校验 session。
    """
    ctx = await resolve_auth_context(request)
    _sync_tenant_context(ctx)
    return ctx.user


async def require_auth(request: Request) -> User:
    """
    Require authentication.
    本地请求且开启 AUTH_LOCAL_EXEMPT 时视为已登录，返回开发用户。
    """
    auth_context = await resolve_auth_context(request)
    user = auth_context.user
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required"
        )
    # Store user in request state for easy access
    request.state.user = user
    request.state.auth_context = auth_context
    request.state.user_role = auth_context.role
    request.state.tenant_id = auth_context.tenant_id
    request.state.tenant_role = auth_context.tenant_role
    request.state.tenant_roles = getattr(auth_context, "tenant_roles", None) or []
    _sync_tenant_context(auth_context)
    return user
