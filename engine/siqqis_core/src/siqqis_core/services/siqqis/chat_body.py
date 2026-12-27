"""
硅炁·聊天代理模块：内核智能对话 + 统一聊天历史
从 settings_router.py 拆分，控制文件行数。

流式主链：代理 core 内置 /api/llm/think-stream（模型由 SIQQIS_MODEL_* 配置），不直连外部 LLM。
- presentation=compact（默认）：将 /api/llm/think-stream SSE 映射为浮窗精简事件。
- presentation=rich：原样透传 /api/llm/think-stream 响应字节流。
非流式：代理 /api/llm/ask，并透传 session_id。
"""

import json
import os
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from fastapi import APIRouter, Request

BASE_DIR = Path(__file__).resolve().parent.parent

chat_router = APIRouter()
logger = logging.getLogger(__name__)

KING_CONSOLE_BASE = (
    os.environ.get("KING_CONSOLE_URL")
    or os.environ.get("SIQQIS_CORE_URL")
    or "http://127.0.0.1:8899"
).rstrip("/")

# 能力自登记（ADR-0407）：本模块 3 条在线路由此前在服务面零登记 → 系统"在跑但不认识"。
# 能力清单唯一真源在代码旁（scripts/agent/capability_scanner.py 全量重建），不在 JSON 手改。
__siqqis_core_manifest__ = {
    "dimension": "decision",
    "domain": "siqqis",
    "capabilities": [
        {
            "id": "siqqis_chat_console",
            "file": "siqqis_core/src/siqqis_core/services/siqqis/chat_body.py",
            "type": "service",
            "tier": "core",
            "health_probe": {'method': 'function_exists', 'target': 'siqqis_chat', 'file': 'siqqis_core/src/siqqis_core/services/siqqis/chat_body.py'},
            "upstream": ["/api/llm/* (core llm_router)", "data/chat/**"],
            "downstream": ["/api/chat/append", "/api/chat/history", "/api/chat/poll"],
            "related_routes": ["/api/chat/append", "/api/chat/history", "/api/chat/poll"],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": "/api/chat/history",
                "rationale_if_none": None,
            },
            "adr_trace": ["ADR-0407"],
            "notes": "王与内核的聊天读写面：append 落消息、history 取统一历史、poll 拉增量；"
                     "流式主链经 /api/llm/think-stream（core 内置最小 LLM 路由），不在本模块直连外部 LLM。",
        }
    ],
}


# ===================================================================
#  硅炁·聊天代理（B3: 转发到 core /api/llm/*）
# ===================================================================


