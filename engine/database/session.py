# D-FORMAT:v1
"""
数据库会话与租户上下文

- 通过 `contextvars.ContextVar` 在一次 HTTP / 任务调用内传递 `tenant_id`
- `set_tenant_context()`：FastAPI 中间件/任务入口处调用
- `clear_tenant_context()`：退出时调用
- 被 `database/bridges/common.py::_get_conn()` 读取，连接取出后立刻
  `SET LOCAL app.current_tenant = '<tid>'` 与 `SET LOCAL app.rls_mode = ...`

设计约束：
- ContextVar 在异步任务内自动继承，跨线程不共享 —— 搭配 StorageBridge 的
  每调用获取一次连接的模式天然安全。
- 未设置 tenant 时默认写入 `app.current_tenant = ''`（RLS 策略会拒绝所有
  `tenant_id` 比对行，除非处于 shadow 模式或带 `*` 通配）。
- 运维脚本（迁移、回填、排障）可通过 `use_bypass()` 上下文管理器切到 `*`。
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

# ────── ContextVars ──────
_current_tenant: ContextVar[Optional[str]] = ContextVar(
    "onetake_current_tenant", default=None
)
_rls_mode: ContextVar[Optional[str]] = ContextVar(
    "onetake_rls_mode", default=None
)


def _env_rls_mode_default() -> str:
    """读取 RLS 模式；合法取值：disabled | shadow | enforce。"""
    raw = (os.getenv("SIQQIS_RLS_MODE") or "").strip().lower()
    if raw in ("disabled", "shadow", "enforce"):
        return raw
    # 默认 shadow —— 上线前 7 天观察期；生产稳定后切 enforce
    return "shadow"


def set_tenant_context(tenant_id: Optional[str], *, rls_mode: Optional[str] = None) -> None:
    """在当前 context 中设置租户 id + RLS 模式。"""
    _current_tenant.set(tenant_id or "")
    _rls_mode.set((rls_mode or _env_rls_mode_default()).lower())


def clear_tenant_context() -> None:
    _current_tenant.set(None)
    _rls_mode.set(None)


def get_tenant_context() -> str:
    """返回当前租户 id；未设置返回空串（RLS 会拒绝所有数据）。"""
    return _current_tenant.get() or ""


def get_rls_mode() -> str:
    mode = _rls_mode.get()
    if not mode:
        mode = _env_rls_mode_default()
    return mode


@contextmanager
def use_bypass(*, mode: str = "enforce"):
    """
    运维脚本 / 迁移 / 回填使用：临时以通配租户 '*' 执行，绕过 tenant_id 过滤。

    Example::

        from database.session import use_bypass
        with use_bypass():
            ... cross-tenant queries ...
    """
    prev_tid = _current_tenant.get()
    prev_mode = _rls_mode.get()
    try:
        _current_tenant.set("*")
        _rls_mode.set(mode)
        yield
    finally:
        _current_tenant.set(prev_tid)
        _rls_mode.set(prev_mode)


@contextmanager
def use_tenant(tenant_id: str, *, mode: Optional[str] = None):
    """临时切换到指定租户，退出后自动恢复。"""
    prev_tid = _current_tenant.get()
    prev_mode = _rls_mode.get()
    try:
        _current_tenant.set(tenant_id or "")
        _rls_mode.set((mode or _env_rls_mode_default()).lower())
        yield
    finally:
        _current_tenant.set(prev_tid)
        _rls_mode.set(prev_mode)


def apply_tenant_guc(conn) -> None:
    """
    在 psycopg2 连接上执行 SET LOCAL（必须在 transaction 内）。
    由 database/bridges/common.py._get_conn() 在每次取连接时调用。
    """
    tid = get_tenant_context()
    mode = get_rls_mode()
    try:
        cur = conn.cursor()
        # 用双写规避：优先 SET LOCAL（事务内）；无事务则退化 SET（会话级）
        try:
            cur.execute("SET LOCAL app.current_tenant = %s", (tid,))
            cur.execute("SET LOCAL app.rls_mode = %s", (mode,))
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            cur = conn.cursor()
            cur.execute("SET app.current_tenant = %s", (tid,))
            cur.execute("SET app.rls_mode = %s", (mode,))
        cur.close()
    except Exception:
        # 任何失败都不阻断业务连接（shadow 模式下 RLS 不会拦截）
        pass
