"""
页面级认证中间件

安全模型：
- 仅本地回环访问可走 local_exempt 免登录
  - 127.0.0.1 / localhost / ::1 / 0.0.0.0
- 公网访问：必须登录，未登录重定向到登录页

白名单路径（无需认证）：
- /login, /register - 登录注册页
- /health - 健康检查
- /favicon.ico - 图标
- /static/ - 静态资源
- /api/auth/ - 认证 API
- /glass/ - 眼镜端 Runtime Bridge（设备 Token，不经网页会话）

页面角色权限：
- /lab - 仅 admin, editor
- /monitor - 仅 admin
- /aisy - 仅 admin（已有后端保护，此处为前置检查）
"""

import os
from urllib.parse import quote
from fastapi import Request
from fastapi.responses import RedirectResponse, JSONResponse, HTMLResponse
from starlette.middleware.base import BaseHTTPMiddleware
from typing import Set, List, Dict, Optional

from auth.authorization import normalize_role, normalize_roles, role_display_name
from auth.capability_policy import get_page_role_permissions, get_required_roles_for_path

# 本地 IP 地址列表
LOCAL_HOSTS: Set[str] = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}

# 白名单路径前缀（无需认证）
PUBLIC_PATH_PREFIXES = (
    "/login",
    "/register", 
    "/health",
    "/favicon.ico",
    "/static/",
    "/api/auth/",
    "/assets/",
    "/glass/",
    # 美育创学 · 家长可视页面（CR-MEIYU-09 · M4）
    # 家长通过 magic-link 匿名访问，凭证 (invite_code / parent_view_token) 由页面 JS 持有；
    # 实际只读 API `/api/meiyu/parent/*` 与 `/api/meiyu/parent/claim` 自带 token 校验。
    "/courses/meiyu/parent",
    "/api/meiyu/parent/",
    # F10-p3b: 剪辑台预览缓存文件服务端点（hash 命名不可猜测，纯只读静态文件）
    # 根因: 远程域名访问时 uvicorn proxy_headers 注入真实 IP → local_exempt 失效 → 401
    "/api/review/editing/preview-cache/",
    "/api/review/editing/render-cache/",
    "/api/review/editing/proxy/",
    # fail-open 端点：未认证时返回 _UNKNOWN(200)，不应被中间件401拦截
    "/api/billing/me/",
)

# 白名单路径精确匹配
PUBLIC_PATHS_EXACT = {
    "/",  # 根路径重定向
    "/admin-info",  # 管理信息页
    "/onetake/entry",
    "/courses/meiyu/entry",
    "/archive/entry",
    "/siqqis/entry",
    # 前端日志收集端点（无需鉴权，纯日志摄入）
    "/api/lab/workflows/debug/frontend-logs",
}

# 页面角色权限配置：路径前缀 -> 允许的角色列表
# 未在此配置的页面默认允许所有已登录用户访问
PAGE_ROLE_PERMISSIONS: Dict[str, List[str]] = get_page_role_permissions()

# 角色中文名称映射
ROLE_NAMES: Dict[str, str] = {
    "admin": "管理员",
    "editor": "编辑者",
    "viewer": "查看者",
    "guest": "访客",
    "user": "用户",
    "reviewer": "查看者",
}


def is_private_ip(ip: str) -> bool:
    """
    检查是否为私有网络 IP 地址
    
    私有 IP 范围：
    - 10.0.0.0 - 10.255.255.255 (A 类)
    - 172.16.0.0 - 172.31.255.255 (B 类)
    - 192.168.0.0 - 192.168.255.255 (C 类)
    """
    if not ip:
        return False
    
    try:
        parts = ip.split('.')
        if len(parts) != 4:
            return False
        
        octets = [int(p) for p in parts]
        
        # 10.x.x.x
        if octets[0] == 10:
            return True
        
        # 172.16.x.x - 172.31.x.x
        if octets[0] == 172 and 16 <= octets[1] <= 31:
            return True
        
        # 192.168.x.x
        if octets[0] == 192 and octets[1] == 168:
            return True
        
        return False
    except (ValueError, IndexError):
        return False


def is_local_request(request: Request) -> bool:
    """
    检查是否为本地回环请求。
    """
    client_host = request.client.host if request.client else None
    
    if not client_host:
        return False
    
    # 检查本地回环地址
    if client_host in LOCAL_HOSTS:
        return True

    return False


def is_public_path(path: str) -> bool:
    """检查是否为公开路径（无需认证）"""
    # 精确匹配
    if path in PUBLIC_PATHS_EXACT:
        return True
    # 前缀匹配
    return path.startswith(PUBLIC_PATH_PREFIXES)


def get_required_roles(path: str) -> Optional[List[str]]:
    """
    获取访问指定路径所需的角色列表
    
    Args:
        path: 请求路径
        
    Returns:
        允许的角色列表，如果返回 None 表示无特殊角色要求
    """
    return get_required_roles_for_path(path)


def infer_login_product_for_path(path: str) -> str:
    """把未登录深链投影到对应产品登录入口。"""
    normalized = str(path or "")
    if normalized.startswith("/courses/meiyu"):
        return "meiyu"
    if normalized.startswith("/archive"):
        return "archive"
    if normalized.startswith("/settings"):
        return "siqqis_core"
    return "onetake"


def build_login_redirect_url(path: str, root_path: str = "") -> str:
    product = infer_login_product_for_path(path)
    target = f"{root_path}{path}"
    # meiyu 根路径登录后导向欢迎页，避免直投课程列表缺乏仪式感
    if product == "meiyu" and (path.rstrip("/") in ("/meiyu", "/courses/meiyu")):
        target = f"{root_path}/courses/meiyu/welcome"
    return f"{root_path}/login?product={quote(product)}&redirect={quote(target, safe='/')}"


def check_role_permission(user_role: str, required_roles: List[str]) -> bool:
    """
    检查用户角色是否在允许的角色列表中
    
    Args:
        user_role: 用户角色
        required_roles: 允许的角色列表
        
    Returns:
        是否有权限
    """
    return normalize_role(user_role) in set(normalize_roles(required_roles))


def generate_forbidden_page(user_role: str, required_roles: List[str], path: str) -> str:
    """
    生成 403 禁止访问的 HTML 页面
    """
    canonical_user_role = normalize_role(user_role)
    role_name = role_display_name(canonical_user_role)
    required_role_names = [role_display_name(r) for r in required_roles]
    root_path = os.getenv("ROOT_PATH", "")
    
    return f"""
    <!DOCTYPE html>
    <html lang="zh-CN">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>访问被拒绝 - OneTake VACE</title>
        <style>
            * {{ margin: 0; padding: 0; box-sizing: border-box; }}
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
                color: #fff;
                min-height: 100vh;
                display: flex;
                align-items: center;
                justify-content: center;
            }}
            .container {{
                text-align: center;
                padding: 40px;
                background: rgba(255,255,255,0.05);
                border-radius: 16px;
                max-width: 500px;
            }}
            .icon {{ font-size: 64px; margin-bottom: 20px; }}
            h1 {{ font-size: 2rem; margin-bottom: 1rem; color: #ff6b6b; }}
            p {{ font-size: 1rem; color: #a0a0a0; margin-bottom: 1.5rem; line-height: 1.6; }}
            .info {{ background: rgba(255,255,255,0.1); padding: 15px; border-radius: 8px; margin-bottom: 20px; text-align: left; }}
            .info-row {{ display: flex; justify-content: space-between; margin: 8px 0; }}
            .info-label {{ color: #888; }}
            .info-value {{ color: #fff; }}
            .btn {{
                display: inline-block;
                padding: 12px 32px;
                background: #4f46e5;
                color: #fff;
                text-decoration: none;
                border-radius: 8px;
                margin: 5px;
            }}
            .btn:hover {{ background: #4338ca; }}
            .btn-secondary {{ background: #374151; }}
            .btn-secondary:hover {{ background: #4b5563; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="icon">🚫</div>
            <h1>访问被拒绝</h1>
            <p>您的账户权限不足，无法访问此页面。</p>
            <div class="info">
                <div class="info-row">
                    <span class="info-label">您的角色：</span>
                    <span class="info-value">{role_name}</span>
                </div>
                <div class="info-row">
                    <span class="info-label">所需角色：</span>
                    <span class="info-value">{', '.join(required_role_names)}</span>
                </div>
                <div class="info-row">
                    <span class="info-label">请求页面：</span>
                    <span class="info-value">{path}</span>
                </div>
            </div>
            <a href="{root_path}/dashboard" class="btn">返回仪表盘</a>
            <form method="post" action="{root_path}/api/auth/logout" style="display:inline;">
                <button type="submit" class="btn btn-secondary" style="border:none;cursor:pointer;">切换账户</button>
            </form>
        </div>
    </body>
    </html>
    """


class PageAuthMiddleware:
    """
    页面级认证中间件 · 纯 ASGI 实现，零 BaseHTTPMiddleware 开销。

    - 本地/私有网络请求：直接放行（免登录）
    - 公网请求：检查登录状态，未登录则重定向/返回401
    - 已登录用户：检查角色权限，无权限则返回403
    PERF-ASYNC-04: 纯 ASGI 替代 BaseHTTPMiddleware.dispatch。
    """
    __slots__ = ("app",)

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        path = request.url.path
        root_path = os.getenv("ROOT_PATH", "")

        # 1. 公开路径直接放行
        if is_public_path(path):
            await self.app(scope, receive, send)
            return

        # 2. 统一解析身份上下文，仅回环 local_exempt 允许页面直通
        auth_context = None
        try:
            from auth.middleware import resolve_auth_context

            if (
                (os.getenv("PERF_TIMING") or "").strip().lower()
                in ("1", "true", "yes", "on")
            ):
                import time as _time

                _t0 = _time.perf_counter()
                auth_context = await resolve_auth_context(request)
                scope.setdefault("state", {})["perf_timing_auth_ms"] = (
                    _time.perf_counter() - _t0
                ) * 1000.0
            else:
                auth_context = await resolve_auth_context(request)
        except Exception:
            import traceback
            traceback.print_exc()
        if auth_context and auth_context.is_local_exempt:
            await self.app(scope, receive, send)
            return

        # 3. 其余请求检查真实登录状态
        user = auth_context.user if auth_context else None

        # 4. 未登录的公网请求
        if not user:
            if path.startswith("/api/"):
                response = JSONResponse(
                    status_code=401,
                    content={"detail": "未登录，请先登录"}
                )
            else:
                redirect_url = build_login_redirect_url(path, root_path)
                response = RedirectResponse(url=redirect_url, status_code=302)
            await response(scope, receive, send)
            return

        # 5. 已登录用户：检查页面角色权限
        required_roles = get_required_roles(path)
        if required_roles:
            user_role = normalize_role((auth_context.role if auth_context else None) or getattr(user, 'role', 'guest'))

            if not check_role_permission(user_role, required_roles):
                if path.startswith("/api/"):
                    response = JSONResponse(
                        status_code=403,
                        content={"detail": f"权限不足，此操作需要以下角色之一：{', '.join(required_roles)}"}
                    )
                else:
                    response = HTMLResponse(
                        status_code=403,
                        content=generate_forbidden_page(user_role, required_roles, path)
                    )
                await response(scope, receive, send)
                return

        # 5.5 K9 · 租户模块闸（美育创学页 + API；家长匿名链路除外）
        if auth_context and user:
            try:
                if str(getattr(user, "platform_role", "") or "").lower() == "super_admin":
                    await self.app(scope, receive, send)
                    return
            except Exception:
                pass
            tid = getattr(auth_context, "tenant_id", None)
            hit_meiyu = path.startswith("/courses/meiyu") or path.startswith("/api/meiyu/")
            hit_archive = path.startswith("/archive") or path.startswith("/api/archive/")
            if hit_meiyu and not (
                path.startswith("/courses/meiyu/parent") or path.startswith("/api/meiyu/parent")
            ):
                try:
                    from auth.capability_policy import can_access_module

                    if not can_access_module(tid, "meiyu"):
                        msg = "模块未开通：美育创学（meiyu）对本租户未开通"
                        if path.startswith("/api/"):
                            response = JSONResponse(status_code=403, content={"detail": msg})
                        else:
                            ur = normalize_role(
                                (auth_context.role if auth_context else None)
                                or getattr(user, "role", None),
                                default="guest",
                            )
                            response = HTMLResponse(
                                status_code=403,
                                content=(
                                    generate_forbidden_page(ur, ["租户已开通 meiyu 模块"], path).replace(
                                        "<h1>访问被拒绝</h1>",
                                        "<h1>访问被拒绝</h1><p style=\"color:#fca5a5;margin:0.5rem 0 0;\">"
                                        + msg
                                        + "</p>",
                                        1,
                                    )
                                ),
                            )
                        await response(scope, receive, send)
                        return
                except Exception:
                    pass
            if hit_archive:
                try:
                    from auth.capability_policy import can_access_module

                    if not can_access_module(tid, "archive"):
                        msg = "模块未开通：史料工坊（archive）对本租户未开通"
                        if path.startswith("/api/"):
                            response = JSONResponse(status_code=403, content={"detail": msg})
                        else:
                            ur = normalize_role(
                                (auth_context.role if auth_context else None)
                                or getattr(user, "role", None),
                                default="guest",
                            )
                            response = HTMLResponse(
                                status_code=403,
                                content=(
                                    generate_forbidden_page(ur, ["租户已开通 archive 模块"], path).replace(
                                        "<h1>访问被拒绝</h1>",
                                        "<h1>访问被拒绝</h1><p style=\"color:#fca5a5;margin:0.5rem 0 0;\">"
                                        + msg
                                        + "</p>",
                                        1,
                                    )
                                ),
                            )
                        await response(scope, receive, send)
                        return
                except Exception:
                    pass

        # 6. 已登录且有权限，放行
        await self.app(scope, receive, send)


def page_auth_middleware_factory():
    """创建页面认证中间件实例"""
    return PageAuthMiddleware
