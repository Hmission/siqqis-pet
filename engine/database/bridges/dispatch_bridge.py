# D-FORMAT:v1
"""Dispatch 调度项目存储桥 — ADR-0234: NAS JSON → PostgreSQL 迁移。

双后端模式：
- DB 模式: dispatch_projects 表（PostgreSQL），SELECT/INSERT/UPDATE/DELETE
- JSON 模式: 文件级 I/O（现有逻辑，保留作为兜底）

DB 模式下列表查询直接在 SQL 层完成过滤+排序+分页，
消除 list_projects 全量 501 文件扫描导致的 asyncio 阻塞。
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .common import _is_db, _get_conn, _json_parse, _is_pg

logger = logging.getLogger(__name__)

# ── JSON 列（DB 存为 JSONB / Python dict）──
_JSONB_COLUMNS = {
    "payload", "execution_summary", "review_summary", "error_info",
    "pipeline_chain", "sub_task_counts", "cluster_status",
}

# ── DB→Python 行转换 ──
def _db_row_to_project(row: Dict[str, Any]) -> Dict[str, Any]:
    """将 DB 行转为与 JSON 文件一致的 dict 结构。"""
    if not row:
        return {}
    project = dict(row)
    # 解析 JSONB 列
    for col in _JSONB_COLUMNS:
        val = project.get(col)
        if isinstance(val, str):
            try:
                project[col] = json.loads(val)
            except (json.JSONDecodeError, TypeError):
                project[col] = {}
        elif val is None:
            project[col] = {}
    # 时间戳转 ISO 字符串（兼容 JSON 文件格式）
    for ts_col in ("created_at", "updated_at", "deleted_at", "last_chain_event_at"):
        val = project.get(ts_col)
        if hasattr(val, "isoformat"):
            project[ts_col] = val.isoformat()
    return project


def _project_to_db_row(project: Dict[str, Any]) -> Dict[str, Any]:
    """将 project dict 转为 DB 写入用的行。"""
    row = dict(project)
    # JSONB 列序列化
    for col in _JSONB_COLUMNS:
        val = row.get(col)
        if isinstance(val, (dict, list)):
            row[col] = json.dumps(val, ensure_ascii=False)
        elif val is None:
            row[col] = "{}"
    return row


# ═══════════════════════════════════════════════
#  _DispatchBridge
# ═══════════════════════════════════════════════

class _DispatchBridge:
    """调度项目存储桥 — DB 优先，JSON 兜底。"""

    # ── 读操作 ──

    def load_project(self, task_id: str) -> Optional[Dict[str, Any]]:
        """加载单个项目。"""
        if _is_db():
            return self._load_project_db(task_id)
        return self._load_project_json(task_id)

    def _load_project_db(self, task_id: str) -> Optional[Dict[str, Any]]:
        conn = None
        try:
            conn = _get_conn()
            cur = conn.execute(
                "SELECT * FROM dispatch_projects WHERE task_id = %s",
                (task_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return _db_row_to_project(dict(row))
        except Exception as e:
            logger.error("[DispatchBridge] load_project DB 失败: %s %s", task_id, e)
            return None
        finally:
            if conn:
                conn.close()

    def _load_project_json(self, task_id: str) -> Optional[Dict[str, Any]]:
        """JSON 回退 — 由 DispatchStorageManager 处理，此处返回 None 表示未实现。"""
        return None  # 调用方自行处理 JSON 文件读取

    # ── 列表查询（DB 模式下 SQL 过滤+排序+分页）──

    def list_projects(
        self,
        workflow_id: Optional[str] = None,
        status: Optional[str] = None,
        statuses: Optional[List[str]] = None,
        project_type: Optional[str] = None,
        creative_task_type: Optional[str] = None,
        dispatch_lane: Optional[str] = None,
        source_channel: Optional[str] = None,
        linked_execution_id: Optional[str] = None,
        linked_unified_task_id: Optional[str] = None,
        owner_user_id: Optional[str] = None,
        include_deleted: bool = False,
        only_deleted: bool = False,
        search: Optional[str] = None,
        time_range: Optional[Dict[str, str]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """列出项目 — DB 模式：SQL 直查 + 分页。"""
        if _is_db():
            return self._list_projects_db(
                workflow_id=workflow_id,
                status=status,
                statuses=statuses,
                project_type=project_type,
                creative_task_type=creative_task_type,
                dispatch_lane=dispatch_lane,
                source_channel=source_channel,
                linked_execution_id=linked_execution_id,
                linked_unified_task_id=linked_unified_task_id,
                owner_user_id=owner_user_id,
                include_deleted=include_deleted,
                only_deleted=only_deleted,
                search=search,
                time_range=time_range,
                limit=limit,
                offset=offset,
            )
        return {"items": [], "total": 0}  # JSON 模式由 DispatchStorageManager 处理

    def _list_projects_db(self, **kwargs) -> Dict[str, Any]:
        conn = None
        try:
            conn = _get_conn()
            where_clauses: List[str] = []
            params: List[Any] = []

            # 删除状态
            only_deleted = kwargs.get("only_deleted", False)
            include_deleted = kwargs.get("include_deleted", False)
            if only_deleted:
                where_clauses.append("record_status = 'deleted'")
            elif not include_deleted:
                where_clauses.append("record_status != 'deleted'")

            # 过滤条件
            _add_eq_filter(where_clauses, params, "workflow_id", kwargs.get("workflow_id"))
            _add_eq_filter(where_clauses, params, "project_type", kwargs.get("project_type"))
            _add_eq_filter(where_clauses, params, "creative_task_type", kwargs.get("creative_task_type"))
            _add_eq_filter(where_clauses, params, "dispatch_lane", kwargs.get("dispatch_lane"))
            _add_eq_filter(where_clauses, params, "source_channel", kwargs.get("source_channel"))
            _add_eq_filter(where_clauses, params, "linked_execution_id", kwargs.get("linked_execution_id"))
            _add_eq_filter(where_clauses, params, "linked_unified_task_id", kwargs.get("linked_unified_task_id"))
            _add_eq_filter(where_clauses, params, "owner_user_id", kwargs.get("owner_user_id"))

            # status 过滤
            statuses = kwargs.get("statuses")
            if statuses:
                placeholders = ", ".join(["%s"] * len(statuses))
                where_clauses.append(f"status IN ({placeholders})")
                params.extend(statuses)
            elif kwargs.get("status"):
                _add_eq_filter(where_clauses, params, "status", kwargs.get("status"))

            # 搜索
            search = kwargs.get("search")
            if search:
                search_term = f"%{search}%"
                where_clauses.append(
                    "(project_name ILIKE %s OR task_id ILIKE %s OR workflow_name ILIKE %s OR workflow_id ILIKE %s)"
                )
                params.extend([search_term, search_term, search_term, search_term])

            # 时间范围
            time_range = kwargs.get("time_range")
            if time_range:
                if time_range.get("start"):
                    where_clauses.append("created_at >= %s")
                    params.append(time_range["start"])
                if time_range.get("end"):
                    where_clauses.append("created_at <= %s")
                    params.append(time_range["end"])

            where_sql = (" AND ".join(where_clauses)) if where_clauses else "TRUE"

            # Count
            count_cur = conn.execute(
                f"SELECT COUNT(*) AS total FROM dispatch_projects WHERE {where_sql}",
                tuple(params),
            )
            total = count_cur.fetchone()["total"]

            # 查询 + 排序 + 分页
            limit = kwargs.get("limit", 50)
            offset = kwargs.get("offset", 0)
            query_sql = (
                f"SELECT * FROM dispatch_projects WHERE {where_sql} "
                f"ORDER BY is_pinned DESC, display_order DESC NULLS LAST, created_at DESC "
                f"LIMIT %s OFFSET %s"
            )
            params.extend([limit, offset])
            cur = conn.execute(query_sql, tuple(params))
            rows = cur.fetchall()
            items = [_db_row_to_project(dict(r)) for r in rows]

            return {"items": items, "total": total}
        except Exception as e:
            logger.error("[DispatchBridge] list_projects DB 失败: %s", e)
            return {"items": [], "total": 0}
        finally:
            if conn:
                conn.close()

    # ── 写操作（含乐观锁）──

    def save_project(self, project: Dict[str, Any]) -> bool:
        """保存项目 — DB: UPSERT + 乐观锁。"""
        if _is_db():
            return self._save_project_db(project)
        return False  # JSON 模式由 DispatchStorageManager 处理

    def _save_project_db(self, project: Dict[str, Any]) -> bool:
        conn = None
        try:
            row = _project_to_db_row(project)
            task_id = row.get("task_id")
            if not task_id:
                logger.error("[DispatchBridge] save_project 缺少 task_id")
                return False

            columns = [
                "task_id", "project_name", "workflow_id", "workflow_name",
                "status", "project_type", "creative_task_type", "dispatch_lane",
                "source_channel", "record_status", "is_pinned", "display_order",
                "owner_user_id", "actor_user_id", "requested_by",
                "linked_execution_id", "linked_unified_task_id", "origin_task_id",
                "chain_correlation_id", "chain_stage", "blocking_reason_code",
                "resume_step_id", "last_chain_event", "last_chain_event_at",
                "payload", "execution_summary", "review_summary", "error_info",
                "pipeline_chain", "sub_task_counts", "cluster_status",
                "worker_id", "assigned_worker", "lane_reason",
                "created_at", "updated_at", "deleted_at",
            ]

            values = [row.get(c) for c in columns]
            now_iso = datetime.now(timezone.utc).isoformat()
            if row.get("updated_at") is None:
                idx = columns.index("updated_at")
                values[idx] = now_iso
            if row.get("created_at") is None:
                idx = columns.index("created_at")
                values[idx] = now_iso

            set_clauses = [f"{c} = EXCLUDED.{c}" for c in columns if c != "task_id"]
            col_list = ", ".join(columns)
            val_placeholders = ", ".join(["%s"] * len(values))
            set_sql = ", ".join(set_clauses)

            sql = (
                f"INSERT INTO dispatch_projects ({col_list}) VALUES ({val_placeholders}) "
                f"ON CONFLICT (task_id) DO UPDATE SET {set_sql} "
                f"WHERE dispatch_projects.updated_at <= EXCLUDED.updated_at"
            )

            conn = _get_conn()
            conn.execute(sql, tuple(values))
            conn.commit()
            return True
        except Exception as e:
            logger.error("[DispatchBridge] save_project DB 失败: %s %s", project.get("task_id"), e)
            if conn:
                try:
                    conn._conn.rollback()
                except Exception:
                    pass
            return False
        finally:
            if conn:
                conn.close()

    def delete_project(self, task_id: str) -> bool:
        """软删除项目。"""
        if _is_db():
            return self._delete_project_db(task_id)
        return False

    def _delete_project_db(self, task_id: str) -> bool:
        conn = None
        try:
            conn = _get_conn()
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE dispatch_projects SET record_status = 'deleted', deleted_at = %s, updated_at = %s WHERE task_id = %s",
                (now, now, task_id),
            )
            conn.commit()
            return True
        except Exception as e:
            logger.error("[DispatchBridge] delete_project DB 失败: %s %s", task_id, e)
            return False
        finally:
            if conn:
                conn.close()

    def hard_delete_project(self, task_id: str) -> bool:
        """物理删除项目。"""
        if _is_db():
            return self._hard_delete_project_db(task_id)
        return False

    def _hard_delete_project_db(self, task_id: str) -> bool:
        conn = None
        try:
            conn = _get_conn()
            conn.execute("DELETE FROM dispatch_projects WHERE task_id = %s", (task_id,))
            conn.commit()
            return True
        except Exception as e:
            logger.error("[DispatchBridge] hard_delete_project DB 失败: %s %s", task_id, e)
            return False
        finally:
            if conn:
                conn.close()

    # ── 健康检查 ──

    def health_check(self) -> Dict[str, Any]:
        """检查 dispatch 存储后端状态。"""
        if _is_db():
            conn = None
            try:
                conn = _get_conn()
                cur = conn.execute("SELECT COUNT(*) AS cnt FROM dispatch_projects")
                cnt = cur.fetchone()["cnt"]
                return {"backend": "postgres", "healthy": True, "project_count": cnt}
            except Exception as e:
                return {"backend": "postgres", "healthy": False, "error": str(e)}
            finally:
                if conn:
                    conn.close()
        return {"backend": "json", "healthy": True}


# ── 辅助函数 ──

def _add_eq_filter(clauses: List[str], params: List[Any], column: str, value: Any) -> None:
    if value is not None and value != "":
        clauses.append(f"{column} = %s")
        params.append(value)


# ── 模块级单例 ──

dispatch_storage = _DispatchBridge()
