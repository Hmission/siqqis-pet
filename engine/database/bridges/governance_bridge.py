# D-FORMAT:v1
"""Governance + Execution Records 存储桥。"""

import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# v0.9.0 Phase 4 · 架构债 A1 解除：import 上洼到 utils/（shared 层 SSOT）
# 历史轨迹：
#   v0.9.0 Phase 3c · 用 try/except fallback 软降级（bridge 不能硬 import services）
#   v0.9.0 Phase 4  · 把两个 helper 从 services/ 物理搬迁到 utils/
#   services/video_center_*.py 现为 thin re-export，保业务层向后兼容
from utils.video_center_eligibility import execution_record_video_center_eligible
from utils.video_center_record_support import video_center_sort_key

from .common import _is_db, _get_conn, _json_parse
from utils.storage_roots import get_data_root

logger = logging.getLogger(__name__)
_EXECUTION_COLUMNS_READY = False
_LIST_DETAIL_STRING_SOFT_LIMIT = 512
_SENTINEL = object()
# 保存破损 DB 连接，阻止 Python GC 对其调用 __del__ → close() 阻塞 asyncio 事件循环
_broken_connections: list = []


def _parse_completed_after_iso(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _timestamp_from_execution_value(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace("Z", "+00:00")
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _completed_at_meets_filter(completed_at: Any, after_iso: str) -> bool:
    ts = _timestamp_from_execution_value(completed_at)
    boundary = _timestamp_from_execution_value(after_iso)
    if ts is None or boundary is None:
        return False
    return ts >= boundary
_LIST_DETAIL_INTERESTING_KEYS = {
    "_source",
    "prompt",
    "text",
    "user_prompt",
    "system_prompt",
    "model",
    "model_name",
    "provider_model",
    "service_type",
    "provider",
    "provider_id",
    "service_provider",
    "trace_id",
    "request_id",
    "provider_request_id",
    "gateway_request_id",
    "prompt_hash",
    "prompt_digest",
    "final_video_hash",
    "video_hash",
    "asset_hash",
    "sha256",
    "generated_at",
    "finished_at",
    "label_text",
    "watermark_text",
    "is_aigc",
    "visible_label_enabled",
    "allow_visible_label",
    "interaction_notice_enabled",
    "ai_notice_enabled",
    "watermark_enabled",
    "watermark",
    "watermark_mode",
    "input_filter_status",
    "output_filter_status",
    "policy_version",
    "governance_policy_version",
    "risk_flags",
    "risk_level",
    "review_status",
    "approval_status",
    "review_reason",
    "reason",
    "cip_root_hash",
    "cert_block_hash",
    "block_hash",
    "prev_block_hash",
    "signature",
    "cip_signature",
    "orientation",
    "aspect_orientation",
    "video_orientation",
    "width",
    "height",
    "video_width",
    "video_height",
    "video_url",
    "playback_url",
    "download_url",
    "thumbnail_url",
    "cover_image_url",
    "coverimageurl",
    "poster_url",
    "posterurl",
    "preview_image_url",
    "previewimageurl",
    "thumb_url",
    "thumburl",
    "first_frame_url",
    "firstframeurl",
}


def _execution_output_blob(data: Dict[str, Any]) -> Any:
    """统一 execution 输出载荷：优先 output_data，缺失时回退 result。"""
    if not isinstance(data, dict):
        return None
    output_data = data.get("output_data")
    if output_data is not None:
        return output_data
    return data.get("result")


def _execution_document_source(doc: Any) -> Optional[str]:
    """与 DB 列表摘要一致：优先顶层 source，否则 input_data._source。"""
    if not isinstance(doc, dict):
        return None
    top = doc.get("source")
    if isinstance(top, str) and top.strip():
        return top.strip()
    inp = doc.get("input_data")
    if isinstance(inp, dict):
        v = inp.get("_source")
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _execution_sidecar_max_bytes() -> int:
    raw = (os.getenv("SIQQIS_EXECUTION_SIDECAR_MAX_MB") or "50").strip()
    try:
        mb = float(raw)
    except ValueError:
        mb = 50.0
    return max(1024, int(mb * 1024 * 1024))


def _load_execution_strict_ssot() -> bool:
    """PG 模式下默认以 DB 行为 SSOT，不再合并 NAS 观测副本；设为 0/false 可恢复旧 merge。"""
    v = (os.getenv("SIQQIS_LOAD_EXECUTION_STRICT_SSOT") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")


def _probe_sidecar_readable(path: Any, *, exec_id_hint: str = "") -> bool:
    """侧 car 超过 SIQQIS_EXECUTION_SIDECAR_MAX_MB 则跳过，避免 SMB 上巨型 JSON 拖死读路径。"""
    if not path:
        return False
    try:
        p = Path(path)
        if not p.is_file():
            return False
        cap = _execution_sidecar_max_bytes()
        sz = p.stat().st_size
        if sz > cap:
            logger.warning(
                "execution_sidecar_oversized skip exec_id_hint=%s path=%s size_bytes=%s cap_bytes=%s",
                exec_id_hint,
                p,
                sz,
                cap,
            )
            return False
        return True
    except OSError:
        return False


def _load_execution_json_file(path: Any) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _load_execution_json_file_capped(path: Any, *, exec_id_hint: str = "") -> Optional[Dict[str, Any]]:
    if not _probe_sidecar_readable(path, exec_id_hint=exec_id_hint):
        return None
    return _load_execution_json_file(path)


def _execution_json_paths_for_id(exec_id: str) -> List[Any]:
    from utils.storage_paths import (
        EXECUTIONS_DIR,
        execution_final_json_basename,
        execution_summary_json_basename,
        get_execution_dir,
        get_workflow_executions_root,
    )

    execution_dir = get_execution_dir(exec_id)
    return [
        execution_dir / execution_summary_json_basename(exec_id),
        execution_dir / execution_final_json_basename(exec_id),
        get_workflow_executions_root() / f"{exec_id}.json",
        EXECUTIONS_DIR / f"{exec_id}.json",
    ]


def _execution_value_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    return False


def _merge_execution_documents(primary: Any, secondary: Any) -> Dict[str, Any]:
    base = dict(primary) if isinstance(primary, dict) else {}
    extra = dict(secondary) if isinstance(secondary, dict) else {}
    merged = dict(base)

    for key, value in extra.items():
        current = merged.get(key)
        if key not in merged or _execution_value_missing(current):
            merged[key] = value
            continue
        if isinstance(current, dict) and isinstance(value, dict):
            child = dict(current)
            for child_key, child_value in value.items():
                if child_key not in child or _execution_value_missing(child.get(child_key)):
                    child[child_key] = child_value
            merged[key] = child
            continue
        if isinstance(current, list) and isinstance(value, list) and len(value) > len(current):
            merged[key] = value

    execution_id = str(
        merged.get("execution_id")
        or merged.get("id")
        or base.get("execution_id")
        or base.get("id")
        or extra.get("execution_id")
        or extra.get("id")
        or ""
    ).strip()
    if execution_id:
        merged["execution_id"] = execution_id
        merged.setdefault("id", execution_id)
    if _execution_value_missing(merged.get("execution_log")) and isinstance(merged.get("node_summaries"), list):
        merged["execution_log"] = merged.get("node_summaries") or []
    return merged


def _write_execution_json_sidecar(exec_id: str, data: Dict[str, Any]) -> None:
    from utils.storage_paths import get_workflow_executions_root

    root = get_workflow_executions_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{exec_id}.json"
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, default=str)


def _iter_execution_json_documents(scan_budget: int) -> List[Dict[str, Any]]:
    from utils.storage_paths import (
        EXECUTIONS_DIR,
        get_workflow_executions_root,
    )

    documents: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    new_root = get_workflow_executions_root()

    if new_root.exists():
        try:
            for exec_dir in sorted(
                [path for path in new_root.iterdir() if path.is_dir()],
                key=lambda path: path.stat().st_mtime,
                reverse=True,
            ):
                for candidate in sorted(exec_dir.glob("*_summary.json"), reverse=True):
                    data = _load_execution_json_file(candidate)
                    exec_id = str((data or {}).get("id") or exec_dir.name).strip()
                    if data is None or not exec_id or exec_id in seen_ids:
                        continue
                    seen_ids.add(exec_id)
                    documents.append(data)
                    break
                if len(documents) >= scan_budget:
                    return documents
        except OSError:
            pass

        try:
            for flat_json in sorted(new_root.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True):
                data = _load_execution_json_file(flat_json)
                exec_id = str((data or {}).get("id") or flat_json.stem).strip()
                if data is None or not exec_id or exec_id in seen_ids:
                    continue
                seen_ids.add(exec_id)
                documents.append(data)
                if len(documents) >= scan_budget:
                    return documents
        except OSError:
            pass

    if EXECUTIONS_DIR.exists():
        try:
            for legacy_json in sorted(EXECUTIONS_DIR.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True):
                data = _load_execution_json_file(legacy_json)
                exec_id = str((data or {}).get("id") or legacy_json.stem).strip()
                if data is None or not exec_id or exec_id in seen_ids:
                    continue
                seen_ids.add(exec_id)
                documents.append(data)
                if len(documents) >= scan_budget:
                    return documents
        except OSError:
            pass

    return documents


def _compact_execution_string_for_list(value: str) -> str:
    """列表全文接口仅保留长字符串前缀，避免把大块 base64/二进制文本整包下发。"""
    if value.startswith(("http://", "https://", "/api/", "/static/", "models/")):
        return value
    if len(value) <= _LIST_DETAIL_STRING_SOFT_LIMIT:
        return value
    return f"{value[:_LIST_DETAIL_STRING_SOFT_LIMIT]}...[truncated {len(value) - _LIST_DETAIL_STRING_SOFT_LIMIT} chars]"


def _compact_execution_payload_for_list(value: Any) -> Any:
    """压缩列表全文接口中的超大字符串，同时保留结构与可检索字段。"""
    if isinstance(value, str):
        return _compact_execution_string_for_list(value)
    if isinstance(value, list):
        return [_compact_execution_payload_for_list(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _compact_execution_payload_for_list(item)
            for key, item in value.items()
        }
    return value


def _list_detail_scalar_projection(value: Any) -> Any:
    if isinstance(value, str):
        return _compact_execution_string_for_list(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)


def _project_execution_payload_for_list(value: Any, *, key: Optional[str] = None) -> Any:
    """仅保留视频中心列表真正消费的字段，避免返回整棵执行树。"""
    key_lower = str(key or "").strip().lower()
    if isinstance(value, dict):
        projected: Dict[str, Any] = {}
        for child_key, child_value in value.items():
            child_projection = _project_execution_payload_for_list(
                child_value,
                key=child_key,
            )
            if child_projection is not None:
                projected[child_key] = child_projection
        return projected or None
    if isinstance(value, list):
        projected_list = [
            _project_execution_payload_for_list(item, key=key)
            for item in value
        ]
        projected_list = [item for item in projected_list if item is not None]
        return projected_list or None
    if key_lower in _LIST_DETAIL_INTERESTING_KEYS:
        return _list_detail_scalar_projection(value)
    if isinstance(value, str):
        compact = _compact_execution_string_for_list(value)
        if compact.startswith(("http://", "https://", "/api/", "/static/", "models/")):
            return compact
        compact_lower = compact.lower()
        if "watermark" in compact_lower or "aigc" in compact_lower:
            return compact
    return None


def _project_execution_node_summary_for_list(node: Any) -> Any:
    if not isinstance(node, dict):
        return None
    projected = {
        key: node[key]
        for key in (
            "node_id",
            "node_label",
            "node_name",
            "status",
            "namespace",
            "step_index",
            "duration",
        )
        if key in node
    }
    result = node.get("result")
    if isinstance(result, dict):
        projected_result: Dict[str, Any] = {}
        node_type_id = result.get("node_type_id")
        if node_type_id is not None:
            projected_result["node_type_id"] = node_type_id
        for child_key, child_value in result.items():
            if child_key == "node_type_id":
                continue
            child_projection = _project_execution_payload_for_list(
                child_value,
                key=child_key,
            )
            if child_projection is not None:
                projected_result[child_key] = child_projection
        if projected_result:
            projected["result"] = projected_result
    return projected or None


def _execution_row_to_dict(
    row: Any,
    *,
    include_execution_log_alias: bool = True,
    compact_for_list: bool = False,
) -> Dict[str, Any]:
    """将 workflow_executions 查询行转为与 load_execution / JSON 落盘一致的 execution 字典。"""
    _ns = _json_parse(row["node_summaries"])
    if compact_for_list:
        if isinstance(_ns, list):
            _ns = [
                projected
                for projected in (
                    _project_execution_node_summary_for_list(item)
                    for item in _ns
                )
                if projected is not None
            ]
        else:
            _ns = _project_execution_payload_for_list(_ns)
    _log = _ns if isinstance(_ns, list) else []
    _input = _json_parse(row["input_data"])
    _output = _json_parse(row.get("output_data"))
    if compact_for_list:
        _input = _project_execution_payload_for_list(_input)
        _output = _project_execution_payload_for_list(_output)
    item = {
        "id": row["id"],
        "execution_id": row["id"],
        "workflow_id": row["workflow_id"],
        "status": row["status"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "total_duration_s": row["total_duration_s"],
        "total_steps": row["total_steps"],
        "success_count": row["success_count"],
        "error_count": row["error_count"],
        "first_error": row["first_error"],
        "node_summaries": _ns,
        "input_data": _input,
        "output_data": _output,
        "result": _output if isinstance(_output, dict) else _output,
    }
    if include_execution_log_alias:
        # 与 JSON 落盘一致：画布 showTestResults 读 execution_log
        item["execution_log"] = _log
    return item


def _ensure_workflow_execution_columns(conn) -> None:
    """运行时补齐执行表缺失列，避免 detail 契约随库表版本漂移。

    2026-04-22 三走后 · 可见性模型（SOP `docs/sop/VIDEO_VISIBILITY_SOP.md`）：
    旧库的 workflow_executions 没有可见性四列；init_postgres.py 只覆盖新库，
    已建库靠此函数幂等 ADD COLUMN IF NOT EXISTS 补齐，避免强依赖 DBA 手动迁移。
    列的规范语义见 SOP §二 数据模型。
    """
    global _EXECUTION_COLUMNS_READY
    if _EXECUTION_COLUMNS_READY:
        return
    conn.execute(
        """
        ALTER TABLE workflow_executions
        ADD COLUMN IF NOT EXISTS output_data TEXT
        """
    )
    # 可见性四列（幂等，缺列才加）
    conn.execute(
        """
        ALTER TABLE workflow_executions
        ADD COLUMN IF NOT EXISTS owner_user_id TEXT
        """
    )
    # 2026-04-22 热修 · 默认值由 'private_tenant' 改 'public'（SOP Q3-B 决策）
    # 首建库时默认值生效；升级库（列已存在且默认为旧值）由下面 ALTER COLUMN 幂等纠正
    conn.execute(
        """
        ALTER TABLE workflow_executions
        ADD COLUMN IF NOT EXISTS visibility TEXT NOT NULL DEFAULT 'public'
        """
    )
    conn.execute(
        """
        ALTER TABLE workflow_executions
        ADD COLUMN IF NOT EXISTS visibility_updated_at TEXT
        """
    )
    conn.execute(
        """
        ALTER TABLE workflow_executions
        ADD COLUMN IF NOT EXISTS visibility_updated_by TEXT
        """
    )
    # 升级库兼容：即便列是早先以 DEFAULT 'private_tenant' 建的，也把默认纠正为 public
    try:
        conn.execute(
            """
            ALTER TABLE workflow_executions
            ALTER COLUMN visibility SET DEFAULT 'public'
            """
        )
    except Exception:
        pass

    # 一次性幂等回填（legacy 热修）· 判据：
    #   - visibility='private_tenant'（系统自动填的默认值，或 20260422 首版 schema 填的）
    #   - visibility_updated_at IS NULL（用户从未通过 PUT endpoint 显式改过）
    # 这两个条件合起来 = "尚未经过 Q3-B 迁移的 legacy 行"。改后会打上
    # visibility_updated_at，下次启动不再命中。用户若将来显式设回 private_tenant，
    # PUT endpoint 会写 visibility_updated_at，不会被本回填覆盖。
    try:
        conn.execute(
            """
            UPDATE workflow_executions
               SET visibility = 'public',
                   visibility_updated_at = to_char(current_timestamp at time zone 'UTC',
                       'YYYY-MM-DD"T"HH24:MI:SS"Z"'),
                   visibility_updated_by = '__runtime_k4_backfill_q3b__'
             WHERE visibility = 'private_tenant'
               AND visibility_updated_at IS NULL
            """
        )
    except Exception:
        # to_char 不可用时的降级路径
        try:
            conn.execute(
                """
                UPDATE workflow_executions
                   SET visibility = 'public',
                       visibility_updated_at = strftime('%Y-%m-%dT%H:%M:%SZ','now'),
                       visibility_updated_by = '__runtime_k4_backfill_q3b__'
                 WHERE visibility = 'private_tenant'
                   AND visibility_updated_at IS NULL
                """
            )
        except Exception:
            # 最后兜底：纯 Python 时间戳
            import datetime as _dt
            _ts = _dt.datetime.now(tz=_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            conn.execute(
                "UPDATE workflow_executions "
                "SET visibility='public', visibility_updated_at=?, "
                "visibility_updated_by='__runtime_k4_backfill_q3b__' "
                "WHERE visibility='private_tenant' AND visibility_updated_at IS NULL",
                (_ts,),
            )

    # 视频中心列表热路径索引（与 init_postgres.py 保持一致）
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_wfexec_visibility_tenant
            ON workflow_executions(visibility, tenant_id, completed_at DESC)
        """
    )
    # Phase 6: 初始化失败结构化错误载荷
    conn.execute(
        """
        ALTER TABLE workflow_executions
        ADD COLUMN IF NOT EXISTS init_error TEXT
        """
    )
    conn.commit()
    _EXECUTION_COLUMNS_READY = True


# W13-α1 · tenant_id 漂移修复
#
# 迁移 `database/migrations/versions/20260420_tenant_rls.sql` 把
# `workflow_executions.tenant_id` 升为 NOT NULL 并回填 '__legacy__'，但
# `_ExecutionBridge.save_execution` 的 INSERT SQL 从未携带 tenant_id，导致 V4
# 试车后所有新 execution 100% 被 PG 的 not-null 约束拒收。此常量用作回退默认值：
#
# - 优先从 record 本身取（业务层显式带）
# - 其次从 `database.session.get_tenant_context()` 取（HTTP/任务入口注入的 ContextVar）
# - 最后退到 `__legacy__`，与迁移回填值保持一致（RLS shadow 模式下不会被拦）
#
# 这是"最小手术"：不触碰 RLS 策略本身，只确保写侧永远能过 not-null 约束。
# 日后如果业务上下文增强（所有 pipeline 执行都能拿到真 tenant_id），本常量会被
# 逐步冷下去，但在过渡期保持兼容。
_LEGACY_TENANT_FALLBACK = "__legacy__"


def _resolve_tenant_id(data: Dict[str, Any]) -> str:
    """按优先级解析落盘 tenant_id：record → ContextVar → __legacy__。"""
    raw = data.get("tenant_id")
    if raw is not None:
        s = str(raw).strip()
        if s:
            return s
    try:
        from database.session import get_tenant_context
        ctx = str(get_tenant_context() or "").strip()
        # 空串 / 通配 '*' 都不能作为真正的行级 tenant_id 写入
        if ctx and ctx != "*":
            return ctx
    except Exception:
        pass
    return _LEGACY_TENANT_FALLBACK


# ============================================================
# Governance Domain
# ============================================================

class _GovernanceBridge:
    """治理数据存储桥。"""

    def load_latest_check(self) -> Dict[str, Any]:
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM governance_checks ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if not row:
                    return {}
                return {
                    "mode": row["mode"],
                    "governance_score": row["governance_score"],
                    "total_checks": row["total_checks"],
                    "passed": row["passed"],
                    "failed": row["failed"],
                    "checks": _json_parse(row["checks"]),
                    "duration_seconds": row["duration_seconds"],
                    "created_at": row["created_at"],
                }
            finally:
                conn.close()
        # JSON — ADR-0165 P1: 读优先本地热数据，NAS fallback
        hot_path = get_governance_check_hot_path()
        if hot_path.exists():
            with open(hot_path, "r", encoding="utf-8") as f:
                return json.load(f)
        p = get_data_root() / "governance" / "latest_check.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_check(self, data: Dict[str, Any]) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("""
                    INSERT INTO governance_checks
                        (mode, governance_score, total_checks, passed, failed, checks, duration_seconds, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    data.get("mode", "quick"),
                    data.get("governance_score"),
                    data.get("total_checks", 0),
                    data.get("passed", 0),
                    data.get("failed", 0),
                    json.dumps(data.get("checks", []), ensure_ascii=False, default=str),
                    data.get("duration_seconds"),
                    datetime.now().isoformat(),
                    datetime.now().isoformat(),
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error("save_check DB error: %s", e)
                conn.rollback()
                return False
            finally:
                conn.close()
        # JSON fallback（STORAGE_BACKEND=json 时才跑到这）
        # ADR-0165 P1: dual-write 本地热数据 + NAS 冷备
        from utils.storage_roots import get_governance_check_hot_path as _get_hot_path
        _hot_json_path = _get_hot_path()  # _hot_data/data/governance/latest_check.json
        
        # 锁和写入路径统一用 NAS 路径（兼容现有 mutex 逻辑）
        p = get_data_root() / "governance" / "latest_check.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            from utils.atomic_json_write import atomic_write_json
            import hashlib
            _PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
            _lock_dir = _PROJECT_ROOT / "data" / ".locks"
            _lock_dir.mkdir(parents=True, exist_ok=True)
            _tag = hashlib.sha1(str(p).encode("utf-8")).hexdigest()[:12]
            _lock_path = _lock_dir / f"latest_check_{_tag}.lock"
            _meta = atomic_write_json(
                p,
                data,
                indent=2,
                ensure_ascii=False,
                default=str,
                mutex_lock_path=_lock_path,
                lock_timeout=5.0,
                strategy="inplace_binary",
                fsync=True,
            )
            if not _meta["locked"]:
                logger.warning(
                    "governance_bridge.save_check: file_mutex timeout 5s on %s; best-effort write without lock",
                    _lock_path,
                )
                atomic_write_json(
                    p, data, indent=2, ensure_ascii=False, default=str,
                    mutex_lock_path=None,
                    strategy="inplace_binary",
                    fsync=True,
                )
        except Exception:
            with open(p, "wb") as f:
                f.write(json.dumps(data, ensure_ascii=False, indent=2, default=str).encode("utf-8"))
        
        # 同步双写本地热数据 — 即使上面的 mutex 失败也要保证本地有最新副本
        try:
            _hot_json_path.parent.mkdir(parents=True, exist_ok=True)
            _hot_json_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8"
            )
        except OSError:
            pass  # 本地写失败不抛错
        
        return True

    def append_metrics(self, record: Dict[str, Any]) -> None:
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("""
                    INSERT INTO metrics_history (ts, score, passed, failed,
                        files_over_limit, session_memory_max_lines, uncommitted)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    datetime.now().isoformat(),
                    record.get("score"),
                    record.get("passed", 0),
                    record.get("failed", 0),
                    record.get("files_over_limit", 0),
                    record.get("session_memory_max_lines", 0),
                    record.get("uncommitted", 0),
                ))
                conn.commit()
            finally:
                conn.close()
        # JSON
        from utils.governance_metrics import append_governance_metrics_record

        append_governance_metrics_record(record)

    def append_log_alert(self, record: Dict[str, Any]) -> None:
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("""
                    INSERT INTO log_alerts (alert_type, file, size_mb, threshold_mb, message)
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    record.get("alert_type", "unknown"),
                    record.get("file"),
                    record.get("size_mb"),
                    record.get("threshold_mb"),
                    record.get("message"),
                ))
                conn.commit()
            finally:
                conn.close()
            return
        # JSON
        p = get_data_root() / "governance" / "log_alerts.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def list_log_alerts_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        """列出最近告警（SIQQIS_CORE 数据层，供通知管理消费）。"""
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    "SELECT id, alert_type, file, size_mb, threshold_mb, message FROM log_alerts ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [
                    {
                        "id": str(r["id"]),
                        "alert_id": str(r["id"]),
                        "alert_type": r["alert_type"],
                        "summary": r["message"] or r["alert_type"],
                        "message": r["message"],
                        "timestamp": None,
                        "read": False,
                    }
                    for r in rows
                ]
            finally:
                conn.close()
        p = get_data_root() / "governance" / "log_alerts.jsonl"
        if not p.exists():
            return []
        lines = p.read_text(encoding="utf-8").strip().splitlines()
        results = []
        for line in reversed(lines[-limit:]):
            try:
                r = json.loads(line)
                results.append({
                    "id": r.get("id", str(hash(line))),
                    "alert_id": r.get("id", r.get("alert_id", str(hash(line)))),
                    "alert_type": r.get("alert_type", "unknown"),
                    "summary": r.get("message", r.get("alert_type", "告警")),
                    "message": r.get("message", ""),
                    "timestamp": r.get("timestamp"),
                    "read": False,
                })
            except Exception:
                continue
        return results


# ============================================================
# Execution Records
# ============================================================

class _ExecutionBridge:
    """执行记录存储桥。"""

    @staticmethod
    def _calc_total_duration_s(data: Dict[str, Any], exec_id: str) -> Any:
        """DIAG-20260714: 计算 total_duration_s 并记录诊断日志。

        ADR-0310: 诊断日志按 execution_id 分册，写入
        {execution_dir}/diag.log，不混入通用 logger。
        """
        raw_ms = data.get("duration_ms")
        raw_td = data.get("total_duration_s")
        # 构建诊断日志行
        if raw_ms is not None:
            converted = float(raw_ms) / 1000.0
            diag_line = (
                f"[DIAG-dur_s] exec={exec_id[:20]} duration_ms={raw_ms}"
                f" → total_duration_s={converted} (via /1000)\n"
            )
            result = converted
        else:
            diag_line = (
                f"[DIAG-dur_s] exec={exec_id[:20]} duration_ms=None,"
                f" fallback total_duration_s={raw_td}\n"
            )
            result = raw_td
        # ADR-0310: 写入 per-execution diag.log
        try:
            from utils.storage_paths import get_execution_dir
            _diag_dir = str(get_execution_dir(exec_id))
            os.makedirs(_diag_dir, exist_ok=True)
            with open(os.path.join(_diag_dir, "diag.log"), "a", encoding="utf-8") as _df:
                from datetime import datetime as _dt
                _df.write(f"{_dt.now().isoformat()} {diag_line}")
        except Exception:
            pass  # BT07: 诊断日志失败不阻断业务
        return result

    def save_execution(self, exec_id: str, data: Dict[str, Any]) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                _ensure_workflow_execution_columns(conn)
                output_blob = _execution_output_blob(data)
                # W13-α1 · tenant_id not-null 漂移修复
                # 迁移 20260420_tenant_rls 把该列升为 NOT NULL，此处 INSERT 必须显式
                # 给值；UPDATE 分支不改 tenant_id（行级租户一旦落地不能因二次写入漂移）。
                tenant_id = _resolve_tenant_id(data)
                conn.execute("""
                    INSERT INTO workflow_executions
                        (id, workflow_id, status, started_at, completed_at,
                         total_duration_s, total_steps, success_count, error_count,
                         first_error, node_summaries, input_data, output_data,
                         tenant_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        status=excluded.status,
                        completed_at=excluded.completed_at,
                        total_duration_s=excluded.total_duration_s,
                        total_steps=excluded.total_steps,
                        success_count=excluded.success_count,
                        error_count=excluded.error_count,
                        first_error=excluded.first_error,
                        node_summaries=excluded.node_summaries,
                        input_data=COALESCE(excluded.input_data, workflow_executions.input_data),
                        output_data=COALESCE(excluded.output_data, workflow_executions.output_data),
                        updated_at=excluded.updated_at
                """, (
                    exec_id,
                    data.get("workflow_id"),
                    data.get("status", "running"),
                    data.get("started_at"),
                    data.get("completed_at"),
                    # total_duration_s 列预期秒值，duration_ms 是毫秒，需转换
                    # DIAG-20260714: 捕获实际写入值，追踪 dur_s 千倍异常
                    (self._calc_total_duration_s(data, exec_id)),
                    data.get("total_steps", 0),
                    data.get("success_count", 0),
                    data.get("error_count", 0),
                    data.get("error", data.get("first_error")),
                    json.dumps(data.get("node_summaries"), ensure_ascii=False, default=str) if data.get("node_summaries") else None,
                    json.dumps(data.get("input_data"), ensure_ascii=False, default=str) if data.get("input_data") else None,
                    json.dumps(output_blob, ensure_ascii=False, default=str) if output_blob is not None else None,
                    tenant_id,
                    datetime.now().isoformat(),
                    datetime.now().isoformat(),
                ))
                conn.commit()
                try:
                    _write_execution_json_sidecar(exec_id, data)
                except Exception as sidecar_err:
                    logger.warning("save_execution DB sidecar warn: %s", sidecar_err)
                return True
            except Exception as e:
                logger.error("save_execution DB error: %s", e)
                conn.rollback()
                # W13-α1 · 写侧静默黑洞补审计：
                # V4 试车暴露出这条 except 分支对"tenant_id NOT NULL 违约" 等数据库级
                # 拒绝**零可观测**。现在把失败事实同步到独立 JSONL 审计流（不触发 DB，
                # 不触发 ObserverBus，避免形成失败-审计-再失败的循环）。
                try:
                    from services.execution_persist_audit import (
                        record_save_execution_failure,
                    )
                    record_save_execution_failure(
                        execution_id=exec_id,
                        workflow_id=data.get("workflow_id"),
                        status=data.get("status"),
                        error=e,
                        record_keys=list(data.keys()) if isinstance(data, dict) else None,
                    )
                except Exception:
                    pass
                return False
            finally:
                conn.close()
        # JSON: save to executions dir
        from utils.storage_paths import get_workflow_executions_root

        _ex_root = get_workflow_executions_root()
        _ex_root.mkdir(parents=True, exist_ok=True)
        p = _ex_root / f"{exec_id}.json"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        try:
            _write_execution_json_sidecar(exec_id, data)
        except Exception as sidecar_err:
            logger.warning("save_execution JSON sidecar warn: %s", sidecar_err)
        return True

    def load_execution(self, exec_id: str) -> Optional[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                _ensure_workflow_execution_columns(conn)
                row = conn.execute(
                    "SELECT * FROM workflow_executions WHERE id = ?", (exec_id,)
                ).fetchone()
                row_doc = _execution_row_to_dict(row) if row else None
            finally:
                conn.close()
            if row_doc is not None:
                if _load_execution_strict_ssot():
                    return row_doc
                merged = row_doc
                for path in _execution_json_paths_for_id(exec_id):
                    data = _load_execution_json_file_capped(path, exec_id_hint=exec_id)
                    if data is not None:
                        merged = _merge_execution_documents(merged, data)
                return merged
        merged_file: Optional[Dict[str, Any]] = None
        for path in _execution_json_paths_for_id(exec_id):
            data = _load_execution_json_file_capped(path, exec_id_hint=exec_id)
            if data is not None:
                merged_file = _merge_execution_documents(merged_file or {}, data)
        return merged_file

    def delete_execution(self, exec_id: str) -> bool:
        removed = False
        if _is_db():
            conn = _get_conn()
            try:
                _ensure_workflow_execution_columns(conn)
                cur = conn.execute("DELETE FROM workflow_executions WHERE id = ?", (exec_id,))
                conn.commit()
                removed = bool(getattr(cur, "rowcount", 0))
            except Exception as e:
                logger.error("delete_execution DB error: %s", e)
                conn.rollback()
                return False
            finally:
                conn.close()

        for path in _execution_json_paths_for_id(exec_id):
            try:
                if path.exists():
                    path.unlink()
                    removed = True
            except OSError:
                continue

        try:
            from utils.storage_paths import get_execution_dir

            execution_dir = get_execution_dir(exec_id)
            if execution_dir.exists():
                shutil.rmtree(execution_dir, ignore_errors=False)
                removed = True
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning("delete_execution dir cleanup warn exec_id=%s err=%s", exec_id, e)

        try:
            from services.artifact_store import cleanup_artifacts

            if cleanup_artifacts(exec_id) > 0:
                removed = True
        except Exception as e:
            logger.warning("delete_execution artifact cleanup warn exec_id=%s err=%s", exec_id, e)

        return removed

    def _execution_list_db_query(
        self,
        workflow_id: Optional[str],
        statuses: Optional[List[str]],
        source: Optional[str],
        fetch_cap: int,
        full_document: bool,
        completed_after_iso: Optional[str] = None,
        video_center_only: bool = False,
        viewer: Optional[Any] = None,
    ) -> Tuple[str, Sequence[Any]]:
        """PostgreSQL：先对 wf 做 WHERE，再在子查询外对 inp=input_data::jsonb 抽字段（每行只 cast 一次）。

        viewer（可选）· 可见性下推（SSOT `auth.visibility_predicate`）：
        非 None 时追加 `build_visibility_sql_where` 的 WHERE 片段，保证
        SQL 层与 Python 层 `can_see_video` 严格同构。未登录观察者 → "1=0"
        直接返回空集。
        """
        conds: List[str] = []
        params: List[Any] = []
        if workflow_id:
            conds.append("wf.workflow_id = ?")
            params.append(workflow_id)
        if statuses:
            if len(statuses) == 1:
                conds.append("wf.status = ?")
                params.append(statuses[0])
            else:
                ph = ",".join(["?"] * len(statuses))
                conds.append(f"wf.status IN ({ph})")
                params.extend(statuses)
        if source:
            conds.append(
                "(wf.input_data IS NOT NULL AND btrim(wf.input_data) <> '' "
                "AND (wf.input_data::jsonb ->> '_source') = ?)"
            )
            params.append(source)
        if completed_after_iso:
            conds.append("(wf.completed_at IS NOT NULL AND wf.completed_at >= ?)")
            params.append(completed_after_iso)
        if viewer is not None:
            from auth.visibility_predicate import build_visibility_sql_where
            vis_clause, vis_params = build_visibility_sql_where(viewer, table_alias="wf")
            conds.append(vis_clause)
            params.extend(vis_params)
        where = (" WHERE " + " AND ".join(conds)) if conds else ""
        inp_expr = (
            "CASE WHEN wf.input_data IS NOT NULL AND btrim(wf.input_data) <> '' "
            "THEN wf.input_data::jsonb ELSE NULL END"
        )
        inner_base = (
            f"SELECT wf.id, wf.workflow_id, wf.status, wf.started_at, wf.completed_at, wf.total_duration_s, "
            f"wf.created_at, wf.tenant_id, wf.visibility, wf._vc_is_pinned, wf._vc_sort_time, {inp_expr} AS inp "
            f"FROM workflow_executions wf{where}"
        )
        # Phase F/G (2026-05-30): video_center 专用轻量查询，**绝不**对 input_data 做 jsonb 转换。
        # 实测：任何 input_data::jsonb 操作都会触发完整列读取（平均 294KB/行），75 行 = 22MB 传输。
        # 直接返回 input_data text，Python 层按需解析关键字段。
        inner_base_vc = (
            f"SELECT wf.id, wf.workflow_id, wf.status, wf.started_at, wf.completed_at, wf.total_duration_s, "
            f"wf.created_at, wf.tenant_id, wf.visibility, wf._vc_is_pinned, wf._vc_sort_time, "
            f"wf.input_data "
            f"FROM workflow_executions wf{where}"
        )
        inner_full = (
            f"SELECT wf.id, wf.workflow_id, wf.status, wf.started_at, wf.completed_at, wf.total_duration_s, "
            f"wf.total_steps, wf.success_count, wf.error_count, wf.first_error, wf.node_summaries, "
            f"wf.input_data, wf.output_data, wf.created_at, wf.updated_at, "
            f"wf.tenant_id, wf.visibility, wf.owner_user_id, wf.visibility_updated_at, "
            f"wf._vc_is_pinned, wf._vc_sort_time, {inp_expr} AS inp "
            f"FROM workflow_executions wf{where}"
        )
        if video_center_only:
            # Phase E (2026-05-30): 使用生成列 _vc_is_pinned 和 _vc_sort_time 排序。
            # 原表达式索引需对每行实时计算 input_data::jsonb（平均 294KB），耗时 1000ms+。
            # 生成列预计算排序键，索引扫描仅 0.1ms（99.99% 改进）。
            order_outer = (
                "ORDER BY s._vc_is_pinned ASC, s._vc_sort_time DESC, s.created_at DESC"
            )
        else:
            order_outer = "ORDER BY s.created_at DESC"

        if full_document:
            sql = (
                "SELECT s.id, s.workflow_id, s.status, s.started_at, s.completed_at, s.total_duration_s, "
                "s.total_steps, s.success_count, s.error_count, s.first_error, s.node_summaries, "
                "s.input_data, s.output_data, s.created_at, s.updated_at, "
                "s.tenant_id, s.visibility, s.owner_user_id, s.visibility_updated_at "
                f"FROM ({inner_full}) s {order_outer} LIMIT ?"
            )
        elif video_center_only:
            # Phase F/G: video_center 轻量查询，返回 input_data text 由 Python 解析。
            sql = (
                "SELECT s.id, s.workflow_id, s.status, s.started_at, s.completed_at, s.total_duration_s, "
                "s.tenant_id, s.visibility, s._vc_is_pinned, s._vc_sort_time, s.input_data "
                f"FROM ({inner_base_vc}) s {order_outer} LIMIT ?"
            )
        else:
            sql = (
                "SELECT s.id, s.workflow_id, s.status, s.started_at, s.completed_at, s.total_duration_s, "
                "s.inp ->> '_source' AS source, "
                "s.inp ->> 'review_status' AS review_status, "
                "s.inp ->> 'approval_status' AS approval_status, "
                "s.tenant_id, s.visibility, "
                "COALESCE(s.inp #>> '{video_center,is_pinned}', 'false') AS video_center_is_pinned, "
                "s.inp #>> '{video_center,pinned_at}' AS video_center_pinned_at "
                f"FROM ({inner_base}) s {order_outer} LIMIT ?"
            )
        params.append(fetch_cap)
        return sql, tuple(params)

    def list_executions(
        self,
        workflow_id: str = None,
        source: str = None,
        limit: int = 50,
        full_document: bool = False,
        status: Optional[str] = None,
        eligibility: Optional[str] = None,
        completed_after: Optional[str] = None,
        viewer: Optional[Any] = None,
    ) -> List[Dict[str, Any]]:
        statuses: Optional[List[str]] = None
        if status is not None:
            raw = str(status).strip()
            if raw:
                statuses = [p.strip() for p in raw.split(",") if p.strip()]
                if not statuses:
                    statuses = None
        if source is not None:
            so = str(source).strip()
            source = so if so else None

        elig_key = (str(eligibility).strip().lower() if eligibility else "") or ""
        video_center_only = elig_key == "video_center"
        after_iso = _parse_completed_after_iso(completed_after)

        # V4 试车 W13-ζ：vc_candidates 热路径修复。
        # SSOT `docs/platform/VIDEO_CENTER_ELIGIBILITY_SSOT.md` §1 规定
        # "流水线终态：执行状态为 success 或 completed（由列表 API status 查询参数保证）"。
        # 现实是调用方多数不传 status，导致 SQL 对全表 input_data 做 ::jsonb cast
        # 与 JSON path 排序，在 statement_timeout=3s / 表 ~900 行的规模下被 PG 强取消。
        # 策略：video_center_only 且 statuses 为空时，在 SQL 下推默认终态白名单，
        # 让 WHERE 命中 idx_wfexec_status_created_at（由
        # scripts/database/apply_wfexec_hot_indexes.py 幂等提供），同时 API 行为与
        # SSOT 语义收敛（仍只返回终态记录，不改变业务合约）。
        if video_center_only and not statuses:
            statuses = ["success", "completed"]

        # A3 fix (2026-05-30): video_center_only 优先走 DB，失败时自动降级到 JSON fallback。
        # 原因：PostgreSQL 后端已启用，JSON 文件扫描 O(N) 会阻塞 asyncio 事件循环（实测 20s+）。
        # 但如果 PG 不可用或查询超时，则降级到 JSON fallback 保证可用性。
        if _is_db():
            conn = _get_conn()
            try:
                _ensure_workflow_execution_columns(conn)
                # Phase C (2026-05-30): 降低 fetch_cap 倍数。
                # 实测 eligibility 过滤几乎不淘汰行（150/150 通过），
                # *3 放大导致 DB 传输过多 input_data (JSONB)，耗时 2-3s。
                # 改为 *1.5 既保留少量淘汰余量，又显著降低传输量。
                fetch_cap = max(1, int(limit))
                if video_center_only:
                    fetch_cap = min(500, max(int(fetch_cap * 1.5), fetch_cap))
                sql_push_source = bool(source)
                # W5.3 性能加固：video_center + full_document 时先走轻量查询筛选 + 排序 + 截断，
                # 再按 id 批量回填 full document，避免 360+ 行都把 MB 级 output_data 传到 Python 层。
                effective_full_document = full_document
                two_stage_full_fetch = bool(full_document and video_center_only)
                if two_stage_full_fetch:
                    effective_full_document = False
                sql, params = self._execution_list_db_query(
                    workflow_id,
                    statuses,
                    source if sql_push_source else None,
                    fetch_cap,
                    effective_full_document,
                    after_iso,
                    video_center_only,
                    viewer=viewer,
                )
                _db_vc_fallthrough = False
                try:
                    rows = conn.execute(sql, params).fetchall()
                except Exception as e:
                    if not sql_push_source:
                        if video_center_only:
                            logger.warning(
                                "list_executions: video_center DB 超时，走 JSON fallback: %s",
                                e,
                            )
                            _db_vc_fallthrough = True
                        else:
                            raise
                    if not _db_vc_fallthrough:
                        logger.warning(
                            "list_executions: jsonb _source 条件失败，回退内存过滤: %s",
                            e,
                        )
                        fb_cap = min(2000, max(fetch_cap * 3, fetch_cap))
                        if video_center_only:
                            fb_cap = min(5000, max(fb_cap, fetch_cap))
                        sql2, params2 = self._execution_list_db_query(
                            workflow_id,
                            statuses,
                            None,
                            fb_cap,
                            effective_full_document,
                            after_iso,
                            video_center_only,
                            viewer=viewer,
                        )
                        rows = conn.execute(sql2, params2).fetchall()
                        sql_push_source = False
                    else:
                        # 破损连接保活：阻止 Python GC 调用 __del__ → close() 阻塞事件循环
                        _broken_connections.append(conn)
                        conn = _SENTINEL

                if not _db_vc_fallthrough:
                    results: List[Dict[str, Any]] = []
                    for r in rows:
                        if effective_full_document:
                            item = _execution_row_to_dict(
                                r,
                                include_execution_log_alias=False,
                                compact_for_list=True,
                            )
                            inp = item.get("input_data")
                            if isinstance(inp, dict):
                                item["source"] = inp.get("_source")
                            if video_center_only:
                                raw_input = _json_parse(r.get("input_data"))
                                if isinstance(raw_input, dict):
                                    vc_meta = raw_input.get("video_center")
                                    if isinstance(vc_meta, dict):
                                        item["video_center_is_pinned"] = bool(vc_meta.get("is_pinned"))
                                        item["video_center_pinned_at"] = vc_meta.get("pinned_at")
                        else:
                            # Phase F/G: video_center 轻量查询返回 input_data text，Python 层解析。
                            item = {
                                "id": r["id"],
                                "workflow_id": r["workflow_id"],
                                "status": r["status"],
                                "started_at": r["started_at"],
                                "completed_at": r["completed_at"],
                                "total_duration_s": r["total_duration_s"],
                                "tenant_id": r.get("tenant_id"),
                                "visibility": r.get("visibility"),
                                "video_center_is_pinned": bool(r.get("_vc_is_pinned")),
                                "video_center_pinned_at": r.get("_vc_sort_time"),
                            }
                            # Python 层解析 input_data 获取 source/review_status/approval_status
                            raw_input = _json_parse(r.get("input_data"))
                            if isinstance(raw_input, dict):
                                item["source"] = raw_input.get("_source")
                                item["review_status"] = raw_input.get("review_status")
                                item["approval_status"] = raw_input.get("approval_status")
                        if source and not sql_push_source and item.get("source") != source:
                            continue
                        if video_center_only and not execution_record_video_center_eligible(item):
                            continue
                        results.append(item)
                    if video_center_only:
                        results.sort(key=video_center_sort_key)
                    if len(results) > int(limit):
                        results = results[: int(limit)]

                    if two_stage_full_fetch and results:
                        ordered_ids = [str(item.get("id")) for item in results if item.get("id")]
                        ordered_ids = [i for i in ordered_ids if i]
                        if ordered_ids:
                            placeholders = ",".join(["?"] * len(ordered_ids))
                            try:
                                full_rows = conn.execute(
                                    f"SELECT * FROM workflow_executions WHERE id IN ({placeholders})",
                                    tuple(ordered_ids),
                                ).fetchall()
                            except Exception as fetch_err:
                                logger.warning(
                                    "list_executions: video_center full 回填批量查询失败，保留轻量摘要: %s",
                                    fetch_err,
                                )
                                full_rows = []
                            full_by_id: Dict[str, Dict[str, Any]] = {}
                            for fr in full_rows:
                                row_id = str(fr["id"]) if fr is not None and fr.get("id") else ""
                                if not row_id:
                                    continue
                                doc = _execution_row_to_dict(
                                    fr,
                                    include_execution_log_alias=False,
                                    compact_for_list=True,
                                )
                                inp = doc.get("input_data")
                                if isinstance(inp, dict):
                                    doc["source"] = inp.get("_source")
                                    vc_meta = inp.get("video_center")
                                    if isinstance(vc_meta, dict):
                                        doc["video_center_is_pinned"] = bool(vc_meta.get("is_pinned"))
                                        doc["video_center_pinned_at"] = vc_meta.get("pinned_at")
                                full_by_id[row_id] = doc
                            merged_results: List[Dict[str, Any]] = []
                            for item in results:
                                row_id = str(item.get("id") or "")
                                full_doc = full_by_id.get(row_id)
                                if full_doc is not None:
                                    for preserved_key in (
                                        "video_center_is_pinned",
                                        "video_center_pinned_at",
                                        "review_status",
                                        "approval_status",
                                        "source",
                                    ):
                                        if preserved_key not in full_doc and preserved_key in item:
                                            full_doc[preserved_key] = item[preserved_key]
                                    merged_results.append(full_doc)
                                else:
                                    merged_results.append(item)
                            results = merged_results
                    return results
            finally:
                if conn is not None and conn is not _SENTINEL:
                    try:
                        conn.close()
                    except Exception:
                        pass
        results = []
        extra = bool(workflow_id or statuses or source or after_iso or video_center_only)
        scan_budget = min(8000, max(int(limit) * 30, 400)) if extra else max(int(limit) * 3, 60)
        # A3 perf fix (2026-05-30): video_center 大幅降低 scan_budget，避免扫描过多旧文件。
        # 视频中心只需要最近的成功执行记录，不需要回溯太久远的数据。
        if video_center_only:
            scan_budget = min(600, max(scan_budget, int(limit) * 5))  # 从 12000 降至 600
        for data in _iter_execution_json_documents(scan_budget):
            if workflow_id and data.get("workflow_id") != workflow_id:
                continue
            if statuses and data.get("status") not in statuses:
                continue
            if source and _execution_document_source(data) != source:
                continue
            if after_iso and not _completed_at_meets_filter(data.get("completed_at"), after_iso):
                continue
            if video_center_only and not execution_record_video_center_eligible(data):
                continue
            if viewer is not None:
                from auth.visibility_predicate import can_see_video
                if not can_see_video(viewer, data):
                    continue
            results.append(data)
        if video_center_only:
            results.sort(key=video_center_sort_key)
        if len(results) > limit:
            results = results[:limit]
        return results

    def count_executions(self) -> int:
        """执行记录总数。DB 走 COUNT(*)；JSON 降级走 executions 根目录扫描（子目录 + legacy *.json）。

        为 /stats 这类只要 count 的场景服务，避免 ``list_executions(limit=10000)``
        一次拉回全部大文档（每行 output_data 可能 MB 级）触发 SQL 命令超时。
        """
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM workflow_executions"
                ).fetchone()
                return int((row or {}).get("c") or 0) if hasattr(row, "get") else int(row["c"] or 0)
            finally:
                conn.close()
        from utils.storage_paths import EXECUTIONS_DIR, get_workflow_executions_root

        seen: set = set()
        new_root = get_workflow_executions_root()
        if new_root.exists():
            for child in new_root.iterdir():
                if child.is_dir():
                    seen.add(child.name)
        if EXECUTIONS_DIR.exists():
            for f in EXECUTIONS_DIR.glob("*.json"):
                seen.add(f.stem)
        return len(seen)

    def list_execution_qc_results(self, limit: int = 500) -> List[Dict[str, Any]]:
        """D3: 返回执行质检结果，供 QC 指标 API 消费。"""
        results: List[Dict[str, Any]] = []
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    "SELECT id, status, input_data FROM workflow_executions ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                for r in rows:
                    status = r["status"] or ""
                    input_data = _json_parse(r["input_data"]) or {}
                    item = {
                        "status": status,
                        "result": status,
                        "validator": input_data.get("failed_validator", "unknown"),
                        "_execution_id": r["id"],
                    }
                    results.append(item)
            finally:
                conn.close()
            return results
        from utils.storage_paths import EXECUTIONS_DIR, get_workflow_executions_root

        for base in (get_workflow_executions_root(), EXECUTIONS_DIR):
            if not base.exists():
                continue
            for exec_dir in base.iterdir():
                if not exec_dir.is_dir() or len(results) >= limit:
                    continue
                for qc_name in ("qc_result.json", "metadata/qc.json"):
                    qc_file = exec_dir / qc_name
                    if qc_file.exists():
                        try:
                            with open(qc_file, "r", encoding="utf-8") as f:
                                data = json.load(f)
                            data["_execution_id"] = exec_dir.name
                            results.append(data)
                            break
                        except (json.JSONDecodeError, OSError):
                            continue
        return results
