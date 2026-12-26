"""
统一存储路径

所有存储路径由此模块提供，基于统一存储根解析，避免硬编码与相对路径。

工作流执行落盘根目录默认 ``data/workflows/executions``，可由环境变量
``WORKFLOW_EXECUTIONS_DIR`` 覆盖（见 ``get_workflow_executions_root``）。

.. warning::

   ``DATA_ROOT`` (L39) 是模块级常量，在 import 时求值后永久冻结。
   NAS 状态变化（可达→不可达→恢复）不会触发重新求值，导致读写路径分裂。

   **代码中需要动态数据根路径时，必须调用 ``get_data_root()`` 函数，
   禁止使用模块常量 ``DATA_ROOT``。** 参见 ``get_workflow_executions_root()`` L50。

   PITFALL-20260625: 服务启动时 NAS 瞬断 → ``_NAS_DEGRADED_MODE=True`` →
   ``DATA_ROOT`` 冻结为本地路径 → NAS 恢复后写入走 NAS / 读取走本地 →
   资产"丢失" (404)。
"""
import os
from pathlib import Path
from typing import Optional

from utils.storage_roots import (
    get_agent_inbox_root,
    get_agent_routing_root,
    get_artifacts_root,
    get_cluster_presets_root,
    PROJECT_ROOT,
    get_creative_data_root,
    get_creative_storage_root,
    get_data_root,
    get_dispatch_config_root,
    get_dispatch_root,
    get_governance_data_root,
    get_king_evolution_root,
    get_log_root,
    get_review_editing_assets_root,
    get_review_events_root,
    get_review_runtime_root,
    get_service_events_root,
    get_session_context_root,
    get_session_runtime_root,
    get_tasks_data_root,
    get_video_tasks_root,
    resolve_storage_path,
)

_root = PROJECT_ROOT
# ⚠️ PITFALL-20260625: 模块常量，import时冻结。NAS状态变化后不更新。需动态路径用 get_data_root()
DATA_ROOT = get_data_root()


def get_workflow_executions_root() -> Path:
    """工作流执行根目录（其下为各 execution_id 子目录）。

    环境变量 ``WORKFLOW_EXECUTIONS_DIR`` 可覆盖默认 ``data/workflows/executions``：
    绝对路径直接使用；相对路径通过统一存储根解析。

    **为何用 ``get_data_root()`` 而非模块常量 ``DATA_ROOT``**：
    模块常量在 import 时冻结，NAS 状态变化后不再更新。
    函数调用每次动态求值，NAS 恢复后自动切回 NAS 路径。
    """
    raw = (os.environ.get("WORKFLOW_EXECUTIONS_DIR") or "").strip()
    if not raw:
        return get_data_root() / "workflows" / "executions"
    return resolve_storage_path(raw, default_relative="data/workflows/executions")


def get_review_static_root() -> Path:
    """返回审校静态资源根目录（SSOT）。

    ADR-0218: 从 ``human_review/web_ui/static`` 迁移到 ``editing_center/static``，
    以符合 FRONTEND_SOURCE_MIGRATION_PLAN §5.8 源码主权约定。
    """
    return Path(__file__).resolve().parent.parent / "editing_center" / "static"


# -----------------------------------------------------------------------------
# 工作流
# -----------------------------------------------------------------------------
WORKFLOWS_DIR = _root / "lab" / "workflows"
VERSIONS_DIR = _root / "lab" / "workflow_versions"
EXECUTIONS_DIR = _root / "lab" / "workflow_executions"
PUBLISHED_DIR = _root / "lab" / "published_clusters"

PIPELINES_DIR = DATA_ROOT / "workflows" / "pipelines"
VERSIONS_DIR_NEW = DATA_ROOT / "workflows" / "versions"
PUBLISHED_DIR_NEW = DATA_ROOT / "workflows" / "published"

# 模板存储（只读模板库）：智能体/集群模板
TEMPLATES_BASE = DATA_ROOT / "workflows" / "templates"
TEMPLATES_AGENTS_DIR = TEMPLATES_BASE / "agents"
TEMPLATES_CLUSTERS_DIR = TEMPLATES_BASE / "clusters"

# 实例存储（可变工作副本）：画布编辑保存写这里
INSTANCES_DIR = DATA_ROOT / "workflows" / "instances"

# -----------------------------------------------------------------------------
# 编创：当前 creative_storage/，新 data/creative/
# -----------------------------------------------------------------------------
CREATIVE_BASE = get_creative_storage_root()
CREATIVE_UPLOADS_DIR = CREATIVE_BASE / "uploads"
CREATIVE_TASKS_DIR = CREATIVE_BASE / "tasks"
CREATIVE_PRESETS_DIR = CREATIVE_BASE / "presets"
CREATIVE_HISTORY_DIR = CREATIVE_BASE / "history"
CREATIVE_METADATA_FILE = CREATIVE_BASE / "tasks_metadata.json"

