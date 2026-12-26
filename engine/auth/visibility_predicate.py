"""视频中心可见性谓词（SSOT）

产品决策：
    Q1 · 未登录不算用户（系统内最低级为 viewer；guest ≈ 匿名态）
    Q2 · "管理员"指 tenant_role=admin，**不跨租户**（2026-04-22 大王拍板）
    Q3 · 历史数据迁移：先回填 owner_tenant_id（从 input_data._source.tid 等），
         回填不出才打保留 tid '_legacy_shared_'（2026-04-22 大王拍板）
    Q4 · platform_role=super_admin 全局豁免，跨租户可见+可管理（2026-06-18 大王拍板）

产品枚举（MVP 先落三档，shared 与 private_user 并存）：
    public            — 所有登录用户可见
    private_tenant    — 仅 owner_tenant 租户内可见（默认）
    shared            — owner + shared_with 列表内用户 + 本租户 admin 可见
    private_user      — 仅 owner 本人 + 本租户 admin 可见

访问谓词（SSOT ·  本文件 can_see_video）：
    viewer 未登录                        → 不可见
    record.visibility == 'public'        → 可见
    record.visibility == 'private_tenant' → viewer.tid == record.tenant_id
    record.visibility == 'private_user'  → viewer.uid == record.owner_user_id
                                          OR (同租 AND viewer.tenant_role == 'admin')
    其他值                               → 默认拒（按 private_tenant 兜底）

SQL 下推形态见 `build_visibility_sql_where`，供 storage.list_executions 复用，
保证 Python 层与 SQL 层谓词严格同构。

配套 SOP：docs/sop/VIDEO_VISIBILITY_SOP.md
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

# 保留可见性枚举 · 本文件之外禁止拼写
VISIBILITY_PUBLIC = "public"
VISIBILITY_PRIVATE_TENANT = "private_tenant"
VISIBILITY_SHARED = "shared"
VISIBILITY_PRIVATE_USER = "private_user"
# Phase 3 · 软删除归档级别（计算字段，非用户可选）
VISIBILITY_ARCHIVED_PRIVATE = "archived_private"

# 历史测试数据迁移保留 tid（migrate_set_default_video_visibility.py 使用）
LEGACY_SHARED_TENANT_ID = "_legacy_shared_"

_VALID_VISIBILITIES = frozenset(
    {
        VISIBILITY_PUBLIC,
        VISIBILITY_PRIVATE_TENANT,
        VISIBILITY_SHARED,
        VISIBILITY_PRIVATE_USER,
        VISIBILITY_ARCHIVED_PRIVATE,
    }
)

# sentinel for "字段未出现在 record 里"（区别于 visibility=None / 空串）
_MISSING = object()


@dataclass(frozen=True)
class VideoViewer:
    """视频中心观察者三元组 + platform_role 留扩展。

    调用方应当通过 `viewer_from_auth_context` 从 AuthContext 派生，不要手搓。
    """

    is_authenticated: bool
    tid: Optional[str]
    uid: Optional[str]
    tenant_role: Optional[str]  # canonical: 'admin' | 'editor' | 'viewer' | 'guest'
    # Q4 落地：platform_role=super_admin 获得全局跨租户豁免（2026-06-18）
    platform_role: Optional[str] = None


def normalize_visibility(value: Any) -> str:
    """规范化视频可见性：未知值兜底为 private_tenant（最小暴露原则）。"""
    s = str(value or "").strip().lower()
    if s in _VALID_VISIBILITIES:
        return s
    return VISIBILITY_PRIVATE_TENANT


def viewer_from_auth_context(ctx: Any) -> VideoViewer:
    """从 AuthContext 派生 VideoViewer · 处理未登录 / 各字段缺失。"""
    user = getattr(ctx, "user", None) if ctx is not None else None
    is_auth = bool(user)
    if not is_auth:
        return VideoViewer(
            is_authenticated=False,
            tid=None,
            uid=None,
            tenant_role=None,
            platform_role=None,
        )
    tid = getattr(ctx, "tenant_id", None)
    uid = getattr(user, "user_id", None)
    tenant_role = getattr(ctx, "tenant_role", None)
    platform_role = getattr(user, "platform_role", None) or getattr(user, "role", None)
    # 防御：enum 值
    try:
        tenant_role = str(getattr(tenant_role, "value", tenant_role) or "").strip().lower() or None
    except Exception:
        tenant_role = None
    try:
        platform_role = (
            str(getattr(platform_role, "value", platform_role) or "").strip().lower() or None
        )
    except Exception:
        platform_role = None
    return VideoViewer(
        is_authenticated=True,
        tid=str(tid).strip() if tid else None,
        uid=str(uid).strip() if uid else None,
        tenant_role=tenant_role,
        platform_role=platform_role,
    )


def can_see_video(viewer: VideoViewer, record: Mapping[str, Any]) -> bool:
    """SSOT 访问谓词 · 返回 viewer 能否看到 record。

    Q4 · platform_role=super_admin → 全局豁免（直接返回 True）。

    record 至少提供：visibility / tenant_id / owner_user_id（缺失按保守默认）。

    迁移兼容（SOP VIDEO_VISIBILITY_SOP.md §六）：
      若 record **完全不含** visibility 字段（key 不存在），视为尚未经过
      `scripts/database/migrate_set_default_video_visibility.py` 迁移的 legacy
      数据，按 public 兼容处理——只要 viewer 已登录即可看。迁移脚本跑过后，
      所有行的 visibility 列都被落盘（至少为 'private_tenant'），本兜底自然失效。
      注意：`visibility=None` / 空串 / 非法值**不**走兜底，仍由 normalize_visibility
      规约到 private_tenant（防止手动写空值制造泄漏）。
    """
    if viewer is None or not viewer.is_authenticated:
        return False
    # Q4 · platform_role=super_admin 全局跨租户豁免（2026-06-18 大王拍板）
    if (viewer.platform_role or "") == "super_admin":
        return True
    # Phase 3 · 软删除检查：如果当前用户在 removed_for 列表中，视为不可见
    # （super_admin 已在上方返回，不受此限制）
    if is_removed_for(viewer, record):
        return False
    vis_raw = record.get("visibility", _MISSING) if hasattr(record, "get") else _MISSING
    if vis_raw is _MISSING:
        # legacy record（字段从未写入）· 只要登录即可看
        return True
    vis = normalize_visibility(vis_raw)
    owner_tid = record.get("tenant_id")
    owner_uid = record.get("owner_user_id")

    if vis == VISIBILITY_PUBLIC:
        return True
    if vis == VISIBILITY_PRIVATE_TENANT:
        # owner_tid 为空意味着孤儿数据，只有 platform 后门能看（MVP 不开后门 → False）
        if not owner_tid:
            return False
        return str(owner_tid) == str(viewer.tid or "")
    if vis == VISIBILITY_SHARED:
        # owner 本人
        if owner_uid and str(owner_uid) == str(viewer.uid or ""):
            return True
        # shared_with 列表中的用户（跨租户分享）
        shared_with = record.get("shared_with") or []
        if isinstance(shared_with, list) and viewer.uid:
            if str(viewer.uid) in [str(u) for u in shared_with]:
                return True
        # 本租户 admin
        if (
            owner_tid
            and viewer.tid
            and str(owner_tid) == str(viewer.tid)
            and (viewer.tenant_role or "") == "admin"
        ):
            return True
        return False
    if vis == VISIBILITY_PRIVATE_USER:
        # owner 本人
        if owner_uid and str(owner_uid) == str(viewer.uid or ""):
            return True
        # 本租户 admin
        if (
            owner_tid
            and viewer.tid
            and str(owner_tid) == str(viewer.tid)
            and (viewer.tenant_role or "") == "admin"
        ):
            return True
        return False
    # 未知 visibility → 默认拒（normalize_visibility 已兜底到 private_tenant，此处理论不可达）
    return False


def is_removed_for(viewer: Optional[VideoViewer], record: Mapping[str, Any]) -> bool:
    """当前 viewer 是否已在 own 视角中删除了此视频。

    Phase 3 · 软删除模型：removed_for = {uid: iso_timestamp}。
    返回 True 表示此视频对 viewer 是"已删除"状态，can_see_video 会据此返回 False。
    super_admin 不受此检查限制（在 can_see_video 中先于本函数拦截）。
    """
    if viewer is None or not viewer.uid:
        return False
    removed_map = record.get("removed_for") or {}
    if not isinstance(removed_map, dict):
        return False
    return str(viewer.uid) in removed_map


def can_change_visibility(viewer: VideoViewer, record: Mapping[str, Any]) -> bool:
    """能否改某条视频的可见性。

    规则（与 SOP §四 对齐）：
        - 未登录：否
        - platform_role=super_admin：全局豁免
        - owner 本人（uid 匹配）：是
        - 本租户 admin（tenant_role == 'admin' 且同 tid）：是
        - 其他：否
    """
    if viewer is None or not viewer.is_authenticated:
        return False
    # Q4 · platform_role=super_admin 全局跨租户豁免
    if (viewer.platform_role or "") == "super_admin":
        return True
    owner_tid = record.get("tenant_id")
    owner_uid = record.get("owner_user_id")
    if owner_uid and viewer.uid and str(owner_uid) == str(viewer.uid):
        return True
    if (
        owner_tid
        and viewer.tid
        and str(owner_tid) == str(viewer.tid)
        and (viewer.tenant_role or "") == "admin"
    ):
        return True
    return False


def build_visibility_sql_where(
    viewer: VideoViewer,
    table_alias: str = "wf",
) -> Tuple[str, List[Any]]:
    """为 SQL 查询生成可见性 WHERE 片段 · 与 can_see_video 严格同构。

    返回 (clause, params)，其中 clause 使用 `?` 占位符（与本仓库 storage 层一致），
    调用方 append 到 conds 即可。

    Q4 · platform_role=super_admin → 返回 "1=1" 全局无过滤。

    shared 级别：SQL 层仅做同租户过滤（tenant_id = ?），精确 shared_with
    校验由 Python 层 can_see_video 完成。此分层设计避免跨数据库 JSON 数组
    语法差异（PG jsonb vs SQLite json_each），同时保证 list 至少能展示同租户
    shared 视频。

    注意：
      * 未登录 → "1=0" 让 SQL 返回空集（对等于 can_see_video=False）
      * table_alias 必须是调用方已校验的列别名（默认 `wf`），此函数不做字符串转义
      * params 顺序与 clause 中 `?` 出现顺序严格对齐
    """
    if viewer is None or not viewer.is_authenticated:
        return "1=0", []
    # Q4 · platform_role=super_admin 全局跨租户豁免
    if (viewer.platform_role or "") == "super_admin":
        return "1=1", []
    a = table_alias
    clause = (
        "("
        f"{a}.visibility = 'public'"
        f" OR ({a}.visibility = 'private_tenant' AND {a}.tenant_id = ?)"
        f" OR ({a}.visibility = 'shared' AND {a}.tenant_id = ?)"
        f" OR ({a}.visibility = 'private_user' AND {a}.owner_user_id = ?)"
        f" OR ({a}.visibility = 'private_user' AND {a}.tenant_id = ? AND ? = 'admin')"
        ")"
    )
    params: List[Any] = [
        viewer.tid or "",
        viewer.tid or "",
        viewer.uid or "",
        viewer.tid or "",
        viewer.tenant_role or "",
    ]
    return clause, params


def can_share_video(viewer: VideoViewer, record: Mapping[str, Any]) -> bool:
    """是否可以管理某条视频的分享列表（添加/移除 shared_with 用户）。

    规则（与 SOP §九 对齐）：
        - 未登录：否
        - platform_role=super_admin：全局豁免
        - owner 本人（uid 匹配）：是
        - 本租户 admin（tenant_role == 'admin' 且同 tid）：是
        - 被分享者：否（单向消费，不可管理分享列表）
        - 其他：否
    """
    if viewer is None or not viewer.is_authenticated:
        return False
    if (viewer.platform_role or "") == "super_admin":
        return True
    owner_tid = record.get("tenant_id")
    owner_uid = record.get("owner_user_id")
    if owner_uid and viewer.uid and str(owner_uid) == str(viewer.uid):
        return True
    if (
        owner_tid
        and viewer.tid
        and str(owner_tid) == str(viewer.tid)
        and (viewer.tenant_role or "") == "admin"
    ):
        return True
    return False


def can_remove_video(viewer: VideoViewer, record: Mapping[str, Any]) -> bool:
    """是否可以从自己的视角中删除此视频（软删除，写入 removed_for）。

    Phase 3 · 多所有者软删除模型（SOP §十）：
        - 未登录：否
        - platform_role=super_admin：全局豁免（可替任何人删除/恢复）
        - owner 本人：是
        - shared_with 列表里的用户：是
        - 其他：否
    """
    if viewer is None or not viewer.is_authenticated:
        return False
    if (viewer.platform_role or "") == "super_admin":
        return True
    owner_uid = record.get("owner_user_id")
    # owner 本人
    if owner_uid and viewer.uid and str(owner_uid) == str(viewer.uid):
        return True
    # shared_with 列表中的用户
    shared_with = record.get("shared_with") or []
    if isinstance(shared_with, list) and viewer.uid:
        if str(viewer.uid) in [str(u) for u in shared_with]:
            return True
    return False


__all__ = [
    "VISIBILITY_PUBLIC",
    "VISIBILITY_PRIVATE_TENANT",
    "VISIBILITY_SHARED",
    "VISIBILITY_PRIVATE_USER",
    "VISIBILITY_ARCHIVED_PRIVATE",
    "LEGACY_SHARED_TENANT_ID",
    "VideoViewer",
    "normalize_visibility",
    "viewer_from_auth_context",
    "can_see_video",
    "is_removed_for",
    "can_change_visibility",
    "can_share_video",
    "can_remove_video",
    "build_visibility_sql_where",
]
