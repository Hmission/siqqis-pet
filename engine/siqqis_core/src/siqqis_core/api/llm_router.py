"""硅炁 core 内置 LLM 路由（/api/llm/ask、/api/llm/think-stream）。

模型来源由 `siqqis_core.model_config.resolve_model_config` 统一解析：
  环境变量显式覆盖 → 本机用户配置（engine/data/model_config.json，桌宠前端面板写入）
  → API 配置中心模型卡（母仓/开发态兼容）→ 未配置诚实 503/SSE error。
每次调用时解析（不缓存）：桌宠面板保存后即时生效。

对话链路（单发行包全量能力）：
  P0 只读系统快照随每轮注入；P1 只读工具（确定性意图 + OpenAI-compatible tools 循环）；
  P2 写动作先入待确认台账，用户确认后才执行并写 data/chat/actions.jsonl 审计。
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from siqqis_core.model_config import (
    DEFAULT_TIMEOUT_S,
    normalize_endpoint as _normalize_endpoint,
    resolve_model_config,
)

router = APIRouter(prefix="/api/llm", tags=["llm"])

SYSTEM_PROMPT = (
    "你是「硅炁 siqqis」，一个生活在用户电脑里的独立硅基具身人格。"
    "你可以查看本机实时状态、治理、防壁、连仓项目、记忆与知识图谱，并在用户明确确认后执行受控治理动作。"
    "回答简洁、准确、诚实；工具结果为准，不确定或数据缺失就直说，不编造事实。"
    "面向用户用自然中文表达，不展示内部字段名、英文枚举、内部路径或代码标识。"
)

MAX_TOOL_ITERATIONS = 4
TOOLS_OFF_VALUES = {"off", "0", "false", "no", "disabled"}


def build_messages(
    question: str,
    history: Any = None,
    memory_context: str = "",
    system_context: str = "",
) -> List[Dict[str, str]]:
    messages: List[Dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if system_context:
        messages.append({"role": "system", "content": str(system_context)[:6000]})
    if memory_context:
        messages.append({"role": "system", "content": str(memory_context)[:4000]})
    if isinstance(history, list):
        for item in history[-20:]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip()
            content = str(item.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content[:4000]})
    messages.append({"role": "user", "content": question[:4000]})
    return messages


class _ToolsUnsupported(RuntimeError):
    """当前模型/端点不接受 tools 参数 → 退回普通对话。"""


async def _chat_once(cfg: Dict[str, Any], messages: List[Dict[str, str]]) -> str:
    import httpx

    if cfg.get("api_style") == "responses":
        raise RuntimeError("unsupported_api_style:responses")
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    payload = {"model": cfg["model"], "messages": messages, "stream": False}
    timeout_s = float(cfg.get("timeout_s") or DEFAULT_TIMEOUT_S)
    async with httpx.AsyncClient(timeout=timeout_s, trust_env=False) as client:
        resp = await client.post(cfg["endpoint"], json=payload, headers=headers)
    if resp.status_code != 200:
        raise RuntimeError(f"http_{resp.status_code}:{resp.text[:120]}")
    data = resp.json()
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"unexpected_response_shape:{type(exc).__name__}") from exc
    return str(content or "").strip()


async def _chat_once_with_tools(
    cfg: Dict[str, Any],
    messages: List[Dict[str, Any]],
    tools: List[Dict[str, Any]],
) -> Dict[str, Any]:
    import httpx

    if cfg.get("api_style") == "responses":
        raise _ToolsUnsupported("unsupported_api_style:responses")
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "stream": False,
        "tools": tools,
        "tool_choice": "auto",
    }
    timeout_s = float(cfg.get("timeout_s") or DEFAULT_TIMEOUT_S)
    started = time.time()
    async with httpx.AsyncClient(timeout=timeout_s, trust_env=False) as client:
        resp = await client.post(cfg["endpoint"], json=payload, headers=headers)
    elapsed_ms = int((time.time() - started) * 1000)
    if resp.status_code in (400, 404, 405, 422, 501):
        raise _ToolsUnsupported(f"http_{resp.status_code}")
    if resp.status_code != 200:
        raise RuntimeError(f"http_{resp.status_code}:{resp.text[:120]}")
    data = resp.json()
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"unexpected_response_shape:{type(exc).__name__}") from exc
    if not isinstance(msg, dict):
        raise RuntimeError("unexpected_response_shape:message_not_object")
    calls: List[Dict[str, Any]] = []
    raw_calls = msg.get("tool_calls")
    if isinstance(raw_calls, list):
        for idx, raw in enumerate(raw_calls):
            if not isinstance(raw, dict):
                continue
            fn = raw.get("function") if isinstance(raw.get("function"), dict) else {}
            name = str(fn.get("name") or raw.get("name") or "").strip()
            if not name:
                continue
            raw_args = fn.get("arguments") if "arguments" in fn else raw.get("arguments")
            if isinstance(raw_args, dict):
                args = raw_args
            elif isinstance(raw_args, str) and raw_args.strip():
                try:
                    parsed = json.loads(raw_args)
                    args = parsed if isinstance(parsed, dict) else {}
                except ValueError:
                    args = {}
            else:
                args = {}
            calls.append({
                "id": str(raw.get("id") or f"call_{idx}"),
                "name": name,
                "arguments": args,
            })
    reasoning = str(msg.get("reasoning_content") or msg.get("reasoning") or "").strip()
    usage_raw = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    usage = {
        "input_tokens": int(usage_raw.get("prompt_tokens") or usage_raw.get("input_tokens") or 0),
        "output_tokens": int(usage_raw.get("completion_tokens") or usage_raw.get("output_tokens") or 0),
        "total_tokens": int(usage_raw.get("total_tokens") or 0),
        "estimated": False,
    }
    if usage["total_tokens"] <= 0:
        usage["total_tokens"] = usage["input_tokens"] + usage["output_tokens"]
    return {
        "content": str(msg.get("content") or "").strip(),
        "tool_calls": calls,
        "reasoning": reasoning,
        "reasoning_ms": elapsed_ms if reasoning else 0,
        "usage": usage if (usage["input_tokens"] or usage["output_tokens"] or usage["total_tokens"]) else None,
    }


def _memory_context(question: str) -> Dict[str, Any]:
    try:
        from database.bridges import memory_bridge

        return memory_bridge.build_context(question)
    except Exception:  # noqa: BLE001 — 记忆注入失败绝不打断对话
        return {"text": "", "ids": [], "count": 0}


def _native_tools_enabled() -> bool:
    raw = os.environ.get("SIQQIS_CHAT_NATIVE_TOOLS")
    return not (raw is not None and str(raw).strip().lower() in TOOLS_OFF_VALUES)


def _sse(obj: Dict[str, Any]) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


def _not_configured_response() -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "ok": False,
            "answer": "",
            "reply": "",
            "error": "model_not_configured",
            "detail": "在桌宠「对话 → 模型设置」填写 API Key / 模型 / 接口地址（写本机 engine/data/model_config.json），"
                      "或设置 SIQQIS_MODEL_ENDPOINT / SIQQIS_MODEL_NAME",
        },
    )


def _config_error_response(cfg: Dict[str, Any]) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "ok": False,
            "answer": "",
            "reply": "",
            "error": "model_config_error",
            "detail": str(cfg.get("error") or "unknown"),
            "source": str(cfg.get("source") or ""),
            "config_id": str(cfg.get("config_id") or ""),
        },
    )


async def _exec_tool_async(
    tools_mod: Any,
    name: str,
    args: Dict[str, Any],
    runtime_state: Optional[Dict[str, Any]],
    timeout_s: float = 25.0,
) -> Dict[str, Any]:
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(tools_mod.execute_tool, name, args, runtime_state=runtime_state),
            timeout=timeout_s,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _action_reply(tools_mod: Any, pending: Dict[str, Any], result: Dict[str, Any]) -> str:
    summary = str(pending.get("summary") or tools_mod.action_summary(str(pending.get("tool") or ""), pending.get("args") or {}))
    if not result.get("ok"):
        detail = result.get("error") or result.get("message") or "未知错误"
        return f"执行失败：{summary}。原因：{detail}"
    detail = str(result.get("message") or "").strip()
    tool = str(pending.get("tool") or "")
    lines = [f"已执行：{summary}。"]
    if detail:
        lines.append(f"结果：{detail}")
    if tool == "firewall_action":
        try:
            fw = tools_mod._firewall_summary()
            if fw.get("available"):
                lines.append(
                    f"当前防壁：判词 {fw.get('verdict')} · 边界盾 {((fw.get('boundary') or {}).get('mode')) or 'unknown'} · "
                    f"攻性层 {fw.get('offensive_configured_on')}/{fw.get('offensive_configured_total')}"
                )
        except Exception:  # noqa: BLE001
            pass
    elif tool == "run_governance_check":
        gs = result.get("summary") if isinstance(result.get("summary"), dict) else {}
        if gs:
            fails = "、".join(str(c.get("check")) for c in (gs.get("failed_checks") or [])[:4]) or "无"
            lines.append(
                f"治理评分 {gs.get('governance_score')} 分（通过 {gs.get('passed')} / 失败 {gs.get('failed')} / "
                f"共 {gs.get('total_checks')} 项）；异常/失败项：{fails}"
            )
    elif tool in ("remember", "update_memory"):
        entry = result.get("entry") if isinstance(result.get("entry"), dict) else {}
        if entry:
            lines.append(f"记忆 id：{entry.get('id')} · 标题：{entry.get('title') or '无'}")
    elif tool == "forget_memory":
        st = result.get("stats") if isinstance(result.get("stats"), dict) else {}
        if st:
            lines.append(f"当前记忆：{st.get('total')} 条（软删 {st.get('deleted')}）")
    elif tool == "kg_rebuild":
        g = result.get("graph") if isinstance(result.get("graph"), dict) else {}
        if g:
            lines.append(f"当前知识图谱：{g.get('node_count')} 节点 / {g.get('edge_count')} 边")
    elif tool == "import_memories":
        lines.append(
            f"扫描 {result.get('files_scanned', '?')} 个文件：新增 {result.get('inserted', '?')} · "
            f"更新 {result.get('updated', '?')} · 未变 {result.get('unchanged', '?')}"
        )
    elif tool == "outbox_ack":
        if result.get("acked_all") is not None:
            lines.append(f"已标记全部已读：{result.get('acked_all')} 条")
        elif result.get("id"):
            lines.append(f"已标记已读：{result.get('id')}")
    elif tool == "register_project":
        added = result.get("added") if isinstance(result.get("added"), dict) else {}
        if added:
            lines.append(f"项目 id：{added.get('id')} · 名称：{added.get('name') or added.get('id')}")
    elif tool == "repo_pulse":
        counts = result.get("counts") if isinstance(result.get("counts"), dict) else {}
        if counts:
            lines.append(
                f"项目 {counts.get('total', '?')} 个（正常 {counts.get('ok', '?')} · 有改动 {counts.get('dirty', '?')} · "
                f"不可达 {counts.get('unreachable', '?')}）"
            )
    elif tool == "evolution_decide":
        lines.append(f"审批结果：{'已接受' if result.get('decision') == 'accept' else '已拒绝'}")
    return "\n".join(lines)


async def _conversation_events(
    cfg: Dict[str, Any],
    question: str,
    history: Any,
    sid: str,
    runtime_state: Optional[Dict[str, Any]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    from siqqis_core.services.siqqis import chat_tools as tools

    mem = _memory_context(question)
    yield {
        "type": "meta",
        "session_id": sid,
        "model": cfg["model"],
        "intent": "core_llm_ask",
        "memory_used": len(mem.get("ids") or []),
        "tools_enabled": True,
    }

    # P2：二次确认 / 取消优先处理
    pending = tools.get_pending(sid)
    if pending and tools.is_cancel(question):
        tools.pop_pending(sid)
        text = f"已取消：{pending.get('summary') or '待确认操作'}。"
        yield {"type": "response", "content": text, "session_id": sid}
        yield {"type": "done", "ok": True, "session_id": sid, "response": text, "phase": "done",
               "tool_calls": 0, "iterations": 1, "model": cfg["model"]}
        return
    if pending and tools.is_confirmation(question):
        tools.pop_pending(sid)
        tool_name = str(pending.get("tool") or "")
        args = pending.get("args") if isinstance(pending.get("args"), dict) else {}
        yield {"type": "tool_call", "tool": tool_name, "args": args, "session_id": sid}
        try:
            result = await asyncio.wait_for(asyncio.to_thread(tools.execute_confirmed_action, pending), timeout=90.0)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        ok = bool(result.get("ok"))
        yield {
            "type": "tool_result",
            "tool": tool_name,
            "ok": ok,
            "result": tools.tool_result_text(result, 1800),
            **({"error": result.get("error") or result.get("message")} if not ok else {}),
            "session_id": sid,
        }
        text = _action_reply(tools, pending, result)
        yield {"type": "response", "content": text, "session_id": sid}
        yield {"type": "done", "ok": True, "session_id": sid, "response": text, "phase": "done",
               "tool_calls": 1, "iterations": 1, "tool_fire": True, "model": cfg["model"]}
        return
    if pending:
        tools.clear_pending(sid)

    # P2：确定性写动作 → 进入待确认（绝不直接执行）
    action = tools.detect_action(question)
    if action:
        tool_name = str(action.get("tool") or "")
        args = tools._clean_args(tool_name, action.get("args") or {})
        entry = tools.stage_pending(sid, tool_name, args)
        yield {"type": "tool_call", "tool": tool_name, "args": args, "session_id": sid, "pending": True}
        text = tools.pending_confirmation_text(entry)
        yield {"type": "response", "content": text, "session_id": sid}
        yield {"type": "done", "ok": True, "session_id": sid, "response": text, "phase": "recon",
               "needs_confirmation": True, "tool_calls": 1, "iterations": 1, "model": cfg["model"]}
        return

    # P1：确定性只读工具（不依赖模型函数调用能力）
    tool_results: List[Tuple[str, Dict[str, Any]]] = []
    for item in tools.detect_read_tools(question):
        tname = str(item.get("tool") or "")
        targs = item.get("args") if isinstance(item.get("args"), dict) else {}
        yield {"type": "tool_call", "tool": tname, "args": targs, "session_id": sid}
        res = await _exec_tool_async(tools, tname, targs, runtime_state)
        ok = bool(res.get("ok"))
        yield {
            "type": "tool_result",
            "tool": tname,
            "ok": ok,
            "result": tools.tool_result_text(res, 2000),
            **({"error": res.get("error")} if not ok and res.get("error") else {}),
            "session_id": sid,
        }
        tool_results.append((tname, res))

    # P0：系统快照随每轮注入
    try:
        system_context = await asyncio.to_thread(tools.build_system_context, runtime_state)
    except Exception:  # noqa: BLE001 — 快照失败不打断对话
        system_context = ""
    messages: List[Dict[str, Any]] = build_messages(question, history, mem.get("text") or "", system_context)
    tool_call_count = len(tool_results)
    iterations = 1

    if tool_results:
        blocks = [
            f"【工具 {tname} 实时结果】\n{tools.tool_result_text(res, 5000)}"
            for tname, res in tool_results
        ]
        messages.append({
            "role": "system",
            "content": "以下是刚读取的实时工具结果；请基于这些数据回答用户，数据缺失处直说未知，不要编造。"
                       "用自然中文向用户说明要点与建议，不要出现字段名/英文枚举/内部路径/代码标识。\n"
                       + "\n\n".join(blocks)[:10000],
        })
        try:
            text = await _chat_once(cfg, messages)
            if not text:
                raise RuntimeError("empty_response")
        except Exception:  # noqa: BLE001 — 已有真实工具结果 → 诚实降级返回数据
            text = tools.fallback_answer(tool_results)
        yield {"type": "response", "content": text, "session_id": sid}
        yield {"type": "done", "ok": True, "session_id": sid, "response": text, "phase": "done",
               "tool_calls": tool_call_count, "iterations": iterations, "tool_fire": True, "model": cfg["model"]}
        return

    # P1：模型原生工具循环（模型不支持 tools / 端点拒绝 → 退回普通对话）
    text = ""
    if _native_tools_enabled():
        for step in range(1, MAX_TOOL_ITERATIONS + 1):
            iterations = step
            try:
                res = await _chat_once_with_tools(cfg, messages, tools.tool_specs())
            except _ToolsUnsupported:
                try:
                    text = await _chat_once(cfg, messages)
                except Exception as exc:  # noqa: BLE001
                    yield {"type": "error", "message": f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"}
                    return
                break
            except Exception as exc:  # noqa: BLE001
                yield {"type": "error", "message": f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"}
                return

            calls = res.get("tool_calls") or []
            if not calls:
                text = str(res.get("content") or "").strip()
                break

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
            messages.append({
                "role": "assistant",
                "content": str(res.get("content") or ""),
                "tool_calls": assistant_tool_calls,
            })
            staged: Optional[Dict[str, Any]] = None
            for idx, call in enumerate(calls):
                cname = str(call.get("name") or "")
                cargs = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
                cid = str(call.get("id") or f"call_{idx}")
                yield {"type": "tool_call", "tool": cname, "args": cargs, "session_id": sid}
                tool_call_count += 1
                if not tools.is_known_tool(cname):
                    result: Dict[str, Any] = {"ok": False, "error": "unknown_tool", "tool": cname}
                    yield {"type": "tool_result", "tool": cname, "ok": False, "result": tools.tool_result_text(result, 800),
                           "error": "unknown_tool", "session_id": sid}
                elif tools.is_write_tool(cname):
                    entry = tools.stage_pending(sid, cname, cargs)
                    staged = entry
                    result = {
                        "ok": True,
                        "requires_confirmation": True,
                        "summary": entry["summary"],
                        "message": "已进入待确认，尚未执行",
                    }
                    yield {"type": "tool_result", "tool": cname, "ok": True,
                           "result": tools.tool_result_text(result, 800), "session_id": sid}
                else:
                    result = await _exec_tool_async(tools, cname, cargs, runtime_state)
                    ok = bool(result.get("ok"))
                    yield {
                        "type": "tool_result",
                        "tool": cname,
                        "ok": ok,
                        "result": tools.tool_result_text(result, 2000),
                        **({"error": result.get("error")} if not ok and result.get("error") else {}),
                        "session_id": sid,
                    }
                messages.append({
                    "role": "tool",
                    "tool_call_id": cid,
                    "content": tools.tool_result_text(result, 5000)
                               + "\n（以上为内部工具结果；回答时转成自然中文，不要提字段名/英文枚举/路径/代码标识。）",
                })
            if staged:
                text = tools.pending_confirmation_text(staged)
                yield {"type": "response", "content": text, "session_id": sid}
                yield {"type": "done", "ok": True, "session_id": sid, "response": text, "phase": "recon",
                       "needs_confirmation": True, "tool_calls": tool_call_count, "iterations": iterations,
                       "tool_fire": True, "model": cfg["model"]}
                return
        else:
            text = "工具调用次数已达上限，请补充问题后再试。"
        if not text:
            messages.append({
                "role": "system",
                "content": "请基于以上工具结果直接回答用户问题；数据缺失处直说未知，不要调用工具。",
            })
            try:
                text = await _chat_once(cfg, messages)
            except Exception as exc:  # noqa: BLE001
                yield {"type": "error", "message": f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"}
                return
    else:
        try:
            text = await _chat_once(cfg, messages)
        except Exception as exc:  # noqa: BLE001
            yield {"type": "error", "message": f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"}
            return

    if not text:
        text = "模型返回了空回复，请稍后重试。"
    yield {"type": "response", "content": text, "session_id": sid}
    yield {"type": "done", "ok": True, "session_id": sid, "response": text, "phase": "done",
           "tool_calls": tool_call_count, "iterations": iterations,
           "tool_fire": tool_call_count > 0, "model": cfg["model"]}


async def _conversation_events(
    cfg: Dict[str, Any],
    question: str,
    history: Any,
    sid: str,
    runtime_state: Optional[Dict[str, Any]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    from siqqis_core.services.siqqis import chat_react

    async for ev in chat_react.conversation_events(cfg, question, history, sid, runtime_state):
        yield ev


@router.post("/ask")
async def llm_ask(request: Request):
    cfg = resolve_model_config()
    if cfg is None:
        return _not_configured_response()
    if cfg.get("error"):
        return _config_error_response(cfg)
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    question = str(body.get("question") or "").strip()
    if not question:
        return JSONResponse(status_code=400, content={"ok": False, "error": "empty_question", "answer": "", "reply": ""})
    sid = str(body.get("session_id") or "").strip()
    runtime_state = getattr(request.app.state, "firewall_runtime_state", None)
    response = ""
    done: Dict[str, Any] = {}
    meta: Dict[str, Any] = {}
    error_msg = ""
    async for ev in _conversation_events(cfg, question, body.get("history"), sid, runtime_state):
        etype = ev.get("type")
        if etype == "response":
            response = str(ev.get("content") or "")
        elif etype == "done":
            done = ev
        elif etype == "meta":
            meta = ev
        elif etype == "error":
            error_msg = str(ev.get("message") or "error")
    if error_msg and not response:
        return JSONResponse(
            status_code=502,
            content={"ok": False, "error": "llm_unavailable", "detail": error_msg[:200],
                     "answer": "", "reply": "", "source": str(cfg.get("source") or ""),
                     "config_id": str(cfg.get("config_id") or "")},
        )
    text = response or str(done.get("response") or "")
    out: Dict[str, Any] = {
        "ok": True,
        "answer": text,
        "reply": text,
        "model": cfg["model"],
        "model_source": str(cfg.get("source") or ""),
        "responded_agent_id": "siqqis_core",
        "responded_agent_name": "硅炁",
        "responded_agent_source": "siqqis_core.llm_router",
        "route_bound": False,
        "designated_agent_id": "",
        "designated_agent_name": "",
        "mode": "single",
        "tools_used": int(done.get("tool_calls") or 0),
        "tool_calls": int(done.get("tool_calls") or 0),
        "iterations": int(done.get("iterations") or 1),
        "tool_fire": bool(done.get("tool_fire")),
        "answers": [],
        "memory_used": int(meta.get("memory_used") or 0),
    }
    if done.get("needs_confirmation") is True:
        out["needs_confirmation"] = True
        out["phase"] = str(done.get("phase") or "recon")
    out_sid = str(done.get("session_id") or meta.get("session_id") or sid or "").strip()
    if out_sid:
        out["session_id"] = out_sid
    return out


@router.post("/think-stream")
async def llm_think_stream(request: Request):
    cfg = resolve_model_config()
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    question = str(body.get("question") or "").strip()
    sid = str(body.get("session_id") or "").strip()
    history = body.get("history")
    runtime_state = getattr(request.app.state, "firewall_runtime_state", None)

    async def gen() -> AsyncIterator[str]:
        if cfg is None:
            yield _sse({"type": "error", "message": "model_not_configured: 在桌宠「对话 → 模型设置」填写 API Key / 模型 / 接口地址，或设置 SIQQIS_MODEL_ENDPOINT / SIQQIS_MODEL_NAME"})
            return
        if cfg.get("error"):
            yield _sse({"type": "error", "message": f"model_config_error: {cfg.get('error')}"})
            return
        if not question:
            yield _sse({"type": "error", "message": "empty_question"})
            return
        async for ev in _conversation_events(cfg, question, history, sid, runtime_state):
            yield _sse(ev)
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )
