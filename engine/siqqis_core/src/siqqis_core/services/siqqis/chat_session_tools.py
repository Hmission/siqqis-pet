"""轻量 ReAct 工作台 · 会话工具集（从 chat_tools.py 分离）。

只做会话读写/生命周期工具；写动作仍经 chat_approval_service 持久审批后执行。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict

from siqqis_core.services.siqqis import chat_session_store as _store


def _now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _clip(text: Any, limit: int) -> str:
    s = str(text or "")
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def tool_session_status(args: Dict[str, Any]) -> Dict[str, Any]:
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    sess = _store.get_session(sid)
    if sess is None:
        return {"ok": False, "error": "session_not_found", "session_id": sid}
    todos = _store.list_todos(sid)
    latest = _store.get_latest_run(sid)
    return {
        "ok": True,
        "generated_at": _now_utc(),
        "session": {
            "id": sess["id"], "title": sess.get("title"), "mode": sess.get("mode"),
            "permission": sess.get("permission"), "status": sess.get("status"),
            "message_count": sess.get("message_count"), "summary": sess.get("summary"),
            "updated_at": sess.get("updated_at"), "closed_at": sess.get("closed_at"),
        },
        "todos": todos,
        "usage": _store.session_usage(sid),
        "pending_approval": _store.get_pending_approval(sid),
        "latest_run": ({k: latest.get(k) for k in ("id", "status", "phase", "iterations", "tool_calls", "created_at")}
                       if isinstance(latest, dict) else None),
    }


def tool_usage_status(args: Dict[str, Any]) -> Dict[str, Any]:
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    sess = _store.get_session(sid)
    if sess is None:
        return {"ok": False, "error": "session_not_found", "session_id": sid}
    try:
        from siqqis_core.services.siqqis import chat_context

        ctx = chat_context.context_meta(sid, session=sess)
    except Exception:  # noqa: BLE001
        ctx = {}
    return {"ok": True, "generated_at": _now_utc(), "session_id": sid,
            "usage": _store.session_usage(sid), "context": ctx}


def tool_session_search(args: Dict[str, Any]) -> Dict[str, Any]:
    q = str(args.get("q") or "").strip()
    status = str(args.get("status") or "").strip() or None
    try:
        limit = max(1, min(int(args.get("limit") or 10), 30))
    except (TypeError, ValueError):
        limit = 10
    sessions, total = _store.list_sessions(status=status, q=q, limit=limit)
    items = [{
        "id": s.get("id"), "title": s.get("title"), "status": s.get("status"),
        "mode": s.get("mode"), "permission": s.get("permission"),
        "message_count": s.get("message_count"), "updated_at": s.get("updated_at"),
        "summary": _clip(s.get("summary") or "", 160),
    } for s in sessions]
    return {"ok": True, "generated_at": _now_utc(), "query": {"q": q, "status": status, "limit": limit},
            "total": total, "sessions": items}


def write_session_handoff(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import chat_context

    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    res = chat_context.closeout_session(sid, handoff=True, archive=bool(args.get("archive", False)))
    if res.get("ok"):
        res["handoff_text"] = res.get("summary") or ""
    return res


def write_session_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    if _store.get_session(sid) is None:
        return {"ok": False, "error": "session_not_found"}
    items = args.get("items")
    if not isinstance(items, list):
        return {"ok": False, "error": "items_required"}
    todos = _store.replace_todos(sid, items, source="assistant")
    return {"ok": True, "session_id": sid, "todos": todos}


def write_session_compact(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import chat_context

    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    keep = args.get("keep_recent")
    try:
        keep_val = int(keep) if keep is not None else None
    except (TypeError, ValueError):
        keep_val = None
    return chat_context.compact_session(sid, kind="manual_compact", keep_recent=keep_val)


def write_session_close(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import chat_context

    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    return chat_context.closeout_session(
        sid,
        handoff=bool(args.get("handoff")),
        archive=bool(args.get("archive")),
    )


def write_session_rename(args: Dict[str, Any]) -> Dict[str, Any]:
    sid = str(args.get("session_id") or "").strip()
    title = str(args.get("title") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    if not title:
        return {"ok": False, "error": "title_required"}
    sess = _store.update_session(sid, title=title)
    if sess is None:
        return {"ok": False, "error": "session_not_found"}
    return {"ok": True, "session": sess}


def write_session_archive(args: Dict[str, Any]) -> Dict[str, Any]:
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    target = "archived" if bool(args.get("archived", True)) else "active"
    sess = _store.update_session(sid, status=target)
    if sess is None:
        return {"ok": False, "error": "session_not_found"}
    return {"ok": True, "session": sess}


READ_HANDLERS = {
    "session_status": (tool_session_status, "读取当前会话摘要、待办、用量、待确认审批与最近运行。"),
    "session_search": (tool_session_search, "搜索历史会话（关键词匹配标题/摘要/消息内容）。"),
    "usage_status": (tool_usage_status, "读取当前会话的 token/耗时用量与上下文压力。"),
}

WRITE_HANDLERS = {
    "session_plan": (write_session_plan, "更新当前会话的计划待办列表（items）。"),
    "session_handoff": (write_session_handoff, "生成当前会话的交接摘要（可同步落检查点）。"),
    "session_compact": (write_session_compact, "整理当前会话上下文（摘要 + 检查点）。"),
    "session_close": (write_session_close, "收口当前会话（摘要/记忆候选/交接摘要）。"),
    "session_rename": (write_session_rename, "重命名当前会话。"),
    "session_archive": (write_session_archive, "归档或恢复当前会话。"),
}

READ_PARAMS = {
    "session_status": {"type": "object", "properties": {"session_id": {"type": "string"}}},
    "session_search": {
        "type": "object",
        "properties": {
            "q": {"type": "string"},
            "status": {"type": "string", "enum": ["active", "archived"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30},
        },
    },
    "usage_status": {"type": "object", "properties": {"session_id": {"type": "string"}}},
}

WRITE_PARAMS = {
    "session_plan": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "items": {"type": "array", "items": {"type": "object"}}},
        "required": ["items"],
    },
    "session_handoff": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "archive": {"type": "boolean"}},
    },
    "session_compact": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "keep_recent": {"type": "integer", "minimum": 0, "maximum": 60}},
    },
    "session_close": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "handoff": {"type": "boolean"}, "archive": {"type": "boolean"}},
    },
    "session_rename": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "title": {"type": "string"}},
        "required": ["title"],
    },
    "session_archive": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "archived": {"type": "boolean"}},
    },
}

TOOL_LABELS = {
    "session_status": "会话状态",
    "session_search": "搜索会话",
    "usage_status": "会话用量",
    "session_plan": "更新会话待办",
    "session_handoff": "生成交接摘要",
    "session_compact": "整理上下文",
    "session_close": "收口会话",
    "session_rename": "重命名会话",
    "session_archive": "归档会话",
}

SUMMARY_TOOLS = frozenset(READ_HANDLERS) | frozenset(WRITE_HANDLERS)


def action_summary(tool: str, args: Dict[str, Any]) -> str:
    a = args if isinstance(args, dict) else {}
    if tool == "session_plan":
        items = a.get("items") if isinstance(a.get("items"), list) else []
        return f"更新会话待办（{len(items)} 项）"
    if tool == "session_handoff":
        return "生成当前会话交接摘要" + ("并归档" if a.get("archive") else "")
    if tool == "session_compact":
        return "整理当前会话上下文"
    if tool == "session_close":
        return "收口当前会话" + ("并生成交接摘要" if a.get("handoff") else "")
    if tool == "session_rename":
        return f"重命名当前会话为：{_clip(a.get('title') or '', 30)}"
    if tool == "session_archive":
        return "归档当前会话" if a.get("archived", True) else "恢复当前会话"
    return TOOL_LABELS.get(tool, tool)