CREATIVE_BASE_NEW = get_creative_data_root()
CREATIVE_UPLOADS_DIR_NEW = CREATIVE_BASE_NEW / "uploads"
CREATIVE_TASKS_DIR_NEW = CREATIVE_BASE_NEW / "tasks"
CREATIVE_PRESETS_DIR_NEW = CREATIVE_BASE_NEW / "presets"
CREATIVE_HISTORY_DIR_NEW = CREATIVE_BASE_NEW / "history"
CREATIVE_METADATA_FILE_NEW = CREATIVE_BASE_NEW / "tasks_metadata.json"

# -----------------------------------------------------------------------------
# 审校剪辑工程与上传资产
# -----------------------------------------------------------------------------
REVIEW_EDITING_BASE_DIR = get_review_editing_assets_root()
REVIEW_EDITING_UPLOADS_DIR = REVIEW_EDITING_BASE_DIR / "uploads"
REVIEW_EDITING_PROJECTS_DIR = REVIEW_EDITING_BASE_DIR / "projects"

# -----------------------------------------------------------------------------
# 调度中心：项目任务状态、子任务、队列快照、指标
# -----------------------------------------------------------------------------
DISPATCH_BASE = get_dispatch_root()
DISPATCH_PROJECTS_DIR = DISPATCH_BASE / "projects"
DISPATCH_SUB_TASKS_DIR = DISPATCH_BASE / "sub_tasks"
DISPATCH_QUEUE_SNAPSHOTS_DIR = DISPATCH_BASE / "queue_snapshots"
DISPATCH_METADATA_DIR = DISPATCH_BASE / "metadata"
DISPATCH_QUEUE_OVERRIDES_DIR = DISPATCH_BASE / "queue_overrides"

# 调度相关指标
DISPATCH_METRICS_DIR = DATA_ROOT / "metrics" / "dispatch"
DISPATCH_EXECUTION_TIMES_FILE = DISPATCH_METRICS_DIR / "execution_times.json"
DISPATCH_QUEUE_METRICS_FILE = DISPATCH_METRICS_DIR / "queue_metrics.json"

# 调度配置
DISPATCH_CONFIG_DIR = get_dispatch_config_root()
DISPATCH_SCHEDULER_RULES_FILE = DISPATCH_CONFIG_DIR / "scheduler_rules.json"
DISPATCH_WORKER_CONFIG_FILE = DISPATCH_CONFIG_DIR / "worker_config.json"
DISPATCH_COST_RATES_FILE = DISPATCH_CONFIG_DIR / "cost_rates.json"

# 调度日志
DISPATCH_LOG_FILE = DATA_ROOT / "logs" / "dispatch.log"

# -----------------------------------------------------------------------------
# 统一任务 / 大产物 / 治理状态
# -----------------------------------------------------------------------------
TASKS_DATA_DIR = get_tasks_data_root()
VIDEO_TASKS_DIR = get_video_tasks_root()
ARTIFACTS_DIR = get_artifacts_root()
CLUSTER_PRESETS_DIR = get_cluster_presets_root()

AGENT_INBOX_DIR = get_agent_inbox_root()
AGENT_INBOX_PENDING_DIR = AGENT_INBOX_DIR / "pending"
AGENT_INBOX_PROCESSED_DIR = AGENT_INBOX_DIR / "processed"

GOVERNANCE_DATA_DIR = get_governance_data_root()
GOVERNANCE_CHECK_FILE = GOVERNANCE_DATA_DIR / "latest_check.json"
GOVERNANCE_RETRO_RUNS_DIR = GOVERNANCE_DATA_DIR / "retro_runs"
GOVERNANCE_SKILL_TREE_SCORES_FILE = GOVERNANCE_DATA_DIR / "skill_tree_scores.json"

KING_EVOLUTION_DIR = get_king_evolution_root()
RETRO_STATE_FILE = KING_EVOLUTION_DIR / "retrospective_state.json"
RETRO_CONFIG_FILE = KING_EVOLUTION_DIR / "retrospective_config.json"
ROUTING_LOG_FILE = KING_EVOLUTION_DIR / "agent_routing_log.jsonl"
AGENT_ROUTER_STATE_FILE = DATA_ROOT / "agent_router_state.json"

REVIEW_RUNTIME_DIR = get_review_runtime_root()
REVIEW_EVENTS_DIR = get_review_events_root()
REVIEW_PENDING_TASKS_DIR = REVIEW_RUNTIME_DIR / "pending_tasks"
REVIEW_QC_OUTPUTS_DIR = REVIEW_RUNTIME_DIR / "qc_outputs"
REVIEW_QC_QUEUE_DIR = REVIEW_RUNTIME_DIR / "qc_queue"
REVIEW_DECISIONS_DIR = REVIEW_EVENTS_DIR / "review_decisions"

