"""Audit mixin for _AuthBridge. ADR-0230 Phase 1."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from ...common import _is_db, _get_conn


class _AuthBridgeAuditMixin:
    # ── Audit ─────────────────────────────────────────────────────────

    def insert_audit_event(self, row: Dict[str, Any]) -> None:
        """
        写入 auth_audit_events；自动维护 tamper-evident 哈希链：
            prev_hash   ← 链上最后一条的 row_hash
            chain_seq   ← 链上最后一条的 chain_seq + 1
            row_hash    ← sha256(prev_hash|event_id|action|occurred_at|payload)

        关键字段：severity ∈ {info, warning, error, critical}
        """
        self._require_db()
        import hashlib

        conn = _get_conn()
        try:
            payload = row.get("payload_json")
            if isinstance(payload, dict):
                payload = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            elif payload is None:
                payload = ""

            cur = conn.execute(
                "SELECT row_hash, chain_seq FROM auth_audit_events "
                "WHERE chain_seq IS NOT NULL "
                "ORDER BY chain_seq DESC LIMIT 1"
            )
            last = cur.fetchone()
            cur.close()
            prev_hash = (last or {}).get("row_hash") or ""
            next_seq = ((last or {}).get("chain_seq") or 0) + 1

            occurred_at = row.get("occurred_at") or datetime.utcnow().isoformat()
            row_hash_input = f"{prev_hash}|{row['event_id']}|{row['action']}|{occurred_at}|{payload}"
            row_hash = hashlib.sha256(row_hash_input.encode("utf-8")).hexdigest()

            conn.execute(
                """
                INSERT INTO auth_audit_events (
                    event_id, tenant_id, user_id, action, target,
                    ip, user_agent, payload_json, occurred_at,
                    severity, prev_hash, row_hash, chain_seq
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["event_id"],
                    row.get("tenant_id"),
                    row.get("user_id"),
                    row["action"],
                    row.get("target"),
                    row.get("ip"),
                    row.get("user_agent"),
                    payload,
                    occurred_at,
                    row.get("severity") or "info",
                    prev_hash,
                    row_hash,
                    next_seq,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def list_audit_events(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        action_prefix: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        severity: Optional[str] = None,
        since_iso: Optional[str] = None,
        until_iso: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """查询 auth_audit_events 列表，按 chain_seq DESC 排序。

        约定：
          - limit 硬上限 500；offset 硬下限 0
          - action_prefix 走 `action LIKE %s`（'view_as.' → 'view_as.set' 和 'view_as.clear' 都命中）
          - tenant_id=None 时**不加** tenant 过滤（调用方自行保证权限）；传入具体 tid 则仅该租户
          - payload_json 保持字符串返回（调用方自己 json.loads，控制开销）
        """
        self._require_db()
        lim = max(1, min(int(limit), 500))
        off = max(0, int(offset))
        where: List[str] = []
        params: List[Any] = []
        if action_prefix:
            where.append("action LIKE %s")
            params.append(f"{action_prefix}%")
        if actor_user_id:
            where.append("user_id = %s")
            params.append(actor_user_id)
        if tenant_id:
            where.append("tenant_id = %s")
            params.append(tenant_id)
        if severity:
            where.append("severity = %s")
            params.append(severity)
        if since_iso:
            where.append("occurred_at >= %s")
            params.append(since_iso)
        if until_iso:
            where.append("occurred_at <= %s")
            params.append(until_iso)
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        sql = (
            "SELECT event_id, tenant_id, user_id, action, target, ip, user_agent, "
            "       payload_json, occurred_at, severity, prev_hash, row_hash, chain_seq "
            "FROM auth_audit_events"
            f"{where_sql} "
            "ORDER BY chain_seq DESC NULLS LAST, occurred_at DESC "
            "LIMIT %s OFFSET %s"
        )
        params.extend([lim, off])
        conn = _get_conn()
        try:
            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def count_audit_events(
        self,
        *,
        action_prefix: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        severity: Optional[str] = None,
        since_iso: Optional[str] = None,
        until_iso: Optional[str] = None,
    ) -> int:
        """与 list_audit_events 同条件下的总行数，用于分页。"""
        self._require_db()
        where: List[str] = []
        params: List[Any] = []
        if action_prefix:
            where.append("action LIKE %s")
            params.append(f"{action_prefix}%")
        if actor_user_id:
            where.append("user_id = %s")
            params.append(actor_user_id)
        if tenant_id:
            where.append("tenant_id = %s")
            params.append(tenant_id)
        if severity:
            where.append("severity = %s")
            params.append(severity)
        if since_iso:
            where.append("occurred_at >= %s")
            params.append(since_iso)
        if until_iso:
            where.append("occurred_at <= %s")
            params.append(until_iso)
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        sql = f"SELECT COUNT(*) AS n FROM auth_audit_events{where_sql}"
        conn = _get_conn()
        try:
            cur = conn.execute(sql, tuple(params))
            row = cur.fetchone()
            cur.close()
            return int((row or {}).get("n") or 0)
        finally:
            conn.close()

    def list_audit_chain_asc(
        self,
        *,
        tenant_id: Optional[str] = None,
        since_iso: Optional[str] = None,
        after_chain_seq: Optional[int] = None,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        """按 chain_seq ASC 返回审计链校验所需字段。

        用途：`POST|GET /api/admin/audit-events/verify-chain` 的重算哈希链完整性。
        跟 list_audit_events 的区别：
          - 顺序：ASC（校验必须按时间正序）
          - 字段：只取校验必需的（event_id/action/occurred_at/payload_json/prev_hash/row_hash/chain_seq）
                 ——省掉 user_id/ip/target 等展示字段，大幅减小带宽
          - 硬上限：1000（比 list 的 500 高一倍——校验是单次行为，上限可以宽）

        V11-N · 新增 `after_chain_seq` 参数用于游标分段：调用方传入上一段最后一条的
        `chain_seq`，这里会用 `chain_seq > after_chain_seq` 进一步过滤。相比 `since_iso`，
        `chain_seq` 是单调 BIGSERIAL，不存在"同一时间戳两条数据"的分段歧义。
        """
        self._require_db()
        lim = max(1, min(int(limit), 1000))
        where: List[str] = ["chain_seq IS NOT NULL"]
        params: List[Any] = []
        if tenant_id:
            where.append("tenant_id = %s")
            params.append(tenant_id)
        if since_iso:
            where.append("occurred_at >= %s")
            params.append(since_iso)
        if after_chain_seq is not None:
            where.append("chain_seq > %s")
            params.append(int(after_chain_seq))
        where_sql = " WHERE " + " AND ".join(where)
        sql = (
            "SELECT event_id, action, occurred_at, payload_json, "
            "       prev_hash, row_hash, chain_seq, tenant_id "
            "FROM auth_audit_events"
            f"{where_sql} "
            "ORDER BY chain_seq ASC "
            "LIMIT %s"
        )
        params.append(lim)
        conn = _get_conn()
        try:
            cur = conn.execute(sql, tuple(params))
            rows = cur.fetchall()
            cur.close()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def append_login_attempt_log(
        self,
        *,
        identifier: str,
        ip_address: Optional[str],
        user_agent: Optional[str],
        success: bool,
        failure_reason: Optional[str] = None,
    ) -> None:
        """登录事件追加写入 log 表（风控滑动窗口 + 审计回溯数据源）。"""
        self._require_db()
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO auth_login_attempt_log (
                    identifier, ip_address, user_agent, success, failure_reason
                ) VALUES (%s,%s,%s,%s,%s)
                """,
                (identifier, ip_address, user_agent, success, failure_reason),
            )
            conn.commit()
        finally:
            conn.close()

    def count_recent_login_failures(
        self,
        *,
        identifier: Optional[str] = None,
        ip_address: Optional[str] = None,
        within_seconds: int = 300,
    ) -> int:
        """滑动窗口内失败次数；identifier / ip 任一维度。"""
        self._require_db()
        where: List[str] = ["success = FALSE"]
        params: List[Any] = []
        if identifier:
            where.append("identifier = %s")
            params.append(identifier)
        if ip_address:
            where.append("ip_address = %s")
            params.append(ip_address)
        where.append(
            "occurred_at >= (NOW() - (%s::TEXT || ' seconds')::INTERVAL)::TEXT"
        )
        params.append(str(int(within_seconds)))
        conn = _get_conn()
        try:
            cur = conn.execute(
                f"SELECT COUNT(*) AS c FROM auth_login_attempt_log WHERE {' AND '.join(where)}",
                tuple(params),
            )
            row = cur.fetchone()
            cur.close()
            return int((row or {}).get("c") or 0)
        finally:
            conn.close()

