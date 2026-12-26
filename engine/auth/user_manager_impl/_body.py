"""user_manager.py body — ADR-0230 Phase 1 拆分。"""

import json
import secrets
import os
import time
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta
from uuid import uuid4
from enum import Enum

from auth.authorization import normalize_role
from auth.auth_backend_config import get_auth_backend
from auth.password import hash_password_plain, upgrade_hash_if_needed, verify_password
from utils.storage_roots import get_auth_data_root

__all__ = [
    'UserRole',
    'User',
    'Session',
    '_atomic_write_json',
    'UserManager',
    'get_user_manager',
    'register_user',
]

class UserRole(str, Enum):
    """User role enumeration."""
    OWNER = "owner"
    ADMIN = "admin"
    PIPELINE_ADMIN = "pipeline_admin"
    EDITOR = "editor"
    VIEWER = "viewer"
    REVIEWER = "reviewer"  # 兼容旧配置，运行时收口为 viewer
    GUEST = "guest"
    USER = "user"  # 保持兼容，等同于 viewer


class User:
    """Represents a user."""

    def __init__(
        self,
        user_id: str,
        username: str,
        email: str,
        password_hash: str,
        created_at: Optional[str] = None,
        role: str = UserRole.USER.value,
        license_key_hash: Optional[str] = None,
        hardware_fingerprint: Optional[str] = None,
        license_bound_at: Optional[str] = None,
        license_status: str = "unbound",
        deleted_at: Optional[str] = None,
        password_algo: Optional[str] = None,
        platform_role: str = "user",
        default_tenant_id: Optional[str] = None,
        avatar_url: Optional[str] = None,
    ):
        """
        Initialize a user.
        
        Args:
            user_id: Unique user ID
            username: Username
            email: Email address
            password_hash: Hashed password
            created_at: Creation timestamp
            role: User role (default: USER)
            license_key_hash: Hashed license key (optional)
            hardware_fingerprint: Hardware fingerprint (optional)
            license_bound_at: License binding timestamp (optional)
            license_status: License status - unbound, bound, unbound_pending
            deleted_at: Soft delete timestamp (optional)
        """
        self.user_id = user_id
        self.username = username
        self.email = email
        self.password_hash = password_hash
        self.created_at = created_at or datetime.now().isoformat()
        self.projects: List[str] = []  # List of project IDs
        # 波 C-3 · ADR-0013 · role 改 @property 只读推导 · _role 为内部字段
        # __init__ 里直接写 _role（不触发 setter warning）· 因为是构造期
        self._role = normalize_role(role, default=UserRole.USER.value)
        self.license_key_hash = license_key_hash
        self.hardware_fingerprint = hardware_fingerprint
        self.license_bound_at = license_bound_at
        self.license_status = license_status
        self.deleted_at = deleted_at
        self.password_algo = password_algo or "sha256"
        self.platform_role = platform_role or "user"
        self.default_tenant_id = default_tenant_id
        self.avatar_url = avatar_url

    # ──────────── 波 C-3 · role 字段只读化 · ADR-0013 ────────────
    #
    # 读：返回 _role 内部字段（构造期 / from_dict / _pg_row_to_user 都落在这）
    # 写：setter 仍允许（避免打穿历史代码 · 过渡期软抑制）· 打 DeprecationWarning
    #     · 业务代码应改调 UserManager.set_role_on_tenant(user, tid, role)
    #     · 下一波（D 或 C-3.1）升级为 AttributeError
    #
    # to_dict 走 self.role → property getter · 不触发 warning
    # 源码里 self._role = X 属于白名单（构造期/迁移期）· 不触发 warning

    @property
    def role(self) -> str:
        return getattr(self, "_role", "") or UserRole.USER.value

    @role.setter
    def role(self, value) -> None:
        # 接受 UserRole 枚举 / 字符串
        raw = getattr(value, "value", value)
        self._role = normalize_role(raw, default=UserRole.USER.value)
        # warning 仅在运行期代码触发 · __init__ 走 self._role 直写避免噪音
        import warnings
        warnings.warn(
            "User.role 直接赋值已废除（ADR-0013 · 波 C-3）· 请改调"
            " UserManager.set_role_on_tenant(user, tenant_id, role)。"
            "当前赋值仅更新 in-memory · 不会同步到 auth_memberships SSOT。",
            DeprecationWarning,
            stacklevel=2,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "user_id": self.user_id,
            "username": self.username,
            "email": self.email,
            "password_hash": self.password_hash,
            "created_at": self.created_at,
            "projects": self.projects,
            "role": self.role,
            "license_key_hash": self.license_key_hash,
            "hardware_fingerprint": self.hardware_fingerprint,
            "license_bound_at": self.license_bound_at,
            "license_status": self.license_status,
            "deleted_at": getattr(self, "deleted_at", None),
            "password_algo": getattr(self, "password_algo", "sha256"),
            "platform_role": getattr(self, "platform_role", "user"),
            "default_tenant_id": getattr(self, "default_tenant_id", None),
            "avatar_url": getattr(self, "avatar_url", None),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "User":
        """Create from dictionary."""
        user = cls(
            user_id=data["user_id"],
            username=data["username"],
            email=data["email"],
            password_hash=data["password_hash"],
            created_at=data.get("created_at"),
            role=normalize_role(data.get("role", UserRole.USER.value), default=UserRole.USER.value),
            license_key_hash=data.get("license_key_hash"),
            hardware_fingerprint=data.get("hardware_fingerprint"),
            license_bound_at=data.get("license_bound_at"),
            license_status=data.get("license_status", "unbound"),
            deleted_at=data.get("deleted_at"),
            password_algo=data.get("password_algo"),
            platform_role=data.get("platform_role", "user"),
            default_tenant_id=data.get("default_tenant_id"),
            avatar_url=data.get("avatar_url"),
        )
        user.projects = data.get("projects", [])
        return user

    # ──────────── 波 C-3 · 白名单直写入口 · 供内部/迁移期使用 ────────────
    def _set_role_internal(self, value) -> None:
        """内部/迁移期使用 · 不触发 DeprecationWarning。

        允许使用场景：
          - _pg_row_to_user 从 PG 重建 User（_role 从 memberships[0] 推导）
          - from_dict 反序列化（但 from_dict 本身走 __init__ · 已 OK）
          - UserManager.set_role_on_tenant 内部写 in-memory 镜像（真正的 SSOT 在 upsert_membership）

        业务代码**禁止**直接调 · 应走 UserManager.set_role_on_tenant(user, tid, role)。"""
        raw = getattr(value, "value", value)
        self._role = normalize_role(raw, default=UserRole.USER.value)


class Session:
    """Represents a user session."""
    
    def __init__(
        self,
        session_id: str,
        user_id: str,
        expires_at: datetime,
        created_at: Optional[datetime] = None,
        created_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        auth_source: Optional[str] = None,
        active_tenant_id: Optional[str] = None,
    ):
        """
        Initialize a session.
        
        Args:
            session_id: Unique session ID
            user_id: User ID
            expires_at: Expiration time
        """
        self.session_id = session_id
        self.user_id = user_id
        self.expires_at = expires_at
        self.created_at = created_at or datetime.now()
        self.created_ip = created_ip
        self.user_agent = user_agent
        self.auth_source = auth_source
        self.active_tenant_id = active_tenant_id
    
    def is_expired(self) -> bool:
        """Check if session is expired."""
        return datetime.now() > self.expires_at
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "expires_at": self.expires_at.isoformat(),
            "created_at": self.created_at.isoformat(),
            "created_ip": self.created_ip,
            "user_agent": self.user_agent,
            "auth_source": self.auth_source,
            "active_tenant_id": getattr(self, "active_tenant_id", None),
        }


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    temp_path = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, indent=2, ensure_ascii=False, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