@chat_router.post("/api/siqqis/chat")
async def siqqis_chat(request: Request):
    """代理转发到 /api/llm/ask（core 内置最小 LLM 路由），透传 session_id 与结构化数据"""
    import httpx

    body = await request.json()
    message = body.get("message", "")
    if not message:
        return {"ok": False, "reply": "请输入消息"}
    history = body.get("history", [])
    session_id = str(body.get("session_id") or "").strip()

    king_console_url = f"{KING_CONSOLE_BASE}/api/llm/ask"
    payload: dict[str, Any] = {
        "question": message,
        "context": "siqqis_chat",
        "history": history,
    }
    if session_id:
        payload["session_id"] = session_id

    try:
        async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
            resp = await client.post(king_console_url, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                out: dict[str, Any] = {
                    "ok": True,
                    "reply": data.get("answer", data.get("reply", str(data))),
                    "intent": data.get("intent", ""),
                    "agent_id": data.get("responded_agent_id", ""),
                    "agent_name": data.get("responded_agent_name", ""),
                    "agent_source": data.get("responded_agent_source", ""),
                    "route_bound": bool(data.get("route_bound", False)),
                    "designated_agent_id": data.get("designated_agent_id", ""),
                    "designated_agent_name": data.get("designated_agent_name", ""),
                    "mode": data.get("mode", "single"),
                    "tools_used": data.get("tools_used", 0),
                    "model": data.get("model", ""),
                    "answers": data.get("answers", []),
                }
                if data.get("session_id"):
                    out["session_id"] = data["session_id"]
                return out
            return {"ok": False, "reply": f"核心 LLM 服务返回 {resp.status_code}"}
    except httpx.ConnectError:
        return {"ok": False, "reply": "核心 LLM 服务未就绪（/api/llm/*）；请配置 SIQQIS_MODEL_ENDPOINT / SIQQIS_MODEL_NAME"}
    except Exception as e:
        return {"ok": False, "reply": f"通信异常: {str(e)[:100]}"}


async def _adapt_king_think_stream_sse(
    message: str,
    history: list,
    session_id: Optional[str],
) -> AsyncIterator[str]:
    """
    POST /api/llm/think-stream，将 SSE 事件映射为浮窗可用的精简协议：
    - meta: 首次带上 session_id
    - set: 全量替换气泡（thinking / response 的整段更新）
    - token: 追加（如门禁提示）
    - error / done: 与既有 siqqis_chat.js 一致
    """
    import httpx

    url = f"{KING_CONSOLE_BASE}/api/llm/think-stream"
    payload: dict[str, Any] = {"question": message, "history": history or []}
    sid = str(session_id or "").strip()
    if sid:
        payload["session_id"] = sid

    meta_sent = False
    sid_out: Optional[str] = sid or None
    model_out: Optional[str] = None
    done_sent = False

    try:
        timeout = httpx.Timeout(300.0, connect=15.0)
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            async with client.stream(
                "POST",
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
            ) as resp:
                if resp.status_code != 200:
                    err_txt = (await resp.aread())[:500].decode("utf-8", errors="replace")
                    yield (
                        f"data: {json.dumps({'type': 'error', 'message': f'核心 LLM 服务返回 {resp.status_code} {err_txt[:120]}'}, ensure_ascii=False)}\n\n"
                    )
                    return

                buf = ""
                async for chunk in resp.aiter_text():
                    buf += chunk
                    while "\n\n" in buf:
                        block, buf = buf.split("\n\n", 1)
                        raw_line = None
                        for ln in block.split("\n"):
                            if ln.startswith("data: "):
                                raw_line = ln[6:].strip()
                                break
                        if raw_line is None:
                            continue
                        if raw_line == "[DONE]":
                            if not done_sent:
                                done_sent = True
                                yield f"data: {json.dumps({'type': 'done', 'session_id': sid_out or sid}, ensure_ascii=False)}\n\n"
                            return
                        try:
                            ev = json.loads(raw_line)
                        except json.JSONDecodeError:
                            continue

                        sid_ev = ev.get("session_id")
                        if isinstance(sid_ev, str) and sid_ev.strip():
                            sid_out = sid_ev.strip()
                        # 十期诚实性：上游报什么模型就投什么，拿不到就不写 model 字段。
                        # 旧实现硬编 'king_console'（那是进程名不是模型名）= 观测面装懂。
                        m_ev = ev.get("model")
                        if isinstance(m_ev, str) and m_ev.strip():
                            model_out = m_ev.strip()
                        if not meta_sent and sid_out:
                            meta_sent = True
                            meta_payload: dict[str, Any] = {
                                "type": "meta",
                                "intent": str(ev.get("intent") or "core_llm_stream"),
                                "session_id": sid_out,
                            }
                            if model_out:
                                meta_payload["model"] = model_out
                            for _mk in ("run_id", "session_title", "mode", "permission",
                                        "context_tokens_est", "context_budget", "context_percent",
                                        "memory_used", "tools_enabled"):
                                if ev.get(_mk) is not None:
                                    meta_payload[_mk] = ev.get(_mk)
                            yield f"data: {json.dumps(meta_payload, ensure_ascii=False)}\n\n"

                        t = ev.get("type")
                        # 十七期 W9：set 带 kind 标记（thinking/response）——浮窗据此把思考折叠为思考块、
                        # 回复渲正文（对齐业务仓创编“思考折叠 + pure 正文”与街道办 rich 思考卡范式）。
                        # 向后兼容：老前端忽略 kind 字段；新前端对无 kind 保持旧路径。
                        if t == "thinking":
                            msg = ev.get("message") or ""
                            # W26（对齐 IDE 深度思考链）：透传 kind（thinking/reasoning）与 duration_ms——
                            # reasoning 为引擎捕获的模型深度思考（deepseek-v4.1 原生 reasoning_content）
                            yield f"data: {json.dumps({'type': 'set', 'kind': str(ev.get('kind') or 'thinking'), 'duration_ms': int(ev.get('duration_ms') or 0), 'content': str(msg)}, ensure_ascii=False)}\n\n"
                        elif t == "response":
                            content = ev.get("content") or ""
                            yield f"data: {json.dumps({'type': 'set', 'kind': 'response', 'content': str(content)}, ensure_ascii=False)}\n\n"
                        elif t == "governance":
                            # W11（ADR-0388 契约 §一）：governance 族全量直传（不再翻译为 token）——
                            # gate/gate_recheck/route/route_failed/return/execution_blocked/gate_blocked
                            # 每一拍都必须进聊天窗（铁律：任何状态迁移不可静默）。
                            gp = {"type": "governance", "event": ev.get("event") or "unknown"}
                            for _k in ("gate", "score", "execution_guard", "agent_id", "agent_name",
                                       "agent_self", "trace_id", "activation_id", "session_id",
                                       "error", "phase", "display_text", "progress_pointer",
                                       "handoff_min_pack", "progress_card"):
                                if ev.get(_k) is not None:
                                    gp[_k] = ev.get(_k)
                            yield f"data: {json.dumps(gp, ensure_ascii=False)}\n\n"
                        elif t == "routing":
                            # W11：在岗宣告直传（显示层与 governance/route 去重，优先取本事件 display_text）
                            rp = {"type": "routing", "session_id": sid_out or sid}
                            for _k in ("agent_id", "agent_name", "agent_self", "task_type",
                                       "phase", "display_text", "model_config"):
                                if ev.get(_k) is not None:
                                    rp[_k] = ev.get(_k)
                            yield f"data: {json.dumps(rp, ensure_ascii=False)}\n\n"
                        elif t == "tool_call":
                            # W15（契约 §一）：工具调用直传（compact 链不再丢工具过程）
                            tp = {"type": "tool_call", "session_id": sid_out or sid}
                            for _k in ("tool", "args", "agent_id", "agent_name", "agent_self",
                                       "pending", "approval_id", "run_id", "step"):
                                if ev.get(_k) is not None:
                                    tp[_k] = ev.get(_k)
                            yield f"data: {json.dumps(tp, ensure_ascii=False)}\n\n"
                        elif t == "tool_result":
                            # W15：工具结果直传（截断保护 2000 字）
                            trp = {"type": "tool_result", "session_id": sid_out or sid}
                            for _k in ("tool", "ok", "error", "agent_id", "step"):
                                if ev.get(_k) is not None:
                                    trp[_k] = ev.get(_k)
                            _tr = ev.get("result")
                            if _tr is not None:
                                _trs = str(_tr)
                                trp["result"] = _trs[:2000] + ("…" if len(_trs) > 2000 else "")
                            yield f"data: {json.dumps(trp, ensure_ascii=False)}\n\n"
                        elif t in ("session", "approval", "context"):
                            payload_ev = dict(ev)
                            payload_ev.setdefault("session_id", sid_out or sid)
                            yield f"data: {json.dumps(payload_ev, ensure_ascii=False)}\n\n"
                        elif t == "error":
                            _emsg = str(ev.get("error") or ev.get("message") or "错误")[:240]
                            yield f"data: {json.dumps({'type': 'error', 'message': _emsg}, ensure_ascii=False)}\n\n"
                            return
                        elif t == "done":
                            _dsid = ev.get("session_id")
                            if _dsid:
                                sid_out = str(_dsid).strip() or sid_out
                            if not done_sent:
                                done_sent = True
                                # W11（契约 §一）：done 全字段直传——needs_confirmation 是“确认行动条”的桥
                                # W14/15/16：补 iterations/tool_fire（燃点徽章）/needs_continue（继续条）/artifacts（产物条）
                                dp = {"type": "done", "session_id": sid_out or sid}
                                for _k in ("ok", "response", "phase", "needs_confirmation",
                                           "tool_calls", "iterations", "tool_fire", "needs_continue",
                                           "artifacts", "duration_ms", "run_id", "approval_id",
                                           "context_percent", "usage"):
                                    if ev.get(_k) is not None:
                                        dp[_k] = ev.get(_k)
                                yield f"data: {json.dumps(dp, ensure_ascii=False)}\n\n"

                if not done_sent:
                    done_sent = True
                    yield f"data: {json.dumps({'type': 'done', 'session_id': sid_out or sid}, ensure_ascii=False)}\n\n"
    except httpx.ConnectError:
        yield f"data: {json.dumps({'type': 'error', 'message': '核心 LLM 服务未就绪（model_not_configured）'}, ensure_ascii=False)}\n\n"
    except Exception as e:
        logger.warning("siqqis think-stream proxy failed: %s", e, exc_info=True)
        yield f"data: {json.dumps({'type': 'error', 'message': str(e)[:200]}, ensure_ascii=False)}\n\n"


async def _passthrough_king_think_stream(
    message: str,
    history: list,
    session_id: Optional[str],
) -> AsyncIterator[bytes]:
    """
    POST /api/llm/think-stream，将响应体按字节原样转发（rich 模式）。
    非 200 / 连接失败时输出单行 JSON SSE（text），与 compact 错误形态一致，便于前端统一处理。
    """
    import httpx

    url = f"{KING_CONSOLE_BASE}/api/llm/think-stream"
    payload: dict[str, Any] = {"question": message, "history": history or []}
    sid = str(session_id or "").strip()
    if sid:
        payload["session_id"] = sid

    try:
        timeout = httpx.Timeout(300.0, connect=15.0)
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            async with client.stream(
                "POST",
                url,
                json=payload,
                headers={"Content-Type": "application/json"},
            ) as resp:
                if resp.status_code != 200:
                    err_txt = (await resp.aread())[:500].decode("utf-8", errors="replace")
                    err_line = f"data: {json.dumps({'type': 'error', 'message': f'核心 LLM 服务返回 {resp.status_code} {err_txt[:120]}'}, ensure_ascii=False)}\n\n"
                    yield err_line.encode("utf-8")
                    return
                async for chunk in resp.aiter_bytes():
                    if chunk:
                        yield chunk
    except httpx.ConnectError:
        err_line = f"data: {json.dumps({'type': 'error', 'message': '核心 LLM 服务未就绪（model_not_configured）'}, ensure_ascii=False)}\n\n"
        yield err_line.encode("utf-8")
    except Exception as e:
        logger.warning("siqqis think-stream passthrough failed: %s", e, exc_info=True)
        err_line = f"data: {json.dumps({'type': 'error', 'message': str(e)[:200]}, ensure_ascii=False)}\n\n"
        yield err_line.encode("utf-8")


@chat_router.post("/api/siqqis/chat/stream")
async def siqqis_chat_stream(request: Request):
    """SSE 流式聊天 — 代理 /api/llm/think-stream；compact 映射 / rich 透传。"""
    from fastapi.responses import StreamingResponse

    body = await request.json()
    message = body.get("message", "")
    if not message:
        return {"ok": False, "reply": "请输入消息"}

    history = body.get("history", [])
    session_id = body.get("session_id")
    presentation = str(body.get("presentation") or "compact").strip().lower()
    if presentation not in ("compact", "rich"):
        presentation = "compact"

    async def generate_compact():
        async for line in _adapt_king_think_stream_sse(message, history, session_id):
            yield line

    async def generate_rich():
        async for chunk in _passthrough_king_think_stream(message, history, session_id):
            yield chunk

    gen = generate_rich() if presentation == "rich" else generate_compact()
    return StreamingResponse(
        gen,
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ===================================================================
#  统一对话历史 API（V2-3: 双端共享 history）
# ===================================================================


@chat_router.get("/api/chat/history")
async def chat_history(
    session_id: str = None,
    source: str = None,
    limit: int = 50,
):
    """统一对话历史 API — 读本地 chat.db（旧 king_console.chat_store 不再作为产品主链）。"""
    from siqqis_core.services.siqqis import chat_session_store as session_store

    if session_id:
        rows = session_store.list_messages(session_id, limit=min(max(int(limit or 50), 1), 200))
        messages = []
        for m in rows:
            item = dict(m)
            item["ts"] = item.get("created_at")
            item["id"] = item.get("id")
            messages.append(item)
        return {"ok": True, "session_id": session_id, "messages": messages,
                "data_source": "chat_store", "empty_reason": None if messages else "no_data_yet"}

    sessions, _total = session_store.list_sessions(status=source, limit=min(max(int(limit or 50), 1), 200), offset=0)
    return {"ok": True, "sessions": sessions, "total": _total, "data_source": "chat_store"}


@chat_router.get("/api/chat/poll")
async def chat_poll(session_id: str, after_id: int = 0):
    """双端实时同步轮询 — 返回 session 中 id > after_id 的新消息"""
    from siqqis_core.services.siqqis import chat_session_store as session_store

    messages = session_store.list_messages(session_id, after_id=int(after_id or 0), limit=50)
    return {"ok": True, "messages": messages}


@chat_router.post("/api/chat/append")
async def chat_append(request: Request):
    """前端追加非 LLM 消息到共享存储（卡片、错误、系统消息等）"""
    from siqqis_core.services.siqqis import chat_session_store as session_store

    body = await request.json()
    body = body if isinstance(body, dict) else {}
    session_id = str(body.get("session_id") or "").strip()
    role = str(body.get("role") or "system")
    content = str(body.get("content") or "")
    metadata = body.get("metadata")
    if not session_id or not content:
        return {"ok": False, "message": "session_id 和 content 必填"}
    try:
        session_store.add_message(session_id, role, content, metadata=metadata if isinstance(metadata, dict) else None)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}"}
    return {"ok": True}
