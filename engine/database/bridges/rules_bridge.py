# D-FORMAT:v1
"""
SIQQIS_CORE 规则变更/提案 Bridge — rule_changelog、rule_proposals 表的 SQL 读写层。

修改前置条件:
- siqqis_core.rule_changelog、siqqis_core.rule_proposals 表已通过 scripts/database/siqqis_core_db_migrate.py 创建

修改约束:
- 所有写入必须 commit 或 rollback，不可静默吞错
- status 仅允许 pending/approved/rejected
"""

import json
import logging
from typing import Any, Dict, List, Optional

from database.bridges.common import _get_conn, _json_parse

logger = logging.getLogger(__name__)

VALID_PROPOSAL_STATUSES = frozenset(["pending", "approved", "rejected"])


class _SiqqisCoreRulesBridge:
    """SIQQIS_CORE 规则变更/提案存储桥。"""

    def save_changelog(
        self,
        file_path: str,
        old_version: str,
        new_version: str,
        changes_summary: str,
        author: str,
        proposal_id: Optional[str] = None,
    ) -> int:
        """写入一条规则变更记录。"""
        conn = _get_conn()
        try:
            cur = conn.execute(
                "INSERT INTO siqqis_core.rule_changelog "
                "(file_path, old_version, new_version, changes_summary, author, proposal_id) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (file_path, old_version, new_version, changes_summary, author, proposal_id),
            )
            row = cur.fetchone()
            conn.commit()
            return row["id"]
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_changelog(
        self,
        file_path: Optional[str] = None,
        hours: int = 168,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """查询规则变更历史。"""
        conditions = ["created_at > NOW() - INTERVAL '1 hour' * %s"]
        params: List[Any] = [hours]
        if file_path is not None:
            conditions.append("file_path = %s")
            params.append(file_path)
        params.append(limit)
        where_clause = " AND ".join(conditions)
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT id, file_path, old_version, new_version, changes_summary, "
                "author, proposal_id, created_at "
                f"FROM siqqis_core.rule_changelog WHERE {where_clause} "
                "ORDER BY created_at DESC LIMIT %s",
                tuple(params),
            ).fetchall()
            return [_changelog_row_to_dict(r) for r in rows]
        finally:
            conn.close()

    def save_proposal(
        self,
        proposal_id: str,
        file_path: str,
        proposal: dict,
        feedback_source: str = "",
    ) -> None:
        """写入一条规则修订提案。"""
        conn = _get_conn()
        try:
            conn.execute(
                "INSERT INTO siqqis_core.rule_proposals (id, file_path, proposal, status, feedback_source) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    proposal_id,
                    file_path,
                    json.dumps(proposal, ensure_ascii=False, default=str),
                    "pending",
                    feedback_source,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_proposal_status(self, proposal_id: str, status: str) -> None:
        """更新提案状态（pending/approved/rejected）。"""
        if status not in VALID_PROPOSAL_STATUSES:
            raise ValueError(
                f"未知 status: {status!r}，合法值: {VALID_PROPOSAL_STATUSES}"
            )
        conn = _get_conn()
        try:
            conn.execute(
                "UPDATE siqqis_core.rule_proposals SET status = %s, reviewed_at = NOW() WHERE id = %s",
                (status, proposal_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_proposals(
        self,
        status: Optional[str] = None,
        file_path: Optional[str] = None,
        proposal_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """查询规则提案。"""
        conditions = ["1=1"]
        params: List[Any] = []
        if status is not None:
            conditions.append("status = %s")
            params.append(status)
        if file_path is not None:
            conditions.append("file_path = %s")
            params.append(file_path)
        if proposal_id is not None:
            conditions.append("id = %s")
            params.append(proposal_id)
        params.append(limit)
        where_clause = " AND ".join(conditions)
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT id, file_path, proposal, status, feedback_source, reviewed_at, created_at "
                f"FROM siqqis_core.rule_proposals WHERE {where_clause} "
                "ORDER BY created_at DESC LIMIT %s",
                tuple(params),
            ).fetchall()
            return [_proposal_row_to_dict(r) for r in rows]
        finally:
            conn.close()

    def cleanup(
        self,
        changelog_days: int = 365,
        proposal_days: int = 90,
    ) -> None:
        """清理过期数据。"""
        conn = _get_conn()
        try:
            conn.execute(
                "DELETE FROM siqqis_core.rule_changelog WHERE created_at < NOW() - INTERVAL '1 day' * %s",
                (changelog_days,),
            )
            conn.execute(
                "DELETE FROM siqqis_core.rule_proposals WHERE created_at < NOW() - INTERVAL '1 day' * %s",
                (proposal_days,),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _changelog_row_to_dict(row) -> Dict[str, Any]:
    """将 DB row 转为标准字典。"""
    d = dict(row)
    if "created_at" in d and d["created_at"] is not None:
        d["created_at"] = str(d["created_at"])
    return d


def _proposal_row_to_dict(row) -> Dict[str, Any]:
    """将 DB row 转为标准字典，自动解析 JSONB proposal 字段。"""
    d = dict(row)
    if "proposal" in d:
        d["proposal"] = _json_parse(d["proposal"])
    for ts_field in ("reviewed_at", "created_at"):
        if ts_field in d and d[ts_field] is not None:
            d[ts_field] = str(d[ts_field])
    return d
