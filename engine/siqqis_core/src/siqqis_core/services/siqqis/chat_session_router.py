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

from siqqis_core.services.siqqis import chat_context as context
from siqqis_core.services.siqqis import chat_session_store as store
from siqqis_core.services.siqqis import chat_tools as tools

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
    allowed = ("title", "pinned", "status", "mode", "permission", "goal", "plan")
    fields = {k: body[k] for k in allowed if k in body}
    if not fields:
        return JSONResponse(status_code=400, content={"ok": False, "error": "no_updatable_fields"})
    try:
        sess = store.update_session(session_id, **fields)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    if sess is None:
        return _not_found(session_id)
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
            row = store.decide_approval(approval_id, "reject")
        except store.ApprovalStateError as exc:
            return JSONResponse(status_code=409, content={"ok": False, "error": str(exc)})
        try:
            tools.pop_pending(row.get("session_id") or "")
        except Exception:  # noqa: BLE001
            pass
        if row.get("run_id"):
            try:
                store.update_run(row["run_id"], status="interrupted")
            except Exception:  # noqa: BLE001
                pass
        return {"ok": True, "schema": "siqqis.chat.approval_decision.v1", "approval": row, "executed": False}
    if decision not in ("approve", "approved", "confirm", "确认", "同意", "执行"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "invalid_decision"})
    try:
        row = store.decide_approval(approval_id, "approve")
    except store.ApprovalStateError as exc:
        return JSONResponse(status_code=409, content={"ok": False, "error": str(exc)})
    sid = row.get("session_id") or ""
    pending = {
        "session_id": sid,
        "tool": row.get("tool") or "",
        "args": row.get("args") if isinstance(row.get("args"), dict) else {},
        "summary": row.get("summary") or "",
    }
    started = time.time()
    try:
        result = await asyncio.wait_for(asyncio.to_thread(tools.execute_confirmed_action, pending), timeout=90)
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    ok = bool(result.get("ok"))
    store.finish_approval(approval_id, ok, result)
    try:
        tools.pop_pending(sid)
    except Exception:  # noqa: BLE001
        pass
    from siqqis_core.api import llm_router

    text = llm_router._action_reply(tools, pending, result)
    if row.get("run_id"):
        store.add_step(row["run_id"], sid, "tool_call", tool=pending["tool"], args=pending["args"], result=result)
        run = store.get_run(row["run_id"]) or {}
        store.update_run(
            row["run_id"],
            status="completed" if ok else "failed",
            approval_count=int(run.get("approval_count") or 0) + 1,
            tool_calls=int(run.get("tool_calls") or 0) + 1,
            duration_ms=max(0, int((time.time() - started) * 1000)),
        )
    if sid and store.get_session(sid) is not None:
        store.add_message(sid, "assistant", text, metadata={"approval_id": approval_id, "ok": ok, "tool": pending["tool"]})
    return {
        "ok": True,
        "schema": "siqqis.chat.approval_decision.v1",
        "approval": store.get_approval(approval_id),
        "executed": True,
        "result": result,
        "response": text,
    }
