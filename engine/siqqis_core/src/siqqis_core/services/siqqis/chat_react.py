"""轻量 ReAct 自我管理工作台 · 会话执行引擎。

由 llm_router 的 /api/llm/ask 与 /api/llm/think-stream 调用；所有事件经 SSE 输出：
meta / session / thinking / tool_call / tool_result / approval / context / response / done / error。

边界：
- 写动作只入 chat_approvals（SQLite 单源，经 chat_approval_service）；确认后才执行并写审计。
- 只读工具与确定性意图沿用 chat_tools；模型原生 tools 循环最多 8 轮/每轮 6 工具。
- 单轮总超时/客户端取消统一收尾：超时 → waiting_continue/检查点；取消 → interrupted。
- 会话运行/步骤/用量/摘要全部落 chat.db；不执行任意 shell/文件读写/网络请求。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from siqqis_core.services.siqqis import chat_approval_service as approvals
from siqqis_core.services.siqqis import chat_context as context
from siqqis_core.services.siqqis import chat_session_store as store
from siqqis_core.services.siqqis import chat_tools as tools

MAX_ITERATIONS = int(os.environ.get("SIQQIS_CHAT_MAX_ITERATIONS", "8") or 8)
MAX_TOOL_CALLS_PER_TURN = int(os.environ.get("SIQQIS_CHAT_MAX_TOOL_CALLS", "6") or 6)
DEFAULT_TOTAL_TIMEOUT_S = 120.0
TOOL_TIMEOUT_S = 25.0
WRITE_TIMEOUT_S = 90.0

MODE_PROMPTS = {
    "assistant": "",
    "governance": "当前会话模式：治理专员。优先关注治理评分、异常项、防壁态势、演化建议与待办；先读数据再给可执行步骤，写动作仍需确认。",
    "readonly": "当前会话模式：只读顾问。只做查询与分析，不执行任何写操作；如用户要求修改，说明当前为只读模式。",
    "patrol": "当前会话模式：巡检分析。按系统状态、治理、防壁、连仓、记忆/知识、待办顺序收集证据，再给出结论与建议。",
}

_CONTINUE_WORDS = {"继续", "继续执行", "接着来", "继续吧", "continue", "goon"}

_RECOVERED_PATHS: set[str] = set()


def _llm():
    from siqqis_core.api import llm_router

    return llm_router


def _total_timeout() -> float:
    raw = os.environ.get("SIQQIS_CHAT_TURN_TIMEOUT_S")
    try:
        val = float(raw) if raw is not None and str(raw).strip() != "" else DEFAULT_TOTAL_TIMEOUT_S
    except (TypeError, ValueError):
        val = DEFAULT_TOTAL_TIMEOUT_S
    return max(0.05, val)


def _remaining(started_at: float) -> float:
    return max(0.05, _total_timeout() - (time.time() - started_at))


def _ensure_recovered() -> None:
    try:
        key = str(store.db_path().resolve())
    except OSError:
        key = str(store.db_path())
    if key in _RECOVERED_PATHS:
        return
    _RECOVERED_PATHS.add(key)
    try:
        store.recover_interrupted_runs()
    except Exception:  # noqa: BLE001
        pass


def _bare(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", str(text or "").strip()).lower()


def _is_continue(text: str) -> bool:
    raw = _bare(text)
    return raw in {_bare(w) for w in _CONTINUE_WORDS} or raw in {"继续上次", "继续任务"}


def _clip(text: Any, limit: int) -> str:
    s = str(text or "")
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def _estimate_usage(messages: List[Dict[str, Any]], output: str) -> Dict[str, Any]:
    inp = context.estimate_messages_tokens(messages)
    out = context.estimate_tokens(output)
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out, "cache_tokens": 0, "estimated": True}


def _merge_usage(acc: Dict[str, Any], usage: Optional[Dict[str, Any]], messages: List[Dict[str, Any]], output: str = "") -> Dict[str, Any]:
    if isinstance(usage, dict) and (usage.get("input_tokens") or usage.get("output_tokens") or usage.get("total_tokens")):
        acc["input_tokens"] = int(acc.get("input_tokens") or 0) + int(usage.get("input_tokens") or 0)
        acc["output_tokens"] = int(acc.get("output_tokens") or 0) + int(usage.get("output_tokens") or 0)
        acc["cache_tokens"] = int(acc.get("cache_tokens") or 0) + int(usage.get("cache_tokens") or 0)
        acc["total_tokens"] = int(acc.get("total_tokens") or 0) + int(
            usage.get("total_tokens") or int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
        )
        acc["estimated"] = bool(acc.get("estimated", False) or usage.get("estimated"))
        return acc
    if not acc.get("input_tokens") and not acc.get("output_tokens") and not acc.get("total_tokens"):
        acc.update(_estimate_usage(messages, output))
    return acc


async def _exec_tool_async(name: str, args: Dict[str, Any], runtime_state: Optional[Dict[str, Any]], *, timeout_s: float = TOOL_TIMEOUT_S) -> Dict[str, Any]:
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(tools.execute_tool, name, args, runtime_state=runtime_state),
            timeout=timeout_s,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _resolve_session(sid_in: str) -> Tuple[Dict[str, Any], bool]:
    sid = str(sid_in or "").strip()
    if sid:
        existing = store.get_session(sid)
        if existing is not None:
            return existing, False
        if not store.SESSION_ID_RE.match(sid):
            raise ValueError("invalid_session_id")
        created = store.create_session(sid)
        store.add_session_event(created["id"], "created", {"mode": created.get("mode"), "permission": created.get("permission")})
        return created, True
    created = store.create_session()
    store.add_session_event(created["id"], "created", {"mode": created.get("mode"), "permission": created.get("permission")})
    return created, True


def _meta_event(session: Dict[str, Any], cfg: Dict[str, Any], *, run_id: Optional[str] = None, memory_used: int = 0) -> Dict[str, Any]:
    info = context.context_meta(session["id"], session=session)
    ev: Dict[str, Any] = {
        "type": "meta",
        "session_id": session["id"],
        "model": cfg["model"],
        "intent": "core_llm_ask",
        "memory_used": int(memory_used or 0),
        "tools_enabled": True,
        "session_title": session.get("title") or store.DEFAULT_TITLE,
        "mode": session.get("mode") or "assistant",
        "permission": session.get("permission") or "standard",
        "context_tokens_est": info["tokens"],
        "context_budget": info["budget"],
        "context_percent": info["percent"],
    }
    if run_id:
        ev["run_id"] = run_id
    return ev


def _done_event(
    session_id: str,
    cfg: Dict[str, Any],
    text: str,
    *,
    run_id: Optional[str] = None,
    phase: str = "done",
    tool_calls: int = 0,
    iterations: int = 1,
    tool_fire: bool = False,
    approval_id: Optional[str] = None,
    needs_confirmation: bool = False,
    needs_continue: bool = False,
    usage: Optional[Dict[str, Any]] = None,
    duration_ms: int = 0,
) -> Dict[str, Any]:
    ev: Dict[str, Any] = {
        "type": "done",
        "ok": True,
        "session_id": session_id,
        "response": text,
        "phase": phase,
        "model": cfg["model"],
        "tool_calls": int(tool_calls),
        "iterations": int(iterations),
        "tool_fire": bool(tool_fire),
        "duration_ms": int(duration_ms),
    }
    if run_id:
        ev["run_id"] = run_id
    if approval_id:
        ev["approval_id"] = approval_id
    if needs_confirmation:
        ev["needs_confirmation"] = True
    if needs_continue:
        ev["needs_continue"] = True
    if isinstance(usage, dict) and usage:
        ev["usage"] = usage
    try:
        info = context.context_meta(session_id)
        ev["context_percent"] = info["percent"]
    except Exception:  # noqa: BLE001
        pass
    return ev


def _system_context(runtime_state: Optional[Dict[str, Any]]) -> str:
    try:
        return tools.build_system_context(runtime_state)
    except Exception:  # noqa: BLE001
        return ""


def _inline_tool_block(tool_results: List[Tuple[str, Dict[str, Any]]]) -> str:
    blocks = [
        f"【工具 {tname} 实时结果】\n{tools.tool_result_text(res, 5000)}"
        for tname, res in tool_results
    ]
    return (
        "以下是刚读取的实时工具结果；请基于这些数据回答用户，数据缺失处直说未知，不要编造。"
        "用自然中文向用户说明要点与建议，不要出现字段名/英文枚举/内部路径/代码标识。\n"
        + "\n\n".join(blocks)[:10000]
    )


def _with_session_arg(name: str, args: Dict[str, Any], sid: str) -> Dict[str, Any]:
    if name.startswith("session_") or name == "usage_status":
        if "session_id" not in args or not args.get("session_id"):
            return {**args, "session_id": sid}
    return args


def _mark_interrupted(state: Dict[str, Any]) -> None:
    if state.get("finished"):
        return
    run_id = state.get("run_id")
    if not run_id:
        return
    try:
        run = store.get_run(run_id)
        if not run or run.get("status") != "running":
            return
        dur = max(0, int((time.time() - float(state.get("started_at") or time.time())) * 1000))
        store.update_run(run_id, status="interrupted", duration_ms=dur, checkpoint={"reason": "cancelled"})
        sid = state.get("session_id") or run.get("session_id")
        if sid and store.get_session(sid) is not None:
            store.add_message(sid, "assistant", "本轮执行已停止，已完成步骤已保留。", metadata={"interrupted": True})
    except Exception:  # noqa: BLE001
        pass
    finally:
        state["finished"] = True


async def _finish_timeout(
    session_id: str,
    run_id: str,
    cfg: Dict[str, Any],
    started_at: float,
    usage_acc: Dict[str, Any],
    iterations: int,
    tool_call_count: int,
) -> AsyncIterator[Dict[str, Any]]:
    text = f"本轮执行超过 {_total_timeout():g} 秒，已完成的工作已保留。点击「继续」接着推进。"
    store.add_message(session_id, "assistant", text, model=cfg.get("model"), metadata={"needs_continue": True, "reason": "total_timeout"})
    dur = int((time.time() - started_at) * 1000)
    store.update_run(
        run_id,
        status="waiting_continue",
        iterations=iterations,
        tool_calls=tool_call_count,
        usage=usage_acc,
        checkpoint={"reason": "total_timeout", "timeout_s": _total_timeout(), "iteration": iterations},
        duration_ms=dur,
    )
    yield {"type": "response", "content": text, "session_id": session_id}
    yield _done_event(session_id, cfg, text, run_id=run_id, tool_calls=tool_call_count, iterations=iterations,
                      tool_fire=tool_call_count > 0, needs_continue=True, usage=usage_acc, duration_ms=dur)


async def _execute_pending_approval(session: Dict[str, Any], pending: Dict[str, Any], cfg: Dict[str, Any], run_meta: Dict[str, Any]) -> AsyncIterator[Dict[str, Any]]:
    sid = session["id"]
    aid = pending["id"]
    run_id = pending.get("run_id")
    tool_name = str(pending.get("tool") or "")
    args = pending.get("args") if isinstance(pending.get("args"), dict) else {}
    yield {"type": "tool_call", "tool": tool_name, "args": args, "session_id": sid, **({"run_id": run_id} if run_id else {})}
    try:
        out = await asyncio.wait_for(
            asyncio.to_thread(approvals.execute_pending, pending, started_at=run_meta.get("started_at")),
            timeout=WRITE_TIMEOUT_S,
        )
    except Exception as exc:  # noqa: BLE001
        out = {"ok": False, "result": {"ok": False, "error": f"{type(exc).__name__}: {exc}"},
               "text": f"执行失败：{pending.get('summary') or tool_name}。原因：{type(exc).__name__}", "approval": store.get_approval(aid)}
    result = out.get("result") if isinstance(out.get("result"), dict) else {}
    ok = bool(out.get("ok"))
    yield {
        "type": "tool_result", "tool": tool_name, "ok": ok,
        "result": tools.tool_result_text(result, 2000),
        **({"error": result.get("error") or result.get("message")} if not ok and (result.get("error") or result.get("message")) else {}),
        "session_id": sid,
    }
    text = str(out.get("text") or "")
    yield {"type": "response", "content": text, "session_id": sid}
    dur = int((time.time() - float(run_meta.get("started_at") or time.time())) * 1000)
    yield _done_event(sid, cfg, text, run_id=run_id, tool_calls=1, iterations=1, tool_fire=True,
                      usage=run_meta.get("usage"), duration_ms=dur)


async def _cancel_pending(session: Dict[str, Any], pending: Dict[str, Any], cfg: Dict[str, Any], run_meta: Dict[str, Any]) -> AsyncIterator[Dict[str, Any]]:
    sid = session["id"]
    try:
        out = await asyncio.to_thread(approvals.reject_pending, pending, started_at=run_meta.get("started_at"))
    except Exception as exc:  # noqa: BLE001
        out = {"ok": False, "error": str(exc), "text": f"取消失败：{exc}"}
    text = str(out.get("text") or "已取消。")
    yield {"type": "response", "content": text, "session_id": sid}
    yield _done_event(sid, cfg, text, run_id=pending.get("run_id"))


async def _conversation_events_impl(
    cfg: Dict[str, Any],
    question: str,
    history: Any,
    sid_in: str,
    runtime_state: Optional[Dict[str, Any]] = None,
    *,
    state: Optional[Dict[str, Any]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    llm = _llm()
    _ensure_recovered()
    try:
        session, _created = _resolve_session(sid_in)
    except ValueError as exc:
        yield {"type": "error", "message": f"invalid_session_id: {exc}"}
        return
    sid = session["id"]
    if state is not None:
        state["session_id"] = sid
    mem = llm._memory_context(question)
    pending = store.get_pending_approval(sid)
    started_at = time.time()
    run_meta: Dict[str, Any] = {"started_at": started_at, "usage": {}}

    # 1) 待确认动作：确认 / 取消 / 过期
    if pending and tools.is_cancel(question):
        yield _meta_event(session, cfg, run_id=pending.get("run_id"), memory_used=len(mem.get("ids") or []))
        async for ev in _cancel_pending(session, pending, cfg, run_meta):
            yield ev
        return
    if pending and tools.is_confirmation(question):
        yield _meta_event(session, cfg, run_id=pending.get("run_id"), memory_used=len(mem.get("ids") or []))
        async for ev in _execute_pending_approval(session, pending, cfg, run_meta):
            yield ev
        return
    if pending:
        approvals.expire_pending(sid)

    # 2) 继续未完成的 run
    resume_hint = ""
    latest_run = store.get_latest_run(sid)
    if _is_continue(question) and latest_run and latest_run.get("status") == "waiting_continue":
        resume_hint = "继续上次未完成的任务；不要重复已完成的步骤，直接接着做。"
        try:
            store.update_run(latest_run["id"], status="continued")
        except Exception:  # noqa: BLE001
            pass

    # 3) 上下文压缩检查（在写 user 消息前）
    prior_messages = store.list_messages(sid, limit=60)
    compact_info = context.maybe_auto_compact(sid)
    compacted_event = None
    if compact_info.get("compacted"):
        compacted_event = {
            "type": "context",
            "event": "compacted",
            "session_id": sid,
            "tokens_before": compact_info.get("tokens_before"),
            "tokens_after": compact_info.get("tokens_after"),
            "checkpoint_id": compact_info.get("checkpoint_id"),
            "percent": compact_info.get("percent"),
        }
        session = store.get_session(sid) or session
        prior_messages = store.list_messages(sid, limit=context.KEEP_RECENT_MESSAGES)

    # 4) 正常消息：创建 run + 落 user 消息
    try:
        run = store.create_run(sid, phase="recon", status="running", model=cfg.get("model"))
    except store.SessionBusy:
        yield {"type": "error", "message": "session_busy: 当前会话正在执行，请稍候或停止后再试"}
        return
    run_id = run["id"]
    if state is not None:
        state["run_id"] = run_id
    user_msg = store.add_message(sid, "user", question, model=cfg.get("model"))
    store.update_run(run_id, user_message_id=user_msg["id"])
    title_update = store.set_title_if_auto(sid, question)
    if title_update:
        store.add_session_event(sid, "title_updated", {"title": title_update["title"]})
    session = store.get_session(sid) or session
    yield _meta_event(session, cfg, run_id=run_id, memory_used=len(mem.get("ids") or []))
    if title_update:
        yield {"type": "session", "event": "title_updated", "session_id": sid, "title": title_update["title"]}
    if compacted_event:
        yield compacted_event

    # 5) 确定性写动作 → 持久审批（绝不直接执行）
    action = tools.detect_action(question)
    if action:
        tool_name = str(action.get("tool") or "")
        raw_action_args = action.get("args") if isinstance(action.get("args"), dict) else {}
        raw_action_args = _with_session_arg(tool_name, raw_action_args, sid)
        args = tools._clean_args(tool_name, raw_action_args)
        if session.get("permission") == "readonly":
            text = "当前会话为只读模式，不能执行写操作。请在会话顶部把权限切到「标准」后再试。"
            store.add_message(sid, "assistant", text, model=cfg.get("model"))
            dur = int((time.time() - started_at) * 1000)
            store.update_run(run_id, status="completed", iterations=1, duration_ms=dur)
            yield {"type": "response", "content": text, "session_id": sid}
            yield _done_event(sid, cfg, text, run_id=run_id, duration_ms=dur)
            return
        approval = approvals.stage(sid, run_id, tool_name, args)
        store.add_step(run_id, sid, "tool_call", tool=tool_name, args=args, result={"pending": True, "approval_id": approval["id"]})
        store.add_step(run_id, sid, "approval", tool=tool_name, args=args, result={"status": "pending", "approval_id": approval["id"]})
        text = tools.pending_confirmation_text({"tool": tool_name, "args": args, "summary": approval.get("summary")})
        store.add_message(sid, "assistant", text, model=cfg.get("model"), metadata={"approval_id": approval["id"], "pending": True})
        dur = int((time.time() - started_at) * 1000)
        store.update_run(run_id, status="waiting_approval", iterations=1, tool_calls=1, approval_count=1, duration_ms=dur)
        yield {"type": "tool_call", "tool": tool_name, "args": args, "pending": True, "approval_id": approval["id"], "session_id": sid}
        yield {"type": "approval", "approval_id": approval["id"], "session_id": sid, "run_id": run_id,
               "tool": tool_name, "summary": approval.get("summary"), "risk": approval.get("risk"), "expires_at": approval.get("expires_at")}
        yield {"type": "response", "content": text, "session_id": sid}
        yield _done_event(sid, cfg, text, run_id=run_id, phase="recon", tool_calls=1, iterations=1,
                          approval_id=approval["id"], needs_confirmation=True, duration_ms=dur)
        return

    # 6) 确定性只读工具
    tool_results: List[Tuple[str, Dict[str, Any]]] = []
    for item in tools.detect_read_tools(question):
        tname = str(item.get("tool") or "")
        targs = item.get("args") if isinstance(item.get("args"), dict) else {}
        targs = _with_session_arg(tname, targs, sid)
        yield {"type": "tool_call", "tool": tname, "args": targs, "session_id": sid}
        res = await _exec_tool_async(tname, targs, runtime_state, timeout_s=min(TOOL_TIMEOUT_S, _remaining(started_at)))
        ok = bool(res.get("ok"))
        store.add_step(run_id, sid, "tool_call", tool=tname, args=targs, result=res)
        store.add_step(run_id, sid, "tool_result", tool=tname, args=targs, result=res)
        yield {
            "type": "tool_result", "tool": tname, "ok": ok, "result": tools.tool_result_text(res, 2000),
            **({"error": res.get("error")} if not ok and res.get("error") else {}), "session_id": sid,
        }
        tool_results.append((tname, res))

    # 7) 构造上下文消息
    system_context = await asyncio.to_thread(_system_context, runtime_state)
    mode_prompt = MODE_PROMPTS.get(str(session.get("mode") or "assistant"), "")
    if resume_hint:
        mode_prompt = (mode_prompt + "\n" + resume_hint).strip()
    messages = context.build_context_messages(
        llm.SYSTEM_PROMPT,
        session,
        prior_messages,
        question,
        memory_context=mem.get("text") or "",
        system_context=system_context,
        mode_prompt=mode_prompt,
        fallback_history=history,
    )
    tool_call_count = len(tool_results)
    iterations = 1
    usage_acc: Dict[str, Any] = {}

    if tool_results:
        messages.append({"role": "system", "content": _inline_tool_block(tool_results)})
        try:
            text = await asyncio.wait_for(llm._chat_once(cfg, messages), timeout=_remaining(started_at))
            if not text:
                raise RuntimeError("empty_response")
        except Exception:  # noqa: BLE001
            text = tools.fallback_answer(tool_results)
        usage_acc = _merge_usage(usage_acc, None, messages, text)
        dur = int((time.time() - started_at) * 1000)
        store.update_run(
            run_id, status="completed", iterations=1, tool_calls=tool_call_count,
            assistant_message_id=store.add_message(sid, "assistant", text, model=cfg.get("model"))["id"],
            usage=usage_acc, duration_ms=dur,
        )
        yield {"type": "response", "content": text, "session_id": sid}
        yield _done_event(sid, cfg, text, run_id=run_id, tool_calls=tool_call_count, iterations=1,
                          tool_fire=True, usage=usage_acc, duration_ms=dur)
        return

    # 8) 模型原生工具循环
    text = ""
    if llm._native_tools_enabled():
        staged_approval: Optional[Dict[str, Any]] = None
        for step in range(1, MAX_ITERATIONS + 1):
            iterations = step
            try:
                res = await asyncio.wait_for(
                    llm._chat_once_with_tools(cfg, messages, tools.tool_specs()),
                    timeout=_remaining(started_at),
                )
            except asyncio.TimeoutError:
                async for ev in _finish_timeout(sid, run_id, cfg, started_at, usage_acc, iterations, tool_call_count):
                    yield ev
                return
            except llm._ToolsUnsupported:
                try:
                    text = await asyncio.wait_for(llm._chat_once(cfg, messages), timeout=_remaining(started_at))
                except asyncio.TimeoutError:
                    async for ev in _finish_timeout(sid, run_id, cfg, started_at, usage_acc, iterations, tool_call_count):
                        yield ev
                    return
                except Exception as exc:  # noqa: BLE001
                    err = f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"
                    store.add_message(sid, "assistant", f"发送失败：{err}", model=cfg.get("model"), metadata={"error": err})
                    store.update_run(run_id, status="failed", iterations=iterations,
                                     duration_ms=int((time.time() - started_at) * 1000))
                    yield {"type": "error", "message": err}
                    return
                break
            except Exception as exc:  # noqa: BLE001
                err = f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"
                store.add_message(sid, "assistant", f"发送失败：{err}", model=cfg.get("model"), metadata={"error": err})
                store.update_run(run_id, status="failed", iterations=iterations,
                                 duration_ms=int((time.time() - started_at) * 1000))
                yield {"type": "error", "message": err}
                return

            _merge_usage(usage_acc, res.get("usage") if isinstance(res.get("usage"), dict) else None, messages)
            reasoning = str(res.get("reasoning") or "").strip()
            if reasoning:
                rms = int(res.get("reasoning_ms") or 0)
                store.add_step(run_id, sid, "reasoning", result=reasoning, duration_ms=rms)
                yield {"type": "thinking", "kind": "reasoning", "content": reasoning,
                       "duration_ms": rms, "step": step, "session_id": sid}

            calls = res.get("tool_calls") or []
            if not calls:
                text = str(res.get("content") or "").strip()
                break

            calls = calls[:MAX_TOOL_CALLS_PER_TURN]
            assistant_tool_calls = []
            for idx, call in enumerate(calls):
                assistant_tool_calls.append({
                    "id": str(call.get("id") or f"call_{idx}"),
                    "type": "function",
                    "function": {
                        "name": str(call.get("name") or ""),
                        "arguments": json.dumps(call.get("arguments") or {}, ensure_ascii=False),
                    },
                })
            messages.append({"role": "assistant", "content": str(res.get("content") or ""), "tool_calls": assistant_tool_calls})
            for idx, call in enumerate(calls):
                cname = str(call.get("name") or "")
                cargs = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
                cargs = _with_session_arg(cname, cargs, sid)
                cid = str(call.get("id") or f"call_{idx}")
                yield {"type": "tool_call", "tool": cname, "args": cargs, "session_id": sid}
                tool_call_count += 1
                if not tools.is_known_tool(cname):
                    result: Dict[str, Any] = {"ok": False, "error": "unknown_tool", "tool": cname}
                    store.add_step(run_id, sid, "tool_result", tool=cname, args=cargs, result=result)
                    yield {"type": "tool_result", "tool": cname, "ok": False, "result": tools.tool_result_text(result, 800),
                           "error": "unknown_tool", "session_id": sid}
                elif tools.is_write_tool(cname):
                    if session.get("permission") == "readonly":
                        result = {"ok": False, "error": "permission_denied", "message": "当前会话为只读模式"}
                        store.add_step(run_id, sid, "tool_result", tool=cname, args=cargs, result=result)
                        yield {"type": "tool_result", "tool": cname, "ok": False,
                               "result": tools.tool_result_text(result, 800), "error": "permission_denied", "session_id": sid}
                    elif staged_approval is not None:
                        result = {"ok": False, "error": "only_one_approval_per_turn"}
                        yield {"type": "tool_result", "tool": cname, "ok": False,
                               "result": tools.tool_result_text(result, 800), "error": "only_one_approval_per_turn", "session_id": sid}
                    else:
                        approval = approvals.stage(sid, run_id, cname, cargs)
                        staged_approval = approval
                        result = {"ok": True, "requires_confirmation": True, "summary": approval["summary"],
                                  "approval_id": approval["id"], "message": "已进入待确认，尚未执行"}
                        store.add_step(run_id, sid, "approval", tool=cname, args=cargs, result={"status": "pending", "approval_id": approval["id"]})
                        yield {"type": "approval", "approval_id": approval["id"], "session_id": sid, "run_id": run_id,
                               "tool": cname, "summary": approval["summary"], "risk": approval.get("risk"),
                               "expires_at": approval.get("expires_at")}
                        yield {"type": "tool_result", "tool": cname, "ok": True,
                               "result": tools.tool_result_text(result, 800), "session_id": sid}
                else:
                    result = await _exec_tool_async(cname, cargs, runtime_state, timeout_s=min(TOOL_TIMEOUT_S, _remaining(started_at)))
                    ok = bool(result.get("ok"))
                    store.add_step(run_id, sid, "tool_call", tool=cname, args=cargs, result=result)
                    store.add_step(run_id, sid, "tool_result", tool=cname, args=cargs, result=result)
                    yield {
                        "type": "tool_result", "tool": cname, "ok": ok, "result": tools.tool_result_text(result, 2000),
                        **({"error": result.get("error")} if not ok and result.get("error") else {}), "session_id": sid,
                    }
                messages.append({
                    "role": "tool",
                    "tool_call_id": cid,
                    "content": tools.tool_result_text(result, 5000)
                               + "\n（以上为内部工具结果；回答时转成自然中文，不要提字段名/英文枚举/路径/代码标识。）",
                })
            if staged_approval is not None:
                text = tools.pending_confirmation_text({
                    "tool": staged_approval.get("tool"), "args": staged_approval.get("args"),
                    "summary": staged_approval.get("summary"),
                })
                store.add_message(sid, "assistant", text, model=cfg.get("model"), metadata={"approval_id": staged_approval["id"], "pending": True})
                dur = int((time.time() - started_at) * 1000)
                store.update_run(run_id, status="waiting_approval", iterations=iterations, tool_calls=tool_call_count,
                                 approval_count=1, usage=usage_acc, duration_ms=dur)
                yield {"type": "response", "content": text, "session_id": sid}
                yield _done_event(sid, cfg, text, run_id=run_id, phase="recon", tool_calls=tool_call_count,
                                  iterations=iterations, tool_fire=True, approval_id=staged_approval["id"],
                                  needs_confirmation=True, usage=usage_acc, duration_ms=dur)
                return
        else:
            text = f"已达到本轮步骤上限（{MAX_ITERATIONS} 轮），已完成的工作已保留。点击「继续」接着推进。"
            store.add_message(sid, "assistant", text, model=cfg.get("model"), metadata={"needs_continue": True})
            dur = int((time.time() - started_at) * 1000)
            store.update_run(
                run_id, status="waiting_continue", iterations=iterations, tool_calls=tool_call_count,
                usage=usage_acc, checkpoint={"reason": "max_iterations", "iteration": iterations},
                duration_ms=dur,
            )
            yield {"type": "response", "content": text, "session_id": sid}
            yield _done_event(sid, cfg, text, run_id=run_id, tool_calls=tool_call_count, iterations=iterations,
                              tool_fire=True, needs_continue=True, usage=usage_acc, duration_ms=dur)
            return
        if not text:
            messages.append({"role": "system", "content": "请基于以上工具结果直接回答用户问题；数据缺失处直说未知，不要调用工具。"})
            try:
                text = await asyncio.wait_for(llm._chat_once(cfg, messages), timeout=_remaining(started_at))
            except asyncio.TimeoutError:
                async for ev in _finish_timeout(sid, run_id, cfg, started_at, usage_acc, iterations, tool_call_count):
                    yield ev
                return
            except Exception as exc:  # noqa: BLE001
                err = f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"
                store.add_message(sid, "assistant", f"发送失败：{err}", model=cfg.get("model"), metadata={"error": err})
                store.update_run(run_id, status="failed", iterations=iterations,
                                 duration_ms=int((time.time() - started_at) * 1000))
                yield {"type": "error", "message": err}
                return
    else:
        try:
            text = await asyncio.wait_for(llm._chat_once(cfg, messages), timeout=_remaining(started_at))
        except asyncio.TimeoutError:
            async for ev in _finish_timeout(sid, run_id, cfg, started_at, usage_acc, iterations, tool_call_count):
                yield ev
            return
        except Exception as exc:  # noqa: BLE001
            err = f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"
            store.add_message(sid, "assistant", f"发送失败：{err}", model=cfg.get("model"), metadata={"error": err})
            store.update_run(run_id, status="failed", iterations=iterations,
                             duration_ms=int((time.time() - started_at) * 1000))
            yield {"type": "error", "message": err}
            return

    if not text:
        text = "模型返回了空回复，请稍后重试。"
    usage_acc = _merge_usage(usage_acc, None, messages, text)
    duration_ms = int((time.time() - started_at) * 1000)
    assistant_msg = store.add_message(sid, "assistant", text, model=cfg.get("model"))
    store.update_run(
        run_id, status="completed", iterations=iterations, tool_calls=tool_call_count,
        assistant_message_id=assistant_msg["id"], usage=usage_acc, duration_ms=duration_ms,
    )
    yield {"type": "response", "content": text, "session_id": sid}
    yield _done_event(sid, cfg, text, run_id=run_id, tool_calls=tool_call_count, iterations=iterations,
                      tool_fire=tool_call_count > 0, usage=usage_acc, duration_ms=duration_ms)


async def conversation_events(
    cfg: Dict[str, Any],
    question: str,
    history: Any,
    sid: str,
    runtime_state: Optional[Dict[str, Any]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    state: Dict[str, Any] = {"run_id": None, "session_id": None, "finished": False, "started_at": time.time()}
    try:
        async for ev in _conversation_events_impl(cfg, question, history, sid, runtime_state, state=state):
            if ev.get("type") in ("done", "error"):
                state["finished"] = True
            yield ev
    except (asyncio.CancelledError, GeneratorExit):
        _mark_interrupted(state)
        raise
    finally:
        if state.get("run_id") and not state.get("finished"):
            _mark_interrupted(state)
