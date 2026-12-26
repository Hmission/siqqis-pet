"""Return hook: 写入 gov.chain_logs + gov.routing_events（Wave 20 GOV-DB-4）。

每次 return 时双写：JSONL 文件（已有）+ PostgreSQL gov 表。
Token 开销: 0（纯 DB 写入）。
"""

import json


def gov_db_write_hook(ctx: dict) -> dict | None:
    """将 return 事件写入 gov.chain_logs 和 gov.routing_events。"""
    try:
        from utils.env_bootstrap import bootstrap

        bootstrap()
        from database.storage_bridge import _get_conn, _is_db

        if not _is_db():
            return None

        conn = _get_conn()
        try:
            trace_id = ctx.get("trace_id", "unknown")
            agent_id = ctx.get("agent_id", "unknown")
            agent_name = ctx.get("state", {}).get("agent_name")
            status = ctx.get("status", "success")
            duration = ctx.get("duration")
            trace = ctx.get("trace") or {}

            conn.execute(
                "INSERT INTO gov.chain_logs (trace_id, agent_id, agent_name, phase, findings, decisions, errors, confidence, duration_s) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    trace_id,
                    agent_id,
                    agent_name,
                    trace.get("phase"),
                    json.dumps(trace.get("findings")) if trace.get("findings") else None,
                    json.dumps(trace.get("decisions")) if trace.get("decisions") else None,
                    json.dumps(trace.get("errors")) if trace.get("errors") else None,
                    trace.get("confidence"),
                    duration,
                ),
            )

            conn.execute(
                "INSERT INTO gov.routing_events (trace_id, agent_id, agent_name, action, status, duration_s, execution_trace) "
                "VALUES (%s, %s, %s, 'return', %s, %s, %s)",
                (trace_id, agent_id, agent_name, status, duration, json.dumps(trace) if trace else None),
            )

            conn.commit()
            return {"gov_db_written": True, "tables": ["chain_logs", "routing_events"]}
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return None
        finally:
            try:
                conn.close()
            except Exception:
                pass

    except Exception:
        return None
