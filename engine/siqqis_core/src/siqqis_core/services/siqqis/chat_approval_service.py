"""轻量 ReAct 工作台 · 持久审批统一服务（SQLite 单源）。

唯一审批入口：chat_react（stream）与 chat_session_router（HTTP decide）都调用本模块。
内存 pending 台账已移除；审批状态、执行、步骤、run 收尾、assistant 消息、审计统一在此完成。
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from siqqis_core.services.siqqis import chat_session_store as store
from siqqis_core.services.siqqis import chat_tools as tools


def _action_reply(pending: Dict[str, Any], result: Dict[str, Any]) -> str:
    try:
        from siqqis_core.api import llm_router

        return llm_router._action_reply(tools, pending, result)
    except Exception:  # noqa: BLE001
        summary = str(pending.get("summary") or tools.action_summary(str(pending.get("tool") or ""), pending.get("args") or {}))
        if result.get("ok"):
            detail = str(result.get("message") or "").strip()
            return f"已执行：{summary}。" + (f"\n结果：{detail}" if detail else "")
        return f"执行失败：{summary}。原因：{result.get('error') or result.get('message') or '未知错误'}"


def stage(session_id: str, run_id: Optional[str], tool: str, args: Optional[Dict[str, Any]] = None, *, risk: str = "medium") -> Dict[str, Any]:
    clean = tools._clean_args(tool, args or {})
    return store.create_approval(
        session_id,
        run_id,
        tool,
        clean,
        tools.action_summary(tool, clean),
        risk=risk,
    )


def reject_pending(pending: Dict[str, Any], *, started_at: Optional[float] = None) -> Dict[str, Any]:
    aid = str(pending.get("id") or "")
    sid = str(pending.get("session_id") or "")
    tool_name = str(pending.get("tool") or "")
    args = pending.get("args") if isinstance(pending.get("args"), dict) else {}
    run_id = pending.get("run_id")
    try:
        row = store.decide_approval(aid, "reject")
    except store.ApprovalStateError as exc:
        return {"ok": False, "error": str(exc), "text": f"无法取消：{exc}", "approval": store.get_approval(aid)}
    if run_id:
        store.add_step(run_id, sid, "approval", tool=tool_name, args=args, result={"decision": "rejected"})
        dur = int((time.time() - float(started_at or time.time())) * 1000)
        store.update_run(run_id, status="interrupted", duration_ms=max(0, dur))
    text = f"已取消：{pending.get('summary') or tools.action_summary(tool_name, args)}。"
    store.add_message(sid, "assistant", text, metadata={"approval_id": aid, "decision": "rejected"})
    return {"ok": True, "status": "rejected", "approval": row, "text": text}


def execute_pending(pending: Dict[str, Any], *, started_at: Optional[float] = None) -> Dict[str, Any]:
    """批准并执行一个 pending 审批；调用方负责流式事件发射。"""
    aid = str(pending.get("id") or "")
    sid = str(pending.get("session_id") or "")
    tool_name = str(pending.get("tool") or "")
    args = pending.get("args") if isinstance(pending.get("args"), dict) else {}
    run_id = pending.get("run_id")
    summary = str(pending.get("summary") or tools.action_summary(tool_name, args))
    try:
        store.decide_approval(aid, "approve")
    except store.ApprovalStateError as exc:
        text = f"无法执行：待确认操作已失效（{exc}）。"
        if sid and store.get_session(sid) is not None:
            store.add_message(sid, "assistant", text, metadata={"approval_id": aid, "error": str(exc)})
        return {"ok": False, "error": str(exc), "text": text, "approval": store.get_approval(aid), "result": {"ok": False, "error": str(exc)}}
    if run_id:
        store.add_step(run_id, sid, "approval", tool=tool_name, args=args, result={"decision": "approved"})
    exec_pending = {"session_id": sid, "tool": tool_name, "args": args, "summary": summary}
    try:
        result = tools.execute_confirmed_action(exec_pending)
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    ok = bool(result.get("ok"))
    store.finish_approval(aid, ok, result)
    if run_id:
        store.add_step(run_id, sid, "tool_call", tool=tool_name, args=args, result=result)
        store.add_step(run_id, sid, "tool_result", tool=tool_name, args=args, result=result)
        run = store.get_run(run_id) or {}
        dur = int((time.time() - float(started_at or time.time())) * 1000)
        store.update_run(
            run_id,
            status="completed" if ok else "failed",
            approval_count=int(run.get("approval_count") or 0) + 1,
            tool_calls=int(run.get("tool_calls") or 0) + 1,
            duration_ms=max(0, dur),
        )
    text = _action_reply(exec_pending, result)
    if sid and store.get_session(sid) is not None:
        store.add_message(sid, "assistant", text, metadata={"tool": tool_name, "approval_id": aid, "ok": ok})
    return {
        "ok": ok,
        "result": result,
        "approval": store.get_approval(aid),
        "text": text,
        "tool": tool_name,
        "args": args,
    }


def execute_by_id(approval_id: str, *, started_at: Optional[float] = None) -> Dict[str, Any]:
    cur = store.get_approval(approval_id)
    if cur is None:
        return {"ok": False, "error": "approval_not_found", "result": {"ok": False, "error": "approval_not_found"}, "approval": None, "text": "审批不存在。"}
    if cur.get("status") != "pending":
        return {"ok": False, "error": f"approval_not_pending:{cur.get('status')}", "result": {"ok": False, "error": "approval_not_pending"},
                "approval": cur, "text": "待确认操作已失效。"}
    return execute_pending(cur, started_at=started_at)


def reject_by_id(approval_id: str, *, started_at: Optional[float] = None) -> Dict[str, Any]:
    cur = store.get_approval(approval_id)
    if cur is None:
        return {"ok": False, "error": "approval_not_found", "approval": None, "text": "审批不存在。"}
    if cur.get("status") != "pending":
        return {"ok": False, "error": f"approval_not_pending:{cur.get('status')}", "approval": cur, "text": "待确认操作已失效。"}
    return reject_pending(cur, started_at=started_at)


def expire_pending(session_id: str) -> Optional[Dict[str, Any]]:
    pending = store.get_pending_approval(session_id)
    if pending is None:
        return None
    try:
        store.decide_approval(pending["id"], "reject")
    except store.ApprovalStateError:
        pass
    return pending
