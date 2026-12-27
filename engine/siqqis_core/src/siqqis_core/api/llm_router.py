"""硅炁 core 内置最小 LLM 路由（/api/llm/ask、/api/llm/think-stream）。

模型来源由 `siqqis_core.model_config.resolve_model_config` 统一解析：
  环境变量显式覆盖 → 本机用户配置（engine/data/model_config.json，桌宠前端面板写入）
  → API 配置中心模型卡（母仓/开发态兼容）→ 未配置诚实 503/SSE error。
每次调用时解析（不缓存）：桌宠面板保存后即时生效。
"""
from __future__ import annotations

import json
import os
from typing import Any, AsyncIterator, Dict, List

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
    "回答简洁、准确、诚实；不确定就说不确定，不编造事实。"
)


def build_messages(question: str, history: Any = None, memory_context: str = "") -> List[Dict[str, str]]:
    messages: List[Dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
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


def _memory_context(question: str) -> Dict[str, Any]:
    try:
        from database.bridges import memory_bridge

        return memory_bridge.build_context(question)
    except Exception:  # noqa: BLE001 — 记忆注入失败绝不打断对话
        return {"text": "", "ids": [], "count": 0}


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
    mem = _memory_context(question)
    try:
        text = await _chat_once(cfg, build_messages(question, body.get("history"), mem.get("text") or ""))
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            status_code=502,
            content={"ok": False, "error": f"llm_unavailable:{type(exc).__name__}", "detail": str(exc)[:160],
                     "answer": "", "reply": "", "source": str(cfg.get("source") or ""),
                     "config_id": str(cfg.get("config_id") or "")},
        )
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
        "tools_used": 0,
        "answers": [],
        "memory_used": len(mem.get("ids") or []),
    }
    sid = str(body.get("session_id") or "").strip()
    if sid:
        out["session_id"] = sid
    return out


@router.post("/think-stream")
async def llm_think_stream(request: Request):
    cfg = resolve_model_config()
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    question = str(body.get("question") or "").strip()
    sid = str(body.get("session_id") or "").strip() or "siqqis"
    history = body.get("history")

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
        mem = _memory_context(question)
        yield _sse({"type": "meta", "session_id": sid, "model": cfg["model"], "intent": "core_llm_ask", "memory_used": len(mem.get("ids") or [])})
        try:
            text = await _chat_once(cfg, build_messages(question, history, mem.get("text") or ""))
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "message": f"llm_unavailable: {type(exc).__name__}: {str(exc)[:160]}"})
            return
        yield _sse({"type": "response", "content": text})
        yield _sse({"type": "done", "ok": True, "session_id": sid, "response": text, "phase": "done",
                    "tool_calls": 0, "iterations": 1, "model": cfg["model"]})
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )
