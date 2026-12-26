"""
外部认证统一入口 · OAuth2 Provider / LTI 1.3 Provider · 身份桥接到本地 RBAC

设计原则（ADR-0084）：
- 外部身份通过 auth_external_identities 表映射到本地 User，不修改 User 模型
- OAuth2 Authorization Code + PKCE（必选）
- LTI 1.3 OIDC 启动 + JWT 验证（RS256 + JWKS）
- 影子用户：无密码、无 license_key、license_status=external
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlencode

from auth.authorization import normalize_role
from auth.user_manager import get_user_manager, User

logger = logging.getLogger(__name__)

# 配置文件路径（相对于项目根）
_CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config")


# ── 数据类 ───────────────────────────────────────────────────────────────

@dataclass
class ExternalUserProfile:
    """从外部 provider 拉取的用户画像（向下游桥接用）。"""

    external_id: str
    provider: str
    display_name: str
    provider_name: str = ""  # provider 的可读名称（如"猿辅导"）
    email: str = ""
    role_hint: str = ""  # provider 原始角色名（映射前）
    extra_claims: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AuthBridgeResult:
    """身份桥接结果。"""

    local_user: User
    is_new_user: bool
    canonical_role: str
    auth_mode: str  # "oauth" | "lti"


# ── 工具函数 ─────────────────────────────────────────────────────────────

def _load_json_config(filename: str) -> dict | list:
    """加载 config/ 下的 JSON 配置文件。"""
    path = os.path.join(_CONFIG_DIR, filename)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        logger.warning(f"加载配置失败 {filename}: {e}")
        return [] if filename.endswith("s.json") else {}


def _resolve_secret(value: str) -> str:
    """解析配置中的 secret 值。

    若以 `env:` 前缀开头，从环境变量读取；
    否则直接返回原文。
    """
    if value and value.startswith("env:"):
        env_key = value[4:]
        resolved = os.getenv(env_key, "")
        if not resolved:
            logger.warning(f"环境变量 {env_key} 未设置，secret 为空")
        return resolved
    return value


def _generate_state() -> str:
    """生成随机 state 令牌（防 CSRF）。"""
    return secrets.token_urlsafe(32)


def _generate_code_verifier() -> str:
    """生成 PKCE code_verifier（S256）。"""
    return secrets.token_urlsafe(64)


def _pkce_challenge(code_verifier: str) -> str:
    """计算 S256 code_challenge。"""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    import base64

    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# ── Provider 抽象 ────────────────────────────────────────────────────────


class ExternalAuthProvider(ABC):
    """外部认证 Provider 抽象基类。"""

    provider_id: str
    provider_name: str

    @abstractmethod
    def get_authorization_url(self, state: str, **kwargs: Any) -> str: ...

    @abstractmethod
    async def exchange_and_fetch_profile(self, **kwargs: Any) -> ExternalUserProfile: ...


# ── OAuth2 Provider ──────────────────────────────────────────────────────


class OAuth2Provider(ExternalAuthProvider):
    """通用 OAuth2 Authorization Code + PKCE Provider。

    配置文件 config/oauth_providers.json 驱动，一个条目 = 一个 Provider 实例。
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self.provider_id = config["id"]
        self.provider_name = config.get("name", self.provider_id)
        self._client_id = config["client_id"]
        self._client_secret = _resolve_secret(config.get("client_secret", ""))
        self._authorize_url = config["authorize_url"]
        self._token_url = config["token_url"]
        self._userinfo_url = config["userinfo_url"]
        self._scope = config.get("scope", "openid profile email")
        self._role_mapping: Dict[str, str] = config.get("role_mapping", {})
        self._pkce_required = config.get("pkce_required", True)
        self._redirect_uri_template = config.get("redirect_uri_template", "")
        self._enabled = config.get("enabled", False)

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    def get_authorization_url(
        self,
        state: str,
        redirect_uri: str,
        code_verifier: str = "",
    ) -> str:
        """生成 OAuth2 Authorization URL。

        - state: 防 CSRF 随机令牌
        - redirect_uri: 回调 URL
        - code_verifier: PKCE code_verifier（若 pkce_required=True 则为必传）
        """
        params: Dict[str, str] = {
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "scope": self._scope,
            "state": state,
        }
        if self._pkce_required and code_verifier:
            params["code_challenge"] = _pkce_challenge(code_verifier)
            params["code_challenge_method"] = "S256"
        return f"{self._authorize_url}?{urlencode(params)}"

    async def exchange_and_fetch_profile(
        self,
        code: str,
        redirect_uri: str,
        code_verifier: str = "",
    ) -> ExternalUserProfile:
        """用 authorization code 交换 token，再拉取 userinfo。

        由于无 async HTTP 库依赖，使用同步 aiohttp 兼容写法。
        实际运行时调用方可通过 httpx/requests 自行实现，本类提供纯数据组装逻辑。
        subclasses 或在 endpoint 层完成 HTTP 调用后传入 token_data。
        """
        # 子类或调用方应在此完成 HTTP 交换
        raise NotImplementedError("exchange_and_fetch_profile 需在 endpoint 层调用 HTTP")


def _load_oauth2_providers() -> Dict[str, OAuth2Provider]:
    """从配置文件加载所有已启用的 OAuth2 Provider。"""
    entries = _load_json_config("oauth_providers.json")
    if not isinstance(entries, list):
        return {}
    providers: Dict[str, OAuth2Provider] = {}
    for entry in entries:
        try:
            p = OAuth2Provider(entry)
            if p.is_enabled:
                providers[p.provider_id] = p
        except Exception as e:
            logger.warning(f"加载 OAuth2 provider {entry.get('id', '?')} 失败: {e}")
    return providers


# ── LTI 1.3 Provider ─────────────────────────────────────────────────────


class LTI13Provider(ExternalAuthProvider):
    """LTI 1.3 Platform 端 Provider。

    配置文件 config/lti_platforms.json 驱动。
    每个条目对应一个外部 LTI Platform（如 Canvas、Moodle）。
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self.provider_id = config.get("issuer", "").replace("https://", "").replace("/", "_")
        self.provider_name = config.get("issuer", "")
        self._issuer = config["issuer"]
        self._client_id = config.get("client_id", "")
        self._auth_login_url = config.get("auth_login_url", "")
        self._auth_token_url = config.get("auth_token_url", "")
        self._jwks_url = config.get("jwks_url", "")
        self._deployment_ids: list = config.get("deployment_ids", [])
        self._role_mapping: Dict[str, str] = config.get("role_mapping", {})
        self._enabled = config.get("enabled", False)

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    @property
    def issuer(self) -> str:
        return self._issuer

    def get_authorization_url(self, state: str, **kwargs: Any) -> str:
        """LTI 1.3 OIDC 启动：生成重定向到 LTI Platform 的 URL。

        参数由 LTI 启动请求提供：
        - login_hint: 平台端的用户登录提示
        - lti_message_hint: JWT 消息提示
        - target_link_uri: 目标资源链接
        """
        login_hint = kwargs.get("login_hint", "")
        lti_message_hint = kwargs.get("lti_message_hint", "")
        nonce = secrets.token_urlsafe(32)
        params: Dict[str, str] = {
            "scope": "openid",
            "response_type": "id_token",
            "client_id": self._client_id,
            "redirect_uri": kwargs.get("redirect_uri", ""),
            "login_hint": login_hint,
            "lti_message_hint": lti_message_hint,
            "state": state,
            "nonce": nonce,
            "prompt": "none",
            "response_mode": "form_post",
        }
        return f"{self._auth_login_url}?{urlencode(params)}"

    async def exchange_and_fetch_profile(self, **kwargs: Any) -> ExternalUserProfile:
        """LTI 1.3 id_token 验证 + 用户身份解析。

        接收 POST /lti/launch 的 id_token（已由 endpoint 层解码验证），
        提取 LTI claims 构造 ExternalUserProfile。
        """
        claims: Dict[str, Any] = kwargs.get("claims", {})
        external_id = str(claims.get("sub", ""))
        name = claims.get("name", claims.get("email", external_id))
        email = claims.get("email", "")

        # 解析 LTI roles claim
        roles_list: list = claims.get("https://purl.imsglobal.org/spec/lti/claim/roles", [])
        role_hint = ""
        for role_uri in roles_list:
            short = role_uri.split("#")[-1].lower() if "#" in role_uri else ""
            if short and short not in ("member",):
                role_hint = short
                break
        if not role_hint and roles_list:
            role_hint = "learner"

        return ExternalUserProfile(
            external_id=external_id,
            provider=self.provider_id,
            provider_name=self.provider_name,
            display_name=name,
            email=email,
            role_hint=role_hint,
            extra_claims=claims,
        )


# ── 身份桥接 ─────────────────────────────────────────────────────────────


def _create_shadow_user(
    profile: ExternalUserProfile,
    provider_tenant_id: str = "",
) -> User:
    """为外部用户创建极简本地"影子用户"。

    影子用户特征：
    - 无密码（password_hash = None）
    - 无 license_key（license_status = external）
    - 无法通过本地三因素登录
    """
    user_manager = get_user_manager()
    uid = f"ext_{profile.provider}_{profile.external_id}"
    now = datetime.now(timezone.utc).isoformat()

    user = User(
        user_id=uid,
        username=f"{profile.provider_name or profile.provider}_{profile.display_name}",
        email=profile.email,
        password_hash=None,
        created_at=now,
        role=None,
        license_key_hash=None,
        license_status="external",
        platform_role="user",
        default_tenant_id=provider_tenant_id or "",
    )
    user_manager._persist_user_pg(user, tenant_id=provider_tenant_id or user.default_tenant_id)
    logger.info(f"创建影子用户 {uid} ← {profile.provider}/{profile.external_id}")
    return user


def map_external_identity_to_local(
    profile: ExternalUserProfile,
    *,
    provider_tenant_id: str = "",
) -> AuthBridgeResult:
    """将外部身份投影到本地 User——查映射表，不存在则创建。

    返回 AuthBridgeResult，调用方据此签发 JWT。
    """
    from database.bridges.auth_external_identity_bridge import ExternalIdentityBridge

    bridge = ExternalIdentityBridge()
    is_new = False

    # 1. 查现有映射
    existing = bridge.find_local_user(profile.provider, profile.external_id)

    if existing and existing.get("local_user_id"):
        # 复用已有映射
        user_manager = get_user_manager()
        user = user_manager.get_user(existing["local_user_id"])
        if not user:
            # 映射记录存在但 User 行丢失，视为新用户
            user = _create_shadow_user(profile, provider_tenant_id)
            is_new = True
        # 更新最近登录时间
        try:
            bridge.update_last_login(profile.provider, profile.external_id)
        except Exception:
            pass
    else:
        # 首次登录：创建影子用户 + 建立映射
        user = _create_shadow_user(profile, provider_tenant_id)
        try:
            bridge.link_identity(
                provider=profile.provider,
                external_id=profile.external_id,
                local_user_id=user.user_id,
                claims=profile.extra_claims,
            )
        except Exception:
            pass
        is_new = True

    # 3. 角色映射
    canonical_role = "viewer"  # 默认
    if profile.role_hint:
        canonical_role = normalize_role(profile.role_hint, default="viewer")

    return AuthBridgeResult(
        local_user=user,
        is_new_user=is_new,
        canonical_role=canonical_role,
        auth_mode=profile.provider,
    )


# ── 全局 provider 注册表 ────────────────────────────────────────────────

_OAUTH2_PROVIDERS: Optional[Dict[str, OAuth2Provider]] = None
_LTI13_PROVIDERS: Optional[Dict[str, LTI13Provider]] = None


def get_oauth2_providers() -> Dict[str, OAuth2Provider]:
    """获取所有已启用的 OAuth2 Provider 注册表。延迟加载 + 缓存。"""
    global _OAUTH2_PROVIDERS
    if _OAUTH2_PROVIDERS is None:
        _OAUTH2_PROVIDERS = _load_oauth2_providers()
    return _OAUTH2_PROVIDERS


def get_lti13_providers() -> Dict[str, LTI13Provider]:
    """获取所有已启用的 LTI 1.3 Platform 注册表。延迟加载 + 缓存。"""
    global _LTI13_PROVIDERS
    if _LTI13_PROVIDERS is None:
        entries = _load_json_config("lti_platforms.json")
        if not isinstance(entries, list):
            _LTI13_PROVIDERS = {}
        else:
            providers: Dict[str, LTI13Provider] = {}
            for entry in entries:
                try:
                    p = LTI13Provider(entry)
                    if p.is_enabled:
                        providers[p.provider_id] = p
                except Exception as e:
                    logger.warning(f"加载 LTI platform {entry.get('issuer', '?')} 失败: {e}")
            _LTI13_PROVIDERS = providers
    return _LTI13_PROVIDERS


def get_oauth2_provider(provider_id: str) -> Optional[OAuth2Provider]:
    """获取指定 OAuth2 Provider。"""
    return get_oauth2_providers().get(provider_id)


def get_lti13_provider_by_issuer(issuer: str) -> Optional[LTI13Provider]:
    """按 issuer URL 查找 LTI 1.3 Provider。"""
    for p in get_lti13_providers().values():
        if p.issuer == issuer:
            return p
    return None


# ── Session 临时存储（OAuth2 state / PKCE verifier / LTI nonce）───────

# 简单的内存 dict（生产环境应换 Redis）
_AUTH_SESSION_STORE: Dict[str, Dict[str, Any]] = {}

_AUTH_SESSION_TTL_S = 600  # 10 分钟


def _cleanup_expired() -> None:
    """清理过期 session 条目。"""
    now = time.time()
    expired = [k for k, v in _AUTH_SESSION_STORE.items() if v.get("_ts", 0) + _AUTH_SESSION_TTL_S < now]
    for k in expired:
        del _AUTH_SESSION_STORE[k]


def store_oauth_state(state: str, code_verifier: str, redirect_after: str = "/") -> None:
    """存储 OAuth2 state ↔ code_verifier 临时映射。"""
    _cleanup_expired()
    _AUTH_SESSION_STORE[f"oauth_{state}"] = {
        "code_verifier": code_verifier,
        "redirect_after": redirect_after,
        "_ts": time.time(),
    }


def pop_oauth_state(state: str) -> Tuple[str, str]:
    """一次性消费 OAuth2 state，返回 (code_verifier, redirect_after)。"""
    key = f"oauth_{state}"
    data = _AUTH_SESSION_STORE.pop(key, None)
    if data is None:
        return ("", "/")
    return (data.get("code_verifier", ""), data.get("redirect_after", "/"))


def store_lti_nonce(state: str, nonce: str) -> None:
    """存储 LTI OIDC state ↔ nonce 映射。"""
    _cleanup_expired()
    _AUTH_SESSION_STORE[f"lti_{state}"] = {"nonce": nonce, "_ts": time.time()}


def pop_lti_state(state: str) -> str:
    """一次性消费 LTI OIDC state，返回 nonce。"""
    key = f"lti_{state}"
    data = _AUTH_SESSION_STORE.pop(key, None)
    if data is None:
        return ""
    return data.get("nonce", "")
