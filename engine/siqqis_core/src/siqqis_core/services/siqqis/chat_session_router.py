"""轻量 ReAct 自我管理工作台 · 会话 API（core 路由）。

路径：/api/siqqis/chat/sessions* 与 /api/siqqis/chat/approvals/{id}/decide。
只读写本地 chat.db 与既有工具注册表；系统动作仍经 chat_tools.execute_confirmed_action 审计。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from siqqis_core.services.siqqis import chat_approval_service as approvals
from siqqis_core.services.siqqis import chat_context as context
from siqqis_core.services.siqqis import chat_session_store as store

router = APIRouter(prefix="/api/siqqis/chat", tags=["siqqis-chat-sessions"])


def _valid_sid(session_id: str) -> Optional[JSONResponse]:
    if not session_id or not store.SESSION_ID_RE.match(str(session_id)):
        return JSONResponse(status_code=400, content={"ok": False, "error": "invalid_session_id"})
    return None


def _not_found(session_id: str) -> JSONResponse:
    return JSONResponse(status_code=404, content={"ok": False, "error": "session_not_found", "session_id": session_id})


@router.get("/sessions")
def list_sessions(
    status: Optional[str] = None,
    q: str = "",
    limit: int = 50,
    offset: int = 0,
):
    sessions, total = store.list_sessions(status=status, q=q, limit=limit, offset=offset)
    return {"ok": True, "schema": "siqqis.chat.sessions.v1", "sessions": sessions, "total": total,
            "usage": store.global_usage(),
            "query": {"status": status, "q": q, "limit": limit, "offset": offset}}


@router.post("/sessions")
async def create_session(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    try:
        sess = store.create_session(
            title=str(body.get("title") or "").strip() or None,
            mode=str(body.get("mode") or "assistant"),
            permission=str(body.get("permission") or "standard"),
        )
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    store.add_session_event(sess["id"], "created", {"mode": sess.get("mode"), "permission": sess.get("permission")})
    return {"ok": True, "schema": "siqqis.chat.session.v1", "session": sess}


def _detail(session: Dict[str, Any]) -> Dict[str, Any]:
    sid = session["id"]
    return {
        "ok": True,
        "schema": "siqqis.chat.session.v1",
        "session": session,
        "todos": store.list_todos(sid),
        "usage": store.session_usage(sid),
        "pending_approval": store.get_pending_approval(sid),
        "latest_run": store.get_latest_run(sid),
        "checkpoints": store.list_checkpoints(sid, limit=5),
        "events": store.list_session_events(sid, limit=50),
        "context": context.context_meta(sid, session=session),
    }


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    sess = store.get_session(session_id)
    if sess is None:
        return _not_found(session_id)
    return _detail(sess)


@router.patch("/sessions/{session_id}")
async def patch_session(session_id: str, request: Request):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id) is None:
        return _not_found(session_id)
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    before = store.get_session(session_id) or {}
    allowed = ("title", "pinned", "status", "mode", "permission")
    fields = {k: body[k] for k in allowed if k in body}
    if not fields:
        return JSONResponse(status_code=400, content={"ok": False, "error": "no_updatable_fields"})
    try:
        sess = store.update_session(session_id, **fields)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    if sess is None:
        return _not_found(session_id)
    if "title" in fields and sess.get("title") != before.get("title"):
        store.add_session_event(session_id, "title_updated", {"title": sess.get("title")})
    if "pinned" in fields and bool(sess.get("pinned")) != bool(before.get("pinned")):
        store.add_session_event(session_id, "pinned_changed", {"pinned": bool(sess.get("pinned"))})
    if "status" in fields and sess.get("status") != before.get("status"):
        store.add_session_event(session_id, "status_changed", {"from": before.get("status"), "to": sess.get("status")})
    if "mode" in fields and sess.get("mode") != before.get("mode"):
        store.add_session_event(session_id, "mode_changed", {"from": before.get("mode"), "to": sess.get("mode")})
    if "permission" in fields and sess.get("permission") != before.get("permission"):
        store.add_session_event(session_id, "permission_changed", {"from": before.get("permission"), "to": sess.get("permission")})
    return _detail(sess)


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, purge: bool = Query(default=False)):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id, include_deleted=True) is None:
        return _not_found(session_id)
    ok = store.delete_session(session_id, purge=bool(purge))
    if not ok:
        return _not_found(session_id)
    return {"ok": True, "session_id": session_id, "purged": bool(purge)}


@router.get("/sessions/{session_id}/messages")
def list_messages(
    session_id: str,
    before_id: Optional[int] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id) is None:
        return _not_found(session_id)
    rows = store.list_messages(session_id, limit=limit + 1, before_id=before_id)
    has_more = len(rows) > limit
    if has_more:
        rows = rows[1:]
    total = store.count_messages(session_id)
    return {
        "ok": True,
        "schema": "siqqis.chat.messages.v1",
        "session_id": session_id,
        "messages": rows,
        "count": len(rows),
        "total": total,
        "has_more": has_more,
        "oldest_id": rows[0]["id"] if rows else None,
        "newest_id": rows[-1]["id"] if rows else None,
    }


@router.get("/sessions/{session_id}/runs")
def list_runs(session_id: str, limit: int = Query(default=20, ge=1, le=100)):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id) is None:
        return _not_found(session_id)
    runs: List[Dict[str, Any]] = []
    for run in store.list_runs(session_id, limit=limit):
        item = dict(run)
        item["steps"] = store.list_steps(run["id"])
        runs.append(item)
    return {
        "ok": True,
        "schema": "siqqis.chat.runs.v1",
        "session_id": session_id,
        "runs": runs,
        "approvals": store.list_approvals(session_id, limit=100),
        "usage": store.session_usage(session_id),
    }


@router.get("/sessions/{session_id}/todos")
def get_todos(session_id: str):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id) is None:
        return _not_found(session_id)
    return {"ok": True, "session_id": session_id, "todos": store.list_todos(session_id)}


@router.patch("/sessions/{session_id}/todos")
async def patch_todos(session_id: str, request: Request):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id) is None:
        return _not_found(session_id)
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    if isinstance(body.get("items"), list):
        todos = store.replace_todos(session_id, body["items"], source=str(body.get("source") or "user"))
    elif body.get("id"):
        try:
            todo = store.update_todo(str(body["id"]), status=body.get("status"), text=body.get("text"))
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
        if todo is None:
            return JSONResponse(status_code=404, content={"ok": False, "error": "todo_not_found"})
        todos = store.list_todos(session_id)
    else:
        return JSONResponse(status_code=400, content={"ok": False, "error": "items_or_id_required"})
    return {"ok": True, "session_id": session_id, "todos": todos}


@router.post("/sessions/{session_id}/compact")
async def compact_session(session_id: str, request: Request):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id) is None:
        return _not_found(session_id)
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    keep = body.get("keep_recent")
    try:
        res = context.compact_session(session_id, kind="manual_compact", keep_recent=int(keep) if keep is not None else None)
    except ValueError:
        res = context.compact_session(session_id, kind="manual_compact")
    if not res.get("ok"):
        return JSONResponse(status_code=400, content=res)
    sess = store.get_session(session_id)
    return {"ok": True, "schema": "siqqis.chat.compact.v1", **res, "session": sess}


@router.post("/sessions/{session_id}/close")
async def close_session(session_id: str, request: Request):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    if store.get_session(session_id) is None:
        return _not_found(session_id)
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    res = context.closeout_session(
        session_id,
        handoff=bool(body.get("handoff")),
        archive=bool(body.get("archive")),
    )
    if not res.get("ok"):
        return JSONResponse(status_code=400, content=res)
    return {"ok": True, "schema": "siqqis.chat.closeout.v1", **res}


@router.post("/sessions/{session_id}/stop")
async def stop_session(session_id: str):
    bad = _valid_sid(session_id)
    if bad:
        return bad
    sess = store.get_session(session_id)
    if sess is None:
        return _not_found(session_id)
    stopped = store.stop_active_runs(session_id)
    if stopped:
        store.add_message(session_id, "assistant", "本轮执行已停止，已完成步骤已保留。",
                          metadata={"interrupted": True, "reason": "user_stop"})
        store.add_session_event(session_id, "stopped", {"runs": [r["id"] for r in stopped]})
    return {
        "ok": True,
        "schema": "siqqis.chat.stop.v1",
        "session_id": session_id,
        "stopped": len(stopped),
        "runs": stopped,
        "session": store.get_session(session_id),
    }


@router.post("/approvals/{approval_id}/decide")
async def decide_approval(approval_id: str, request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    decision = str(body.get("decision") or "").strip().lower()
    cur = store.get_approval(approval_id)
    if cur is None:
        return JSONResponse(status_code=404, content={"ok": False, "error": "approval_not_found"})
    if decision in ("reject", "rejected", "cancel", "取消", "拒绝"):
        try:
            out = await asyncio.wait_for(asyncio.to_thread(approvals.reject_by_id, approval_id), timeout=30)
        except asyncio.TimeoutError:
            return JSONResponse(status_code=504, content={"ok": False, "error": "approval_reject_timeout"})
        if not out.get("ok"):
            code = 404 if out.get("error") == "approval_not_found" else 409
            return JSONResponse(status_code=code, content={"ok": False, "error": str(out.get("error") or "approval_reject_failed")})
        return {
            "ok": True,
            "schema": "siqqis.chat.approval_decision.v1",
            "approval": out.get("approval"),
            "executed": False,
            "response": out.get("text") or "",
        }
    if decision not in ("approve", "approved", "confirm", "确认", "同意", "执行"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "invalid_decision"})
    try:
        out = await asyncio.wait_for(asyncio.to_thread(approvals.execute_by_id, approval_id), timeout=95)
    except asyncio.TimeoutError:
        return JSONResponse(status_code=504, content={"ok": False, "error": "approval_execution_timeout"})
    if not out.get("ok") and out.get("error") == "approval_not_found":
        return JSONResponse(status_code=404, content={"ok": False, "error": "approval_not_found"})
    if not out.get("ok") and str(out.get("error") or "").startswith("approval_not_pending"):
        return JSONResponse(status_code=409, content={"ok": False, "error": str(out.get("error"))})
    return {
        "ok": True,
        "schema": "siqqis.chat.approval_decision.v1",
        "approval": out.get("approval"),
        "executed": True,
        "action_ok": bool(out.get("ok")),
        "result": out.get("result") or {},
        "response": out.get("text") or "",
    }