class UserManager:
    """
    User Manager.
    
    Manages user accounts, authentication, and sessions.
    """
    
    def __init__(self, storage_path: Optional[str] = None):
        """
        Initialize user manager.
        
        Args:
            storage_path: Path to store user data (default: from environment variable or "data/auth")
        """
        # 从环境变量获取存储路径，如果没有则使用默认值
        if storage_path is None:
            self.storage_path = get_auth_data_root()
        else:
            self.storage_path = Path(storage_path).resolve()
        self.storage_path.mkdir(parents=True, exist_ok=True)
        
        self.users_file = self.storage_path / "users.json"
        self.sessions_file = self.storage_path / "sessions.json"
        # 波 C-5 · ADR-0013 · JSON 模式的 membership SSOT（和 PG auth_memberships 语义对齐）
        # 结构：{ user_id: [ {tenant_id, role, joined_at}, ... ] }
        # 存在时优先于 users.json.role · users.json.role 逐步退化为 deprecated
        self.memberships_file = self.storage_path / "memberships.json"
        
        self.users: Dict[str, User] = {}
        self.sessions: Dict[str, Session] = {}
        
        # Load existing data
        self._load_users()
        self._load_sessions()
        
        # Clean expired sessions
        self._clean_expired_sessions()

        # PERF dispatch: 合并同请求栈内对 sessions.json/users.json 的连续全量重读
        # 初始为负窗，保证进程启动后第一次 refresh_from_disk 必执行
        self._last_users_refresh_mono: float = -1_000.0
        self._last_sessions_refresh_mono: float = -1_000.0

    def invalidate_disk_refresh_debounce(self) -> None:
        """持久化会话/用户后调用，使下一次 refresh 立即读盘。"""
        self._last_users_refresh_mono = -1_000.0
        self._last_sessions_refresh_mono = -1_000.0

    def _storage_pg(self) -> bool:
        try:
            from database.storage_bridge import storage

            return bool(storage.is_db)
        except Exception:
            return False

    def _load_users_json(self) -> None:
        if self.users_file.exists():
            with open(self.users_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                self.users = {
                    uid: User.from_dict(udata) for uid, udata in data.items()
                }
        else:
            self.users = {}
        # 波 C-5 · 若 memberships.json 存在 · 用其覆盖每个 user._role（SSOT 优先级）
        self._overlay_memberships_json()

    def _load_memberships_json(self) -> Dict[str, List[Dict[str, Any]]]:
        """读取 memberships.json · 不存在或异常返空 dict。波 C-5 · ADR-0013。"""
        if not self.memberships_file.exists():
            return {}
        try:
            with open(self.memberships_file, "r", encoding="utf-8") as f:
                raw = json.load(f)
                if not isinstance(raw, dict):
                    return {}
                # 归一化：每值应为 list
                out: Dict[str, List[Dict[str, Any]]] = {}
                for uid, lst in raw.items():
                    if isinstance(lst, list):
                        out[str(uid)] = lst
                return out
        except Exception:
            return []  # type: ignore[return-value]  # 返 [] 让上游兜底

    def _overlay_memberships_json(self) -> None:
        """波 C-5 · 将 memberships.json 的 role 覆盖 in-memory User._role。

        优先级（JSON 模式）：memberships.json > users.json.role。
        选取策略：取该 user 的首条 membership（稳定序 · 与 PG 一致）。
        不覆盖 default_tenant_id（已由 users.json 控制）。
        """
        membs = self._load_memberships_json()
        if not membs or not isinstance(membs, dict):
            return
        for uid, lst in membs.items():
            user = self.users.get(uid)
            if not user or not lst:
                continue
            first = lst[0] if lst else {}
            r = first.get("role")
            if r:
                try:
                    user._set_role_internal(r)  # 白名单入口 · 不触发 DeprecationWarning
                except Exception:
                    pass

    def _save_memberships_json(self) -> None:
        """波 C-5 · 从 in-memory users 推出 memberships.json。

        推导规则（JSON 模式无 PG 时）：
          每个 user 一条默认 membership：
            tenant_id = user.default_tenant_id or "personal-{uid}"
            role = user._role
            joined_at = user.created_at
        现实中 JSON 模式通常单租户使用 · 这条推导足以。
        多租户 / group_roles 要进阶 → 应走 PG 模式。
        """
        data: Dict[str, List[Dict[str, Any]]] = {}
        for uid, user in self.users.items():
            tid = getattr(user, "default_tenant_id", None) or f"personal-{uid}"
            role = getattr(user, "_role", None) or UserRole.USER.value
            data[uid] = [
                {
                    "tenant_id": tid,
                    "role": role,
                    "joined_at": getattr(user, "created_at", None),
                }
            ]
        _atomic_write_json(self.memberships_file, data)

    def _load_users_from_pg(self) -> None:
        from database.storage_bridge import storage

        if not storage.is_db:
            return
        ad = storage.auth_domain
        rows = ad.list_users()
        user_ids = [r["user_id"] for r in rows]
        # 批量加载所有 memberships（消除 N+1）
        all_memberships = ad.memberships_for_users_batch(user_ids) if user_ids else {}
        self.users = {}
        for row in rows:
            u = self._pg_row_to_user(
                row, ad, preloaded=all_memberships.get(row["user_id"], [])
            )
            self.users[u.user_id] = u

    def _pg_row_to_user(
        self, row: Dict[str, Any], ad: Any, preloaded: Optional[List[Dict[str, Any]]] = None
    ) -> "User":
        mids = preloaded if preloaded is not None else ad.memberships_for_user(row["user_id"])
        projects: List[str] = []
        primary_role = UserRole.USER.value
        default_tid: Optional[str] = None
        for m in mids:
            pj = m.get("projects_json") or "[]"
            try:
                for pid in json.loads(pj):
                    if pid not in projects:
                        projects.append(pid)
            except Exception:
                pass
        if mids:
            default_tid = mids[0].get("tenant_id")
            primary_role = normalize_role(mids[0].get("role"), UserRole.USER.value)
        user = User(
            user_id=row["user_id"],
            username=row["username"],
            email=str(row["email"]),
            password_hash=row["password_hash"],
            created_at=row.get("created_at"),
            role=primary_role,
            license_key_hash=row.get("license_key_hash"),
            hardware_fingerprint=row.get("hardware_fingerprint"),
            license_bound_at=row.get("license_bound_at"),
            license_status=row.get("license_status", "unbound"),
            deleted_at=row.get("deleted_at"),
            password_algo=row.get("password_algo", "sha256"),
            platform_role=row.get("platform_role", "user"),
            default_tenant_id=default_tid,
            avatar_url=row.get("avatar_url"),
        )
        user.projects = projects
        return user

    def _overlay_pg_users_dual(self) -> None:
        from database.storage_bridge import storage

        if not storage.is_db:
            return
        ad = storage.auth_domain
        for row in ad.list_users():
            u = self._pg_row_to_user(row, ad)
            self.users[u.user_id] = u

    def _persist_user_pg(
        self,
        user: User,
        *,
        tenant_id: Optional[str] = None,
        role: Optional[str] = None,
    ) -> None:
        """持久化 user 到 PG。

        Args:
            user: 目标 user。
            tenant_id: 可选 · 若给定则 membership 只写这个 tenant（admin 跨租户改
                role 的精准写面 · V14-E-2 药 IV）；不给则继续写 `user.default_tenant_id`
                以保持向后兼容。
            role: 可选 · ADR-0020 Sprint 2（S-11）· 调用者显式决议 role 时传入 ·
                绕开 `user.role` property · 为 Sunset 铺路。不传则兼容读 `user.role`
                （过渡期 · Sprint 6 连同 property 一并删除）。

        V14-E-2 药 IV（2026-04-21）：
            历史上 admin 在 UI 想把 dashan 的 role 改成 editor · 后端无脑写到
            `user.default_tenant_id`（通常是 dashan 的 personal 租户），导致 admin
            视角下"改了没生效"。加 tenant_id 形参后 · 前端可以带当前租户上下文
            精准写那个 tenant 的 membership · personal 不受影响 · 其他 tenant 不受影响。
        """
        from database.storage_bridge import storage

        if not storage.is_db:
            return
        storage.auth_domain.upsert_user(
            {
                "user_id": user.user_id,
                "username": user.username,
                "email": user.email,
                "password_hash": user.password_hash,
                "password_algo": getattr(user, "password_algo", "sha256"),
                "created_at": user.created_at,
                "status": "active" if not getattr(user, "deleted_at", None) else "deleted",
                "hardware_fingerprint": user.hardware_fingerprint,
                "license_key_hash": user.license_key_hash,
                "license_bound_at": user.license_bound_at,
                "license_status": user.license_status,
                "platform_role": getattr(user, "platform_role", "user"),
                "avatar_url": getattr(user, "avatar_url", None),
                "deleted_at": getattr(user, "deleted_at", None),
            }
        )
        tid = tenant_id or getattr(user, "default_tenant_id", None)
        if tid:
            # ADR-0020 Sprint 2 · S-11 · 优先吃调用者显式决议的 role · 无则兼容读（过渡期）
            effective_role = role if role is not None else user.role
            storage.auth_domain.upsert_membership(
                {
                    "tenant_id": tid,
                    "user_id": user.user_id,
                    "role": effective_role,
                    "projects_json": json.dumps(user.projects or [], ensure_ascii=False),
                }
            )

    def _ensure_default_tenant_for_user(self, user: User) -> None:
        """为新用户创建 personal 租户与 owner 成员关系。"""
        from database.storage_bridge import storage

        if not storage.is_db:
            return
        tid = str(uuid4())
        slug_base = "".join(
            c if c.isalnum() or c in "-_" else "-" for c in (user.username or "user")
        ).strip("-") or "user"
        slug = f"{slug_base}-personal"[:120]
        ad = storage.auth_domain
        # slug 冲突时追加短后缀
        if ad.get_tenant_by_slug(slug):
            slug = f"{slug}-{tid[:8]}"
        display = user.username or user.email or slug
        ad.upsert_tenant(
            {
                "tenant_id": tid,
                "slug": slug,
                "display_name": display,
                "plan": "standard",
                "status": "active",
                "license_key_hash": user.license_key_hash,
                "owner_user_id": user.user_id,
                "created_at": datetime.now().isoformat(),
                "deleted_at": None,
            }
        )
        ad.upsert_membership(
            {
                "tenant_id": tid,
                "user_id": user.user_id,
                "role": UserRole.ADMIN.value,
                "projects_json": json.dumps(user.projects or [], ensure_ascii=False),
            }
        )
        user.default_tenant_id = tid

    def _join_invited_tenant(
        self,
        user: User,
        tenant_id: str,
        *,
        role: Optional[str] = None,
    ) -> None:
        """受邀注册：加入已有租户，不创建 personal 租户。

        ADR-0020 Sprint 2（S-12）· `role` 形参为调用者显式决议入口 · 绕开
        `user.role` property · 不传则兼容读（过渡期 · Sprint 6 连同 property 一并删除）。
        """
        from database.storage_bridge import storage

        if not storage.is_db:
            return
        ad = storage.auth_domain
        t = ad.get_tenant(tenant_id)
        if not t:
            raise ValueError(f"租户不存在: {tenant_id}")
        user.default_tenant_id = tenant_id
        effective_role = role if role is not None else user.role

        # Phase 2: product-domain role gate (fail-open)
        try:
            from auth.product_role_registry import validate_role_for_tenant, get_product_for_tenant
            from auth.authorization import normalize_role
            product_key = get_product_for_tenant(tenant_id)
            if product_key and not validate_role_for_tenant(tenant_id, effective_role):
                effective_role = normalize_role("viewer", "viewer")
        except Exception:
            pass  # fail-open: registry unavailable → keep original role

        ad.upsert_membership(
            {
                "tenant_id": tenant_id,
                "user_id": user.user_id,
                "role": effective_role,
                "projects_json": json.dumps(user.projects or [], ensure_ascii=False),
            }
        )

    def refresh_from_disk(self, users: bool = True, sessions: bool = True) -> None:
        """
        Reload auth state from disk.

        File-backed auth data may be updated by another running server instance.
        Refresh before critical auth operations so login/logout/unbind always use
        the latest persisted state instead of a stale in-memory singleton copy.
        """
        if not hasattr(self, "_last_users_refresh_mono"):
            self._last_users_refresh_mono = -1_000.0
            self._last_sessions_refresh_mono = -1_000.0
        deb = float(os.getenv("AUTH_DISK_REFRESH_DEBOUNCE_SEC", "0.08") or "0.08")
        now = time.monotonic()
        if deb > 0:
            if users and (now - self._last_users_refresh_mono) < deb:
                users = False
            if sessions and (now - self._last_sessions_refresh_mono) < deb:
                sessions = False
            if not users and not sessions:
                return
        if users:
            self._load_users()
            self._last_users_refresh_mono = time.monotonic()
        if sessions:
            self._load_sessions()
            self._clean_expired_sessions()
            self._last_sessions_refresh_mono = time.monotonic()

    def register_user(
        self,
        username: str,
        email: str,
        password: str,
        role: Optional[UserRole] = None,
        *,
        tenant_id: Optional[str] = None,
    ) -> str:
        """
        Register a new user.
        
        Args:
            username: Username
            email: Email address
            password: Plain text password
            role: User role (default: UserRole.USER)
            
        Returns:
            User ID
            
        Raises:
            ValueError: If username or email already exists
        """
        # Check if username exists
        if any(u.username == username for u in self.users.values()):
            raise ValueError(f"Username '{username}' already exists")
        
        # Check if email exists
        if any(u.email == email for u in self.users.values()):
            raise ValueError(f"Email '{email}' already exists")

        # 密码策略（强度；history 在 register 阶段为空，仅做强度校验）
        try:
            from auth.password_policy import evaluate_strength, record_history
            ok, detail = evaluate_strength(password, email=email, username=username)
            if not ok:
                raise ValueError(f"密码不合规: {detail}")
        except ValueError:
            raise
        except Exception:
            # 策略模块不可用时保持旧行为（不阻断开发）
            pass

        # Create user
        user_id = str(uuid4())
        password_hash, algo = hash_password_plain(password)
        
        # 确定角色（邀请租户时与 membership 对齐，经 normalize_role）
        from auth.authorization import normalize_role

        if role is None:
            user_role = UserRole.USER.value
        elif isinstance(role, UserRole):
            user_role = role.value
        else:
            user_role = normalize_role(str(role), UserRole.USER.value)
        
        user = User(
            user_id=user_id,
            username=username,
            email=email,
            password_hash=password_hash,
            role=user_role,
            password_algo=algo,
        )

        self.users[user_id] = user
        # V14-E-2 根治（2026-04-21）：改 update_user 单写 · 禁 _save_users 反模式
        # 新用户即使全量也只影响本人 · 但 _save_users 会把 in-memory 其他用户按
        # mids[0] 推出的漂 role 一起灌回 PG · 是第二个触发点
        self.update_user(user)
        if self._storage_pg() and get_auth_backend() in ("pg", "dual"):
            if tenant_id:
                # ADR-0020 Sprint 2 · S-12 · 显式传已决议的 user_role · 不再让底层读 user.role
                self._join_invited_tenant(user, tenant_id, role=user_role)
            else:
                self._ensure_default_tenant_for_user(user)
            self.update_user(user)

        try:
            from auth.password_policy import record_history
            record_history(user_id, password)
        except Exception:
            pass

        return user_id
    
    def authenticate(
        self,
        username: str,
        password: str
    ) -> Optional[str]:
        """
        Authenticate a user.
        
        Args:
            username: Username
            password: Plain text password
            
        Returns:
            User ID if successful, None otherwise
        """
        self.refresh_from_disk(users=True, sessions=False)

        # Find user by username
        user = None
        for u in self.users.values():
            if u.username == username:
                user = u
                break
        
        if not user:
            return None

        algo = getattr(user, "password_algo", None) or "sha256"
        if not verify_password(password, user.password_hash, algo):
            return None
        upgraded = upgrade_hash_if_needed(password, user.password_hash, algo)
        if upgraded:
            user.password_hash, user.password_algo = upgraded
            # V14-E-2 根治：hash 算法升级只需 1 用户单写 · 原 _save_users 会在每次
            # "算法升级登录"时把 in-memory 漂 role 灌全员 PG · 第三个触发点
            self.update_user(user)

        return user.user_id
    
    def create_session(
        self,
        user_id: str,
        duration_hours: int = 24,
        *,
        created_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
        auth_source: Optional[str] = None,
        active_tenant_id: Optional[str] = None,
    ) -> str:
        """
        Create a session for a user.
        
        Args:
            user_id: User ID
            duration_hours: Session duration in hours
            
        Returns:
            Session ID
        """
        self.refresh_from_disk(users=False, sessions=True)

        session_id = secrets.token_urlsafe(32)
        expires_at = datetime.now() + timedelta(hours=duration_hours)
        
        u = self.users.get(user_id)
        tid = active_tenant_id or (
            getattr(u, "default_tenant_id", None) if u else None
        )
        session = Session(
            session_id=session_id,
            user_id=user_id,
            expires_at=expires_at,
            created_ip=created_ip,
            user_agent=user_agent,
            auth_source=auth_source,
            active_tenant_id=tid,
        )
        
        self.sessions[session_id] = session
        self._save_sessions()
        
        return session_id

    def get_session(self, session_id: str) -> Optional[Session]:
        """Get raw session metadata by session ID."""
        self.refresh_from_disk(users=False, sessions=True)
        return self.sessions.get(session_id)
    
    def get_user(self, user_id: str) -> Optional[User]:
        """
        Get user by user ID.
        
        Args:
            user_id: User ID
            
        Returns:
            User or None if not found
        """
        self.refresh_from_disk(users=True, sessions=False)
        return self.users.get(user_id)
    
    def get_user_from_session(self, session_id: str) -> Optional[User]:
        """
        Get user from session.
        
        Args:
            session_id: Session ID
            
        Returns:
            User or None if session invalid/expired
        """
        self.refresh_from_disk(users=True, sessions=True)

        session = self.sessions.get(session_id)
        if not session:
            return None
        
        if session.is_expired():
            del self.sessions[session_id]
            self._save_sessions()
            return None
        
        return self.users.get(session.user_id)

    def revoke_sessions_for_user(self, user_id: str) -> int:
        """
        撤销某用户的全部会话（解绑设备后调用，使该用户下次请求即未登录）。
        Returns:
            被删除的会话数量。
        """
        self.refresh_from_disk(users=False, sessions=True)

        to_remove = [sid for sid, s in self.sessions.items() if s.user_id == user_id]
        for sid in to_remove:
            del self.sessions[sid]
        if self._storage_pg() and get_auth_backend() in ("pg", "dual"):
            try:
                from database.storage_bridge import storage

                storage.auth_domain.revoke_sessions_for_user(user_id)
            except Exception:
                pass
        if to_remove:
            self._save_sessions()
        return len(to_remove)

    def get_sessions_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        """获取某用户的全部会话列表（管理员用）。返回 [{session_id, user_id, expires_at}, ...]"""
        self.refresh_from_disk(users=False, sessions=True)
        out = []
        for sid, s in self.sessions.items():
            if s.user_id == user_id and not s.is_expired():
                out.append({
                    "session_id": sid[:16] + "...",  # 脱敏
                    "user_id": user_id,
                    "expires_at": s.expires_at.isoformat(),
                    "created_at": s.created_at.isoformat(),
                    "created_ip": s.created_ip,
                    "user_agent": s.user_agent,
                    "auth_source": s.auth_source,
                })
        return out

    def change_password(self, user_id: str, old_password: str, new_password: str) -> bool:
        """用户自助修改密码（需验证旧密码）。成功返回 True，失败返回 False。

        V14-E-1 闭环修复：改用 `update_user(user)` 精准单写。
        """
        user = self.users.get(user_id)
        if not user or getattr(user, "deleted_at", None):
            return False
        algo = getattr(user, "password_algo", None) or "sha256"
        if not verify_password(old_password, user.password_hash, algo):
            return False
        try:
            from auth.password_policy import validate_and_check, record_history
            ok, detail = validate_and_check(
                user_id=user_id,
                password=new_password,
                email=getattr(user, "email", None),
                username=getattr(user, "username", None),
            )
            if not ok:
                raise ValueError(detail)
        except ValueError:
            raise
        except Exception:
            record_history = None  # type: ignore
        nh, na = hash_password_plain(new_password)
        user.password_hash = nh
        user.password_algo = na
        self.update_user(user)
        try:
            if record_history:
                record_history(user_id, new_password)
        except Exception:
            pass
        return True

    def reset_password(self, user_id: str, new_password: str) -> bool:
        """管理员重置用户密码。成功返回 True。

        V14-E-1 闭环修复（2026-04-21）：原实现调 `_save_users()` 全量回写
        → 会把 in-memory 其他用户的漂差灌回 PG（editor 降级事故链）。
        改为 `update_user(user)` 精准单写。
        """
        user = self.users.get(user_id)
        if not user or getattr(user, "deleted_at", None):
            return False
        try:
            from auth.password_policy import validate_and_check, record_history
            ok, detail = validate_and_check(
                user_id=user_id,
                password=new_password,
                email=getattr(user, "email", None),
                username=getattr(user, "username", None),
            )
            if not ok:
                raise ValueError(detail)
        except ValueError:
            raise
        except Exception:
            record_history = None  # type: ignore
        nh, na = hash_password_plain(new_password)
        user.password_hash = nh
        user.password_algo = na
        self.update_user(user)
        try:
            if record_history:
                record_history(user_id, new_password)
        except Exception:
            pass
        return True

    def add_project_to_user(self, user_id: str, project_id: str):
        """
        Add a project to a user.
        
        Args:
            user_id: User ID
            project_id: Project ID
        """
        user = self.users.get(user_id)
        if user and project_id not in user.projects:
            user.projects.append(project_id)
            # V14-E-2 根治：单用户项目追加 · 走 update_user 精准写
            self.update_user(user)

    def claim_project_for_user(self, user_id: str, project_id: str) -> Dict[str, Any]:
        """
        Exclusively assign a project to one user.

        Args:
            user_id: Target owner user ID
            project_id: Project ID

        Returns:
            Summary dict with changed flag and previous owners
        """
        self.refresh_from_disk(users=True, sessions=False)

        user_key = str(user_id or "").strip()
        project_key = str(project_id or "").strip()
        if not user_key or not project_key:
            raise ValueError("user_id and project_id are required")

        target_user = self.users.get(user_key)
        if not target_user:
            raise ValueError("user not found")

        previous_owner_user_ids: List[str] = []
        changed_users: List["User"] = []  # V14-E-2：记录每个真实改动的 user · 精准单写
        for existing_user_id, existing_user in self.users.items():
            projects = list(getattr(existing_user, "projects", []) or [])
            if project_key not in projects:
                continue
            previous_owner_user_ids.append(existing_user_id)
            if existing_user_id != user_key:
                existing_user.projects = [pid for pid in projects if pid != project_key]
                changed_users.append(existing_user)

        if project_key not in getattr(target_user, "projects", []):
            target_user.projects.append(project_key)
            changed_users.append(target_user)

        # V14-E-2 根治：原 _save_users 会把全员（含未参与认领的用户）按 in-memory
        # 漂 role 灌回 PG · 第四个触发点 · 改为对每个真实改动的 user 精准 update
        for u in changed_users:
            self.update_user(u)
        changed = bool(changed_users)

        return {
            "project_id": project_key,
            "owner_user_id": user_key,
            "changed": changed,
            "previous_owner_user_ids": previous_owner_user_ids,
        }
    
    def get_user_projects(self, user_id: str) -> List[str]:
        """
        Get projects for a user.
        
        Args:
            user_id: User ID
            
        Returns:
            List of project IDs
        """
        user = self.users.get(user_id)
        return user.projects if user else []
    
    def set_user_role(self, user_id: str, role: str) -> bool:
        """
        Set user role.
        
        Args:
            user_id: User ID
            role: Role to set (must be UserRole.USER.value or UserRole.ADMIN.value)
            
        Returns:
            True if successful, False if user not found
        """
        user = self.users.get(user_id)
        if not user:
            return False

        # 波 C-3 · _set_role_internal 是白名单入口 · 不触发 DeprecationWarning
        # 因为 set_user_role 本身就是合法写面 · 最终通过 update_user → _persist_user_pg
        # → auth_bridge.upsert_membership 写到 SSOT。in-memory role 同步是副产物。
        user._set_role_internal(normalize_role(role, default=UserRole.USER.value))
        # V14-E-2 根治：set_user_role 改走 update_user · 禁 _save_users 反模式
        self.update_user(user)
        return True

    def set_role_on_tenant(
        self,
        user_id: str,
        tenant_id: str,
        role: str,
        *,
        sync_in_memory: bool = True,
        valid_until: Optional[str] = None,
        membership_status: Optional[str] = None,
    ) -> bool:
        """波 C-3 · role 写面 SSOT 单一入口（ADR-0013）。

        唯一真相源：auth_memberships 表（经 auth_bridge.upsert_membership）。
        in-memory User._role 仅作为展示镜像 · 同步刷新由 sync_in_memory 控制。

        Args:
            user_id: 目标 user。
            tenant_id: 必填 · role 永远绑 tenant · 不接受"全局改角色"。
            role: 目标 role（会 normalize）· 不允许空。
            sync_in_memory: 是否同步刷新 self.users[user_id]._role
                · 默认 True · 让 get_user / to_dict 立即看到新值。
            valid_until: 可选 · 有效期 YYYY-MM-DD 格式 · 用于设置 membership 过期时间

        Returns:
            True 成功 · False user 不存在 / tenant_id 无效 / DB 不可用。

        设计契约：
          · 业务代码（endpoints / services）**必须**走此方法改 role · 禁止 user.role = X
          · 下一波会升级 User.role setter 为 AttributeError · 本锹先软抑制
          · 调用者负责调用 revoke_sessions_for_user（若需立即踢出）· 本方法不管
        """
        if not user_id or not tenant_id or not role:
            return False
        user = self.users.get(user_id)
        if not user:
            # try refresh from PG
            try:
                self.refresh_from_disk(users=True, sessions=False)
                user = self.users.get(user_id)
            except Exception:
                user = None
        if not user:
            return False

        norm_role = normalize_role(role, default=UserRole.USER.value)
        try:
            from database.storage_bridge import storage

            # ADR-0033 · K2：底层仍允许 seed/migration 写入 · 但若已存在其他 owner 则打警告
            if storage.is_db and str(norm_role).lower() == UserRole.OWNER.value:
                try:
                    rows = storage.auth_domain.list_tenant_members_overview(tenant_id) or []
                    other_owners = [
                        str(r.get("user_id"))
                        for r in rows
                        if str(
                            normalize_role(
                                r.get("membership_role") or r.get("role") or "",
                                default=UserRole.USER.value,
                            )
                        ).lower()
                        == UserRole.OWNER.value
                        and str(r.get("user_id")) != str(user_id)
                    ]
                    if other_owners:
                        logging.getLogger(__name__).warning(
                            "set_role_on_tenant: tenant %s already has owner(s) %s; "
                            "also assigning owner to %s — prefer dedicated transfer flow (K7).",
                            tenant_id,
                            other_owners,
                            user_id,
                        )
                except Exception:
                    pass
            
            # 新增：构建 membership 数据，包含 valid_until 和 status
            membership_data = {
                "tenant_id": tenant_id,
                "user_id": user_id,
                "role": norm_role,
            }
            if valid_until is not None:
                membership_data["valid_until"] = valid_until
            if membership_status is not None:
                membership_data["status"] = membership_status
            
            if storage.is_db:
                storage.auth_domain.upsert_membership(membership_data)
            else:
                pass
        except Exception:
            return False

        if sync_in_memory:
            # 刷新 in-memory 镜像（若 admin 当前 tenant == tenant_id 则影响显示）
            user._set_role_internal(norm_role)
            # JSON 模式必须 _save_users 让 users.json 持久化
            try:
                from database.storage_bridge import storage as _s
                if not _s.is_db:
                    self._save_users()
            except Exception:
                pass

        return True
    
    def update_membership_valid_until(
        self,
        user_id: str,
        tenant_id: str,
        valid_until: str,
    ) -> bool:
        """更新指定租户下用户的有效期。
        
        Args:
            user_id: 用户ID
            tenant_id: 租户ID
            valid_until: 有效期 YYYY-MM-DD 格式
        
        Returns:
            True 成功 · False 失败
        """
        if not user_id or not tenant_id or not valid_until:
            return False
        
        try:
            from database.storage_bridge import storage
            
            if storage.is_db:
                # 数据库模式：直接更新 membership 表的 valid_until 字段
                storage.auth_domain.update_membership_valid_until(user_id, tenant_id, valid_until)
            else:
                # JSON 模式：需要在内存中查找并更新
                # 这里简化处理，实际应该遍历 memberships 数据结构
                pass
            return True
        except Exception:
            logging.getLogger(__name__).error(
                "update_membership_valid_until failed for user=%s tenant=%s",
                user_id, tenant_id, exc_info=True
            )
            return False
    
    def update_membership_status(
        self,
        user_id: str,
        tenant_id: str,
        status: str,
    ) -> bool:
        """更新指定租户下用户的 membership 状态（active/disabled）。"""
        if not user_id or not tenant_id or not status:
            return False
        try:
            from database.storage_bridge import storage
            if storage.is_db:
                storage.auth_domain.update_membership_status(user_id, tenant_id, status)
            return True
        except Exception:
            logging.getLogger(__name__).error(
                "update_membership_status failed for user=%s tenant=%s",
                user_id, tenant_id, exc_info=True
            )
            return False

    def get_user_by_username(self, username: str) -> Optional[User]:
        """
        Get user by username.
        
        Args:
            username: Username
            
        Returns:
            User or None if not found
        """
        for user in self.users.values():
            if user.username == username:
                return user
        return None
    
    def set_user_license_key(self, user_id: str, license_key: str) -> bool:
        """
        Set license key for a user.
        
        Args:
            user_id: User ID
            license_key: Plain text license key
            
        Returns:
            True if successful, False if user not found
        """
        from auth.license_manager import hash_license_key
        
        user = self.users.get(user_id)
        if not user:
            return False
        
        user.license_key_hash = hash_license_key(license_key)
        tid = getattr(user, "default_tenant_id", None)
        if tid and self._storage_pg():
            try:
                from database.storage_bridge import storage

                t = storage.auth_domain.get_tenant(tid)
                if t:
                    storage.auth_domain.upsert_tenant(
                        {
                            **t,
                            "license_key_hash": user.license_key_hash,
                        }
                    )
            except Exception:
                pass
        # V14-E-2 根治：许可密钥改走单写 · 禁 _save_users 反模式
        self.update_user(user)
        return True
    
    def verify_license_key(self, user_id: str, license_key: str) -> bool:
        """
        Verify license key for a user.
        
        Args:
            user_id: User ID
            license_key: Plain text license key
            
        Returns:
            True if match, False otherwise
        """
        from auth.license_manager import verify_license_key_hash

        self.refresh_from_disk(users=True, sessions=False)

        user = self.users.get(user_id)
        if not user:
            return False

        tid = getattr(user, "default_tenant_id", None)
        if tid and self._storage_pg() and get_auth_backend() in ("pg", "dual"):
            try:
                from database.storage_bridge import storage

                t = storage.auth_domain.get_tenant(tid)
                if t and t.get("license_key_hash"):
                    return verify_license_key_hash(license_key, t["license_key_hash"])
            except Exception:
                pass

        if not user.license_key_hash:
            return False

        return verify_license_key_hash(license_key, user.license_key_hash)
    
    def bind_hardware(self, user_id: str, license_key: str, hardware_fingerprint: str) -> bool:
        """
        Bind hardware to a user's license.
        
        Args:
            user_id: User ID
            license_key: Plain text license key (for verification)
            hardware_fingerprint: Hardware fingerprint
            
        Returns:
            True if successful, False otherwise
        """
        self.refresh_from_disk(users=True, sessions=False)

        user = self.users.get(user_id)
        if not user:
            return False
        
        # Verify license key first
        if not self.verify_license_key(user_id, license_key):
            return False
        
        # Bind hardware
        user.hardware_fingerprint = hardware_fingerprint
        user.license_bound_at = datetime.now().isoformat()
        user.license_status = "bound"
        # V14-E-2 根治（最高优先级修复点）：
        #   bind_hardware 每次首次登录都触发 · 原 _save_users 会把 in-memory 全员
        #   role（按 mids[0] 推的漂值）一次性灌回 PG · 把 admin 刚改的 role 洗回去。
        #   这是"编辑者权限覆盖其他用户"的复发主因（V14-E-1 明说未触碰的调用方之一）。
        self.update_user(user)
        return True
    
    def unbind_hardware(self, user_id: str) -> bool:
        """
        Unbind hardware from a user's license.
        
        Args:
            user_id: User ID
            
        Returns:
            True if successful, False if user not found
        """
        self.refresh_from_disk(users=True, sessions=False)

        user = self.users.get(user_id)
        if not user:
            return False
        
        user.hardware_fingerprint = None
        user.license_bound_at = None
        user.license_status = "unbound_pending"
        # V14-E-2 根治：解绑设备改走单写 · 禁 _save_users 反模式
        self.update_user(user)
        return True
    
    def verify_hardware_binding(self, user_id: str, hardware_fingerprint: str) -> bool:
        """
        Verify hardware fingerprint matches user's bound hardware.
        
        Args:
            user_id: User ID
            hardware_fingerprint: Hardware fingerprint to verify
            
        Returns:
            True if match, False otherwise
        """
        self.refresh_from_disk(users=True, sessions=False)

        user = self.users.get(user_id)
        if not user or not user.hardware_fingerprint:
            return False
        
        return user.hardware_fingerprint == hardware_fingerprint
    
    def generate_new_license_key(self, user_id: str) -> Optional[str]:
        """
        Generate a new license key for a user.
        
        Args:
            user_id: User ID
            
        Returns:
            New license key (plain text) or None if user not found
        """
        user = self.users.get(user_id)
        if not user:
            return None
        
        # Generate new key
        new_key = secrets.token_urlsafe(32)
        
        # Set the new key
        self.set_user_license_key(user_id, new_key)
        
        # Reset hardware binding
        user.hardware_fingerprint = None
        user.license_bound_at = None
        user.license_status = "unbound"
        # V14-E-2 根治：生成新许可密钥改走单写 · 禁 _save_users 反模式
        self.update_user(user)
        
        return new_key
    
    def get_user_license_key_hash(self, user_id: str) -> Optional[str]:
        """
        Get user's license key hash.
        
        Args:
            user_id: User ID
            
        Returns:
            License key hash or None
        """
        user = self.users.get(user_id)
        return user.license_key_hash if user else None
    
    def _load_users(self):
        """按 AUTH_BACKEND 从 JSON 与/或 PostgreSQL 加载用户。"""
        mode = get_auth_backend()
        if mode == "json":
            self._load_users_json()
            return
        if mode == "pg":
            if self._storage_pg():
                self._load_users_from_pg()
            else:
                self._load_users_json()
            return
        # dual
        self._load_users_json()
        if self._storage_pg():
            self._overlay_pg_users_dual()

    def _save_users(self, *, _dump_reason: Optional[str] = None):
        """保存用户：dual 写双份；pg 仅 PG；json 仅文件。

        ⚠️ 反模式警告（V14-E-1 · V14-E-2 2026-04-21）：
          此方法把 in-memory 全体 users 重新落盘。任何一个 user 的 in-memory role 字段
          若与 PG 真相不一致（mids[0] 推 role 的通病），都会被此调用灌回 PG。
          历史事故链：
            · V14-E-1 · update_user 路由 silent fallback → 多租户 editor 降级
            · V14-E-2 · bind_hardware / unbind_hardware / claim_project 等 9 处调用
              在"admin 改完 B.role 后任意用户登录"场景把 B.role 洗回 PG
          V14-E-2（2026-04-21）根治：9 处运行期调用已全部改走 `update_user(user)`。
          此方法仅保留给：启动加载后的 dump、审计/运维 scripts 批量 fix 场景。
          运行期代码**严禁调用** · 违者在 `test_no_save_users_in_request_paths` 测试红。
        """
        # V14-E-2 · runtime 留痕：任何调用都吼一声 · 便于事后追溯"谁还在用"
        try:
            import logging
            logging.getLogger(__name__).warning(
                "_save_users() invoked%s · runtime paths should use update_user(user) · "
                "see ADR-0010 / ADR-0011 (V14-E-1/E-2)",
                f" · reason={_dump_reason}" if _dump_reason else "",
            )
        except Exception:
            pass
        mode = get_auth_backend()
        if mode in ("dual", "pg") and self._storage_pg():
            for user in self.users.values():
                self._persist_user_pg(user)
        if mode in ("json", "dual"):
            data = {uid: user.to_dict() for uid, user in self.users.items()}
            _atomic_write_json(self.users_file, data)
            # 波 C-5 · 同步写 memberships.json（JSON 模式的 role SSOT · ADR-0013）
            try:
                self._save_memberships_json()
            except Exception:
                # 兜底：memberships.json 写失败不阻断 users.json 写入
                logging.getLogger(__name__).warning(
                    "memberships.json 写失败 · JSON 模式 role SSOT 暂退化到 users.json.role",
                    exc_info=True,
                )

    def update_user(self, user: "User", *, tenant_id: Optional[str] = None) -> None:
        """只持久化一个目标 user · 最小写面 · V14-E-1 新增 · V14-E-2 药 IV 扩多租户。

        Args:
            user: 目标 user。
            tenant_id: 可选 · admin 跨租户改 role 时带上 · 则 membership 只写这个
                tenant；不给则默认写 `user.default_tenant_id`（向后兼容）。

        用法（波 C-3 · ADR-0013 · SSOT 写面）：
          # 推荐：走 set_role_on_tenant 单一入口（直接调 upsert_membership）
          user_manager.set_role_on_tenant(user_id, tenant_id, new_role)
          # 兼容路径（兼顾历史）：
          #   user._set_role_internal(new_role)  # 白名单内部入口 · 不触发 warning
          #   user_manager.update_user(user, tenant_id=current_tenant_id)

        和 `_save_users()` 的区别：
          · _save_users：遍历 self.users.values() 全量落盘（写面 = N 用户 × M 租户）
          · update_user：只操作目标 user（写面 = 1 用户 × 1 tenant 的 1 条 row）

        事故链：
          V14-E-1（2026-04-21）· 根因见 docs/adr/ADR-0010。
          V14-E-2 药 IV（2026-04-21）· `default_tenant_id`≈personal，admin 改全局
            role 实际写到 personal · 表现为"改了没生效"。加 tenant_id 形参根治。
        """
        mode = get_auth_backend()
        if mode in ("dual", "pg") and self._storage_pg():
            self._persist_user_pg(user, tenant_id=tenant_id)
        self.users[user.user_id] = user
        if mode in ("json", "dual"):
            if self.users_file.exists():
                try:
                    data = json.loads(self.users_file.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        data = {}
                except Exception:
                    data = {}
            else:
                data = {}
            data[user.user_id] = user.to_dict()
            _atomic_write_json(self.users_file, data)

    def _parse_expires(self, raw: Any) -> datetime:
        if isinstance(raw, datetime):
            return raw
        s = str(raw or "").strip()
        if not s:
            return datetime.now()
        if s.endswith("Z"):
            s = s.replace("Z", "+00:00")
        return datetime.fromisoformat(s)

    def _load_sessions(self):
        """加载会话。"""
        mode = get_auth_backend()
        self.sessions = {}
        if mode in ("pg", "dual") and self._storage_pg():
            self._hydrate_sessions_from_pg()
        if mode in ("json", "dual") and self.sessions_file.exists():
            self._merge_sessions_from_json()

    def _hydrate_sessions_from_pg(self) -> None:
        from database.storage_bridge import storage

        if not storage.is_db:
            return
        rows = storage.auth_domain.list_all_sessions()
        for r in rows:
            try:
                if r.get("revoked_at"):
                    continue
                sid = r["session_id"]
                exp = self._parse_expires(r.get("expires_at"))
                cr = r.get("issued_at")
                self.sessions[sid] = Session(
                    session_id=sid,
                    user_id=r["user_id"],
                    expires_at=exp,
                    created_at=self._parse_expires(cr) if cr else None,
                    created_ip=r.get("ip"),
                    user_agent=r.get("user_agent"),
                    auth_source=r.get("auth_source"),
                    active_tenant_id=r.get("active_tenant_id"),
                )
            except Exception:
                continue

    def _merge_sessions_from_json(self) -> None:
        if not self.sessions_file.exists():
            return
        with open(self.sessions_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        for sid, sdata in data.items():
            if sid in self.sessions:
                continue
            try:
                self.sessions[sid] = Session(
                    session_id=sid,
                    user_id=sdata["user_id"],
                    expires_at=self._parse_expires(sdata["expires_at"]),
                    created_at=(
                        datetime.fromisoformat(sdata["created_at"])
                        if sdata.get("created_at")
                        else None
                    ),
                    created_ip=sdata.get("created_ip"),
                    user_agent=sdata.get("user_agent"),
                    auth_source=sdata.get("auth_source"),
                    active_tenant_id=sdata.get("active_tenant_id"),
                )
            except Exception:
                continue

    def _save_sessions(self):
        mode = get_auth_backend()
        if mode in ("json", "dual"):
            data = {sid: session.to_dict() for sid, session in self.sessions.items()}
            _atomic_write_json(self.sessions_file, data)
        if mode in ("pg", "dual") and self._storage_pg():
            self._persist_all_sessions_pg()
        try:
            self.invalidate_disk_refresh_debounce()
        except Exception:
            pass

    def _persist_all_sessions_pg(self) -> None:
        from database.storage_bridge import storage

        if not storage.is_db:
            return
        ad = storage.auth_domain
        for sid, session in self.sessions.items():
            ad.upsert_session(
                {
                    "session_id": sid,
                    "user_id": session.user_id,
                    "active_tenant_id": getattr(session, "active_tenant_id", None),
                    "issued_at": session.created_at.isoformat() if session.created_at else None,
                    "expires_at": session.expires_at.isoformat(),
                    "ip": session.created_ip,
                    "user_agent": session.user_agent,
                    "device_id": None,
                    "auth_source": session.auth_source,
                    "revoked_at": None,
                }
            )
    
    def _clean_expired_sessions(self):
        """Remove expired sessions."""
        expired = [
            sid for sid, session in self.sessions.items()
            if session.is_expired()
        ]
        for sid in expired:
            if self._storage_pg() and get_auth_backend() in ("pg", "dual"):
                try:
                    from database.storage_bridge import storage

                    storage.auth_domain.delete_session(sid)
                except Exception:
                    pass
            del self.sessions[sid]
        if expired:
            self._save_sessions()


# Global instance
_user_manager_instance = None


def get_user_manager() -> UserManager:
    """
    Get global user manager instance.
    
    从统一存储根解析 AUTH_DATA_PATH，保证 NAS/外挂目录下路径稳定。
    """
    import os
    global _user_manager_instance
    if _user_manager_instance is None:
        _user_manager_instance = UserManager(storage_path=str(get_auth_data_root()))
    return _user_manager_instance


def register_user(
    username: str,
    email: str,
    password: str,
    role: Optional[UserRole] = None,
    *,
    tenant_id: Optional[str] = None,
) -> str:
    """模块级注册入口，供邀请等模块 `from auth.user_manager import register_user` 使用。"""
    return get_user_manager().register_user(
        username, email, password, role, tenant_id=tenant_id
    )
