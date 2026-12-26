"""
功能级角色矩阵（与 config/access_control.json 的 role_permissions 同构）。

修改前置条件: 改矩阵默认值或合并规则时须同步 config/access_control.json。
  （2026-04-21 Phase 2b-β：原 settings_security.html 内 defaultPermissions 僵尸字典已丢弃，
    UI 层权限矩阵改由 V12-B 数据驱动渲染器从 /api/admin/permission-matrix 消费 SSOT。）
修改约束: 单一事实源为 merge 后的矩阵；admin 列对每个功能恒为 True；禁止与 DEFAULT_PERMISSIONS(view_*) 混用。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from auth.authorization import normalize_role

logger = logging.getLogger(__name__)

CONFIG_PATH = Path("config/access_control.json")

# （2026-04-21 Phase 2b-β：原 settings_security.html defaultPermissions 僵尸字典已删除；
#   UI 层权限矩阵改由 /api/admin/permission-matrix 数据驱动，本字典仅为后端角色矩阵默认值）


def _m(
    guest: bool,
    viewer: bool,
    editor: bool,
    pipeline_admin: bool,
    admin: bool,
    owner: bool,
) -> Dict[str, bool]:
    """显式六角色行（ADR-0031 / 0032）。"""
    return {
        "guest": guest,
        "viewer": viewer,
        "editor": editor,
        "pipeline_admin": pipeline_admin,
        "admin": admin,
        "owner": owner,
    }


def _m_content(g: bool, v: bool, e: bool, a: bool) -> Dict[str, bool]:
    """业务内容域：pipeline_admin 与 editor 同宽，owner 与 admin 同宽（默认）。"""
    return _m(g, v, e, e, a, a)


DEFAULT_FEATURE_MATRIX: Dict[str, Dict[str, bool]] = {
    # 全局 partial 能力（ADR-0124 · capability 驱动代替 disable_* 补丁）
    # admin/owner/editor/pipeline_admin=True, viewer/guest=False
    "king_outbox": _m(False, False, True, True, True, True),
    "dazhi_float": _m(False, False, True, True, True, True),
    "dashboard": _m_content(True, True, True, True),
    "studio": _m_content(True, True, True, True),
    "review": _m_content(True, True, True, True),
    "scheduler": _m_content(True, True, True, True),
    "lab": _m_content(True, True, True, True),
    "settings-siqqis": _m_content(True, True, True, True),
    "settings-security": _m(False, False, False, False, True, True),
    "videos": _m_content(True, True, True, True),
    "meiyu": _m_content(True, True, True, True),
    "meiyu.f_stage.create": _m(False, True, True, True, True, True),
    "meiyu.f_stage.video": _m(False, True, True, True, True, True),
    "meiyu.f_stage.sketch": _m(False, True, True, True, True, True),
    "meiyu.teacher.customize": _m(False, False, True, True, True, True),
    # 史料工坊（Sprint-A · ADR-0041 v0.2）：三角色同构可见；confidential 批次与外部 LLM
    # 调用由 services.archive_workflow.external_llm_gate 二次把关。
    "archive": _m_content(False, True, True, True),
    "archive.batch.create": _m(False, False, True, True, True, True),
    "archive.review.decide": _m(False, False, True, True, True, True),
    "archive.external_llm.opt_in": _m(False, False, False, False, True, True),
    # 史料工坊 v0.3+：项目/Jobs/文档树读访问；引擎起停 = pipeline 运维面
    "archive.projects": _m(False, True, True, True, True, True),
    "archive.jobs.console": _m(False, True, True, True, True, True),
    "archive.hierarchy": _m(False, True, True, True, True, True),
    "archive.engine.control": _m(False, False, False, True, True, True),
    "pipeline.canvas.edit": _m(False, False, False, True, True, True),
    "pipeline.template.publish": _m(False, False, False, True, True, True),
    "tenant.billing": _m(False, False, True, True, True, True),
    "tenant.transfer_ownership": _m(False, False, False, False, True, True),
}

ROLE_ORDER = ("guest", "viewer", "editor", "pipeline_admin", "admin", "owner")


def normalize_ui_role(role: Optional[Any]) -> str:
    return normalize_role(role, default="guest")


def _default_row() -> Dict[str, bool]:
    return {k: False for k in ROLE_ORDER}


def _load_raw_role_permissions_from_disk() -> Dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        rp = data.get("role_permissions")
        return rp if isinstance(rp, dict) else {}
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("role_feature_matrix: failed to read %s: %s", CONFIG_PATH, e)
        return {}


def merge_feature_matrix(loaded: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, bool]]:
    """
    合并磁盘配置与代码默认：缺省功能键补全；每行缺省角色补 False；admin/owner 列在合并后强制 True（与管理端习惯一致，ADR-0031）。
    """
    raw = loaded if loaded is not None else _load_raw_role_permissions_from_disk()
    out: Dict[str, Dict[str, bool]] = {}
    feature_names: list[str] = []
    seen: set[str] = set()
    for name in list(DEFAULT_FEATURE_MATRIX.keys()) + [k for k in raw.keys() if k not in DEFAULT_FEATURE_MATRIX]:
        if name in seen:
            continue
        seen.add(name)
        feature_names.append(str(name))

    for feat in feature_names:
        base = dict(DEFAULT_FEATURE_MATRIX.get(feat, _default_row()))
        incoming = raw.get(feat)
        if isinstance(incoming, dict):
            for role in ROLE_ORDER:
                if role in incoming:
                    base[role] = bool(incoming[role])
        base["admin"] = True
        if "owner" in ROLE_ORDER:
            base["owner"] = bool(base.get("owner", True))
        out[feat] = base
    return out


def get_merged_feature_matrix() -> Dict[str, Dict[str, bool]]:
    """供 API / 鉴权读取的合并后矩阵（内存不缓存文件句柄，每次调用重读磁盘）。"""
    return merge_feature_matrix()


def role_has_feature(role: Optional[Any], feature: str) -> bool:
    r = normalize_ui_role(role)
    matrix = get_merged_feature_matrix()
    row = matrix.get(feature)
    if not row:
        return False
    return bool(row.get(r, False))


def roles_have_feature_union(
    roles: Optional[Iterable[Any]],
    feature: str,
) -> bool:
    """并集 OR 语义：只要用户任一 canonical 角色对 feature 开放即放行。

    2026-04-22 二轮硬化（VIDEO_CENTER_PLAYBACK_TICKET_SOP §B.2.1）·
    `_assert_video_center_api` 改用此函数：AuthContext.tenant_roles 非空时用
    此函数以 OR 语义投票；空则回落到单 role 判定。避免 strongest_role 投影
    时把 tenant_roles=['editor'] 误降级成 'guest' 的盲区。

    维护约束：feature 不存在于矩阵 → 全部返回 False；为空 iterable → False。
    """
    if roles is None:
        return False
    matrix = get_merged_feature_matrix()
    row = matrix.get(feature)
    if not row:
        return False
    for r in roles:
        canonical = normalize_ui_role(r)
        if row.get(canonical, False):
            return True
    return False


def features_dict_for_role(role: Optional[Any]) -> Dict[str, bool]:
    """扁平功能开关，供 /api/auth/me 的 features 字段使用。"""
    r = normalize_ui_role(role)
    matrix = get_merged_feature_matrix()
    return {feat: bool(per.get(r, False)) for feat, per in matrix.items()}


def enforce_admin_column(matrix: Dict[str, Any]) -> Dict[str, Dict[str, bool]]:
    """
    管理端保存矩阵时：保证每行 admin=True/owner=True，并只保留已知角色键。
    """
    out: Dict[str, Dict[str, bool]] = {}
    merged = merge_feature_matrix(matrix if isinstance(matrix, dict) else {})
    for feat, row in merged.items():
        if not isinstance(row, dict):
            continue
        clean = {role: bool(row.get(role, False)) for role in ROLE_ORDER}
        clean["admin"] = True
        if "owner" in clean:
            clean["owner"] = True
        out[feat] = clean
    return out