LOG_ROOT = get_log_root()

# ── ADR-0232: Session / Agent 运行时路径 — 永远本地 ──────────
SESSION_RUNTIME_DIR = get_session_runtime_root()
SESSION_CONTEXT_DIR = get_session_context_root()
AGENT_ROUTING_DIR = get_agent_routing_root()
SERVICE_EVENTS_DIR = get_service_events_root()


def get_dispatch_project_file(task_id: str) -> Path:
    """获取项目任务状态文件路径"""
    return DISPATCH_PROJECTS_DIR / f"{task_id}.json"


def get_dispatch_sub_tasks_dir(task_id: str) -> Path:
    """获取项目的子任务目录"""
    return DISPATCH_SUB_TASKS_DIR / task_id


def get_dispatch_sub_task_file(task_id: str, sub_task_id: str) -> Path:
    """获取子任务状态文件路径"""
    return get_dispatch_sub_tasks_dir(task_id) / f"{sub_task_id}.json"


def ensure_dispatch_dirs() -> None:
    """确保调度中心所有目录存在"""
    dirs = [
        DISPATCH_PROJECTS_DIR,
        DISPATCH_SUB_TASKS_DIR,
        DISPATCH_QUEUE_SNAPSHOTS_DIR,
        DISPATCH_QUEUE_OVERRIDES_DIR,
        DISPATCH_METADATA_DIR,
        DISPATCH_METRICS_DIR,
        DISPATCH_CONFIG_DIR,
        DATA_ROOT / "logs"
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)


# -----------------------------------------------------------------------------
# 媒体资产管理：按执行 ID 组织，支持质检状态分类
# -----------------------------------------------------------------------------
# 资产状态
ASSET_STATUS_PENDING = "pending"      # 待质检
ASSET_STATUS_APPROVED = "approved"    # 质检通过
ASSET_STATUS_REJECTED = "rejected"    # 质检失败

# 资产类型
ASSET_TYPE_IMAGE = "images"
ASSET_TYPE_VIDEO = "videos"
ASSET_TYPE_AUDIO = "audios"
ASSET_TYPE_SUBTITLE = "subtitles"


def safe_path_segment(segment: str) -> str:
    """将可能含非法字符（如冒号）的字符串转为安全的目录名。

    Windows 不允许 : 出现在目录名中（仅盘符可用）。
    嵌套执行的 execution_id 形如 'uuid:node-15'，需将 : 替换为 _。
    """
    return segment.replace(":", "_").replace("<", "_").replace(">", "_").replace("|", "_")


# 向后兼容（ADR-0267-f7: 提升为公共 API，旧调用方仍可走此别名）
_safe_path_segment = safe_path_segment


def get_execution_assets_dir(execution_id: str) -> Path:
    """获取执行的资产根目录"""
    return get_workflow_executions_root() / _safe_path_segment(execution_id) / "assets"


def get_execution_assets_by_status(execution_id: str, status: str) -> Path:
    """获取执行的指定状态资产目录"""
    return get_execution_assets_dir(execution_id) / status


def get_execution_assets_by_type(execution_id: str, status: str, asset_type: str) -> Path:
    """获取执行的指定状态和类型的资产目录"""
    return get_execution_assets_by_status(execution_id, status) / asset_type


def get_execution_dir(execution_id: str) -> Path:
    """获取执行的根目录"""
    return get_workflow_executions_root() / _safe_path_segment(execution_id)


def execution_final_json_basename(execution_id: str) -> str:
    """执行目录下 `_final.json` 文件名（stem 与 `get_execution_dir` 同源 sanitization，避免非法文件名字符）。"""
    return f"{_safe_path_segment(execution_id)}_final.json"


def execution_summary_json_basename(execution_id: str) -> str:
    """执行目录下 `_summary.json` 文件名（规则同 `execution_final_json_basename`）。"""
    return f"{_safe_path_segment(execution_id)}_summary.json"


def get_execution_events_file(execution_id: str) -> Path:
    """获取执行的事件 JSONL 文件路径（SSOT，所有事件写入方统一使用）"""
    return get_workflow_executions_root() / _safe_path_segment(execution_id) / "events" / "events.jsonl"


def get_execution_metadata_dir(execution_id: str) -> Path:
    """获取执行的元数据目录"""
    return get_workflow_executions_root() / _safe_path_segment(execution_id) / "metadata"


def get_execution_assets_metadata_file(execution_id: str) -> Path:
    """获取执行的资产元数据文件路径"""
    return get_execution_metadata_dir(execution_id) / "assets.json"


def ensure_execution_asset_dirs(execution_id: str) -> None:
    """确保执行的所有资产目录存在"""
    for status in [ASSET_STATUS_PENDING, ASSET_STATUS_APPROVED, ASSET_STATUS_REJECTED]:
        for asset_type in [ASSET_TYPE_IMAGE, ASSET_TYPE_VIDEO, ASSET_TYPE_AUDIO, ASSET_TYPE_SUBTITLE]:
            path = get_execution_assets_by_type(execution_id, status, asset_type)
            path.mkdir(parents=True, exist_ok=True)
    
    # 确保元数据目录存在
    get_execution_metadata_dir(execution_id).mkdir(parents=True, exist_ok=True)


def __getattr__(name: str):
    """兼容旧代码 ``from utils.storage_paths import EXECUTIONS_DIR_NEW``（等价于当前 ``get_workflow_executions_root()``）。"""
    if name == "EXECUTIONS_DIR_NEW":
        return get_workflow_executions_root()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# -----------------------------------------------------------------------------
# 多租户路径桥接（Track D）
# -----------------------------------------------------------------------------
# 设计原则：
#   - 默认 SIQQIS_TENANT_LAYOUT=false → path_for 行为等价于直接 join，保持旧兼容。
#   - SIQQIS_TENANT_LAYOUT=true → 插入 ``tenants/<tenant_id>/`` 段，实现租户隔离。
#   - tenant_id 为空 / "__legacy__" 时走 legacy 路径，以支撑上线前影子期。
#   - 路由点：业务代码调用 path_for("review_editing", tenant_id, project_id, ...)
#     即可获取最终目录；配合 migrate_assets_to_tenant_layout 实现平滑迁移。
#
# 与 storage_bridge 的关系：
#   - storage_bridge.get(kind).resolve(tenant_id, *parts) 将调用此模块。
#   - 避免业务代码直接拼接字符串；统一通过 path_for 完成审计。
_KIND_ROOTS: dict[str, Path] = {
    "review_editing": REVIEW_EDITING_PROJECTS_DIR,
    "creative": CREATIVE_TASKS_DIR_NEW,
    "dispatch": DISPATCH_PROJECTS_DIR,
    "workflow_exec": get_workflow_executions_root(),
    "creative_uploads": CREATIVE_UPLOADS_DIR_NEW,
}


def _tenant_layout_enabled() -> bool:
    raw = os.environ.get("SIQQIS_TENANT_LAYOUT", "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _legacy_tenant_id() -> str:
    return os.environ.get("SIQQIS_LEGACY_TENANT", "__legacy__")


def path_for(
    kind: str,
    tenant_id: Optional[str],
    *parts: str,
    group_id: Optional[str] = None,
) -> Path:  # noqa: D401
    """返回 kind 根目录下 tenant（及可选用户组）作用域的拼接路径。

    Args:
        kind: 资产大类，`review_editing|creative|dispatch|workflow_exec|creative_uploads`。
        tenant_id: 租户 id；为 None/空/"__legacy__" 时按 legacy 目录处理。
        *parts: 后续子路径分段（如 project_id / execution_id）。
        group_id: 若设置，在租户路径下插入 ``groups/<group_id>/``（班级作品集等）。

    Returns:
        Path: 解析后的绝对路径（不会自动 mkdir）。
    """
    root = _KIND_ROOTS.get(kind)
    if root is None:
        raise KeyError(f"storage_paths.path_for: 未知 kind={kind!r}")
    tid = (tenant_id or "").strip() or _legacy_tenant_id()
    safe_parts = [_safe_path_segment(str(x)) for x in parts if x]
    gid = (group_id or "").strip()
    group_seg = Path()
    if gid:
        group_seg = Path("groups") / _safe_path_segment(gid)
    if _tenant_layout_enabled() and tid != _legacy_tenant_id():
        # 新布局：<root>/../tenants/<tid>/(groups/<gid>/)<root.name>/<parts...>
        base = root.parent / "tenants" / _safe_path_segment(tid)
        if group_seg.parts:
            base = base / group_seg
        return base / root.name / Path(*safe_parts)
    # 兼容布局：直接沿用旧 root，可选 groups 段
    if group_seg.parts:
        return root / group_seg / Path(*safe_parts)
    return root / Path(*safe_parts)


def ensure_path_for(
    kind: str,
    tenant_id: Optional[str],
    *parts: str,
    group_id: Optional[str] = None,
) -> Path:
    """path_for + mkdir。写入侧统一入口。"""
    p = path_for(kind, tenant_id, *parts, group_id=group_id)
    p.mkdir(parents=True, exist_ok=True)
    return p
