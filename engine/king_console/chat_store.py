"""硅炁对话持久化存储层（Wave 22: DWS-D1b/c/e）

提供对话 session + message 的 CRUD 操作。
后端：PostgreSQL chat schema（由 chat_db_migrate.py 创建）。
降级：PostgreSQL 不可用时静默跳过（不影响主流程）。
"""

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

_conn_cache = None


def _get_conn():
    global _conn_cache
    try:
        from utils.env_bootstrap import bootstrap
        bootstrap()
        from database.storage_bridge import _get_conn as sb_conn, _is_db
        if not _is_db():
            return None
        _conn_cache = sb_conn()
        return _conn_cache
    except Exception:
        return None


def save_message(session_id: str, role: str, content: str,
                 model: str = None, tokens_est: int = None,
                 title: str = None, template_id: str = None,
                 metadata: dict = None, source: str = "king_console",
                 agent_id: str = None) -> bool:
    """保存一条消息。如果 session 不存在则自动创建。支持 source 区分来源端。"""
    conn = _get_conn()
    if not conn:
        return False

    try:
        conn.execute(
            "INSERT INTO chat.sessions (id, title, template_id, model, message_count, updated_at, source) "
            "VALUES (%s, %s, %s, %s, 1, NOW(), %s) "
            "ON CONFLICT (id) DO UPDATE SET updated_at = NOW(), "
            "message_count = chat.sessions.message_count + 1",
            (session_id, title or session_id[:20], template_id, model, source),
        )

        conn.execute(
            "INSERT INTO chat.messages (session_id, role, content, model, tokens_est, metadata, source, agent_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (session_id, role, content, model, tokens_est,
             json.dumps(metadata) if metadata else None, source, agent_id),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug("chat_store.save_message failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def list_sessions(limit: int = 50, offset: int = 0) -> list[dict]:
    """列出最近的会话。"""
    conn = _get_conn()
    if not conn:
        return []
    try:
        r = conn.execute(
            "SELECT id, title, template_id, model, created_at, updated_at, message_count, source "
            "FROM chat.sessions ORDER BY updated_at DESC LIMIT %s OFFSET %s",
            (limit, offset),
        )
        rows = r.fetchall()
        return [dict(row) for row in rows]
    except Exception as e:
        logger.debug("chat_store.list_sessions failed: %s", e)
        return []
    finally:
        try:
            conn.close()
        except Exception:
            pass


def get_session(session_id: str) -> Optional[dict]:
    """按 ID 获取单个会话。"""
    conn = _get_conn()
    if not conn:
        return None
    try:
        r = conn.execute(
            "SELECT id, title, template_id, model, created_at, updated_at, message_count, source "
            "FROM chat.sessions WHERE id = %s LIMIT 1",
            (session_id,),
        )
        row = r.fetchone()
        return dict(row) if row else None
    except Exception as e:
        logger.debug("chat_store.get_session failed: %s", e)
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def get_session_messages(session_id: str, limit: int = 100) -> list[dict]:
    """获取某个会话的消息列表。"""
    conn = _get_conn()
    if not conn:
        return []
    try:
        r = conn.execute(
            "SELECT id, role, content, model, tokens_est, ts, source, agent_id "
            "FROM chat.messages WHERE session_id = %s ORDER BY ts ASC LIMIT %s",
            (session_id, limit),
        )
        rows = r.fetchall()
        return [dict(row) for row in rows]
    except Exception as e:
        logger.debug("chat_store.get_session_messages failed: %s", e)
        return []
    finally:
        try:
            conn.close()
        except Exception:
            pass


def get_new_messages(session_id: str, after_id: int, limit: int = 50) -> list[dict]:
    """获取某会话中 id > after_id 的新消息（用于双端实时同步轮询）。"""
    conn = _get_conn()
    if not conn:
        return []
    try:
        r = conn.execute(
            "SELECT id, role, content, model, tokens_est, ts, source, agent_id "
            "FROM chat.messages WHERE session_id = %s AND id > %s ORDER BY ts ASC LIMIT %s",
            (session_id, after_id, limit),
        )
        rows = r.fetchall()
        return [dict(row) for row in rows]
    except Exception as e:
        logger.debug("chat_store.get_new_messages failed: %s", e)
        return []
    finally:
        try:
            conn.close()
        except Exception:
            pass


def get_daily_stats(days: int = 7) -> list[dict]:
    """获取最近 N 天的对话统计。"""
    conn = _get_conn()
    if not conn:
        return []
    try:
        r = conn.execute(
            "SELECT * FROM chat.daily_stats ORDER BY day DESC LIMIT %s",
            (days,),
        )
        rows = r.fetchall()
        return [dict(row) for row in rows]
    except Exception as e:
        logger.debug("chat_store.get_daily_stats failed: %s", e)
        return []
    finally:
        try:
            conn.close()
        except Exception:
            pass


def new_session_id() -> str:
    """生成新的 session ID。"""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"chat_{ts}_{uuid.uuid4().hex[:6]}"


def get_quality_metrics(days: int = 7) -> dict:
    """对话质量指标：日均轮数、意图分布、响应时间、模型使用比。"""
    conn = _get_conn()
    if not conn:
        return {"ok": False, "message": "数据库不可用"}
    try:
        # 日均对话轮数（assistant 消息数 / 天数）
        r1 = conn.execute(
            """
            SELECT COUNT(*) AS total, COUNT(DISTINCT date_trunc('day', ts)::date) AS days
            FROM chat.messages
            WHERE role = 'assistant' AND ts >= NOW() - INTERVAL '1 day' * %s
            """,
            (days,),
        )
        row1 = r1.fetchone()
        total_msgs = row1["total"] or 0
        active_days = max(1, row1["days"] or 1)
        daily_avg = round(total_msgs / active_days, 1) if active_days else 0

        # 意图分布
        r2 = conn.execute(
            """
            SELECT metadata->>'intent' AS intent_id, COUNT(*) AS cnt
            FROM chat.messages
            WHERE role = 'assistant' AND ts >= NOW() - INTERVAL '1 day' * %s
            AND metadata IS NOT NULL AND metadata->>'intent' IS NOT NULL
            GROUP BY metadata->>'intent'
            """,
            (days,),
        )
        intent_dist = {row["intent_id"]: row["cnt"] for row in r2.fetchall() if row.get("intent_id")}

        # 响应时间（从 metadata->latency_ms）
        r3 = conn.execute(
            """
            SELECT AVG((metadata->>'latency_ms')::int) AS avg_ms
            FROM chat.messages
            WHERE role = 'assistant' AND ts >= NOW() - INTERVAL '1 day' * %s
            AND metadata IS NOT NULL AND metadata->>'latency_ms' IS NOT NULL
            AND (metadata->>'latency_ms')::int > 0
            """,
            (days,),
        )
        row3 = r3.fetchone()
        avg_latency_ms = round(row3["avg_ms"] or 0, 0)

        # 模型使用比
        r4 = conn.execute(
            """
            SELECT model, COUNT(*) AS cnt
            FROM chat.messages
            WHERE role = 'assistant' AND ts >= NOW() - INTERVAL '1 day' * %s
            AND model IS NOT NULL AND model != ''
            GROUP BY model
            """,
            (days,),
        )
        model_dist = {row["model"]: row["cnt"] for row in r4.fetchall() if row.get("model")}

        # 响应时间趋势（按天）
        r5 = conn.execute(
            """
            SELECT date_trunc('day', ts)::date AS day,
                   AVG((metadata->>'latency_ms')::int) AS avg_ms
            FROM chat.messages
            WHERE role = 'assistant' AND ts >= NOW() - INTERVAL '1 day' * %s
            AND metadata IS NOT NULL AND metadata->>'latency_ms' IS NOT NULL
            GROUP BY date_trunc('day', ts)::date
            ORDER BY day ASC
            """,
            (days,),
        )
        latency_trend = [{"day": str(r["day"]), "avg_ms": round(r["avg_ms"] or 0, 0)} for r in r5.fetchall()]

        return {
            "ok": True,
            "days": days,
            "daily_avg_messages": daily_avg,
            "total_messages": total_msgs,
            "intent_distribution": intent_dist,
            "avg_latency_ms": avg_latency_ms,
            "model_distribution": model_dist,
            "latency_trend": latency_trend,
        }
    except Exception as e:
        logger.debug("get_quality_metrics failed: %s", e)
        return {"ok": False, "message": str(e)}
    finally:
        try:
            conn.close()
        except Exception:
            pass


def get_intent_metrics_from_db(days: int = 7) -> dict:
    """从 chat.messages 统计意图分布，供 intent_classifier.get_intent_metrics。"""
    conn = _get_conn()
    if not conn:
        return {"ok": False, "message": "数据库不可用", "by_intent": {}, "total": 0}
    try:
        r = conn.execute(
            """
            SELECT metadata->>'intent' AS intent_id, COUNT(*) AS cnt
            FROM chat.messages
            WHERE role = 'assistant' AND ts >= NOW() - INTERVAL '1 day' * %s
            AND metadata IS NOT NULL AND metadata->>'intent' IS NOT NULL
            GROUP BY metadata->>'intent'
            """,
            (days,),
        )
        rows = r.fetchall()
        by_intent = {row["intent_id"]: row["cnt"] for row in rows if row.get("intent_id")}
        total = sum(by_intent.values())
        return {"ok": True, "days": days, "by_intent": by_intent, "total": total}
    except Exception as e:
        logger.debug("get_intent_metrics_from_db failed: %s", e)
        return {"ok": False, "message": str(e), "by_intent": {}, "total": 0}
    finally:
        try:
            conn.close()
        except Exception:
            pass
