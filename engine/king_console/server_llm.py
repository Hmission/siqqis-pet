"""LLM 调用与对话 API 处理方法 (LlmMixin)。"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict

from king_console.server_shared import (
    _json_response, _json_response_data, _read_json,
    CONFIG_FILE,
    logger,
)


def _get_sub_brain_model() -> str:
    """副脑模型默认值（单一源：config.sub_brain）。"""
    try:
        from config.sub_brain import SUB_BRAIN_MODEL
        return SUB_BRAIN_MODEL
    except ImportError:
        return "frob/qwen3-coder-next:80b-a3b-q4_K_M"


async def _probe_openai_compatible_chat(base_url: str, model: str, *, api_key: str = "") -> tuple[bool, str, int, str]:
    """极简 ping：POST /v1/chat/completions · max_tokens=1。"""
    import httpx

    url = base_url.rstrip("/") + "/v1/chat/completions"
    payload = {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}
    headers = {"Content-Type": "application/json"}
    if api_key and api_key != "local":
        headers["Authorization"] = f"Bearer {api_key}"
    async with httpx.AsyncClient(timeout=25.0, verify=False) as client:
        try:
            r = await client.post(url, json=payload, headers=headers)
            body = (r.text or "")[:400]
            ok = r.status_code == 200 and '"choices"' in body
            return ok, body, r.status_code, url
        except Exception as exc:
            return False, str(exc), 0, url


async def probe_llm_config(config_id: str) -> dict:
    """只读探针：直接测试指定 LLM 配置，不走 8099 门禁链。"""
    config_id = str(config_id or "").strip()
    if not config_id:
        return {"ok": False, "status": "failed", "error": "config_id 不能为空"}

    try:
        from api_gateway.gateway import APIGateway
        from api_gateway.models.enums import ServiceType
        from api_gateway.web.test_endpoints import test_config
    except (ImportError, ModuleNotFoundError) as exc:
        # SIQQIS_CORE-only：走 config.sub_brain OpenAI 兼容探针（httpx）
        try:
            from config.sub_brain import (
                SUB_BRAIN_CONFIG_ID,
                SUB_BRAIN_BASE_URL,
                SUB_BRAIN_MODEL,
                CEREBELLUM_CONFIG_ID,
                CEREBELLUM_BASE_URL,
                CEREBELLUM_MODEL,
            )
        except ImportError as exc2:
            return {
                "ok": False,
                "status": "not_implemented_in_siqqis_core_only",
                "capability": "llm_probe",
                "endpoint": "/api/llm/probe",
                "config_id": config_id,
                "reason": "config.sub_brain unavailable",
                "hint": str(exc2),
                "upstream_ssot": "config/sub_brain.py",
                "adr": "ADR-0016",
                "import_error": str(exc),
            }
        cid = config_id.strip()
        if cid == SUB_BRAIN_CONFIG_ID:
            model = SUB_BRAIN_MODEL
            base = SUB_BRAIN_BASE_URL
        elif cid == CEREBELLUM_CONFIG_ID:
            model = CEREBELLUM_MODEL
            base = CEREBELLUM_BASE_URL
        else:
            return {
                "ok": False,
                "status": "not_implemented_in_siqqis_core_only",
                "capability": "llm_probe",
                "endpoint": "/api/llm/probe",
                "config_id": config_id,
                "reason": "SIQQIS_CORE-only probe supports SUB_BRAIN_CONFIG_ID and CEREBELLUM_CONFIG_ID only",
                "hint": f"use {SUB_BRAIN_CONFIG_ID} or {CEREBELLUM_CONFIG_ID} · or run from OneTakeMVP with api_gateway",
                "upstream_ssot": "king_console/server_llm.py::_probe_openai_compatible_chat",
                "adr": "ADR-0016",
                "import_error": str(exc),
            }
        ok, body, code, url = await _probe_openai_compatible_chat(base, model)
        return {
            "ok": ok,
            "status": "success" if ok else "failed",
            "config_id": cid,
            "declared_model": model,
            "actual_model": model if ok else "",
            "actual_model_source": "siqqis_core_only_openai_compatible",
            "latency_ms": None,
            "message": body[:200] if ok else body,
            "error": "" if ok else body,
            "probe_url": url,
            "http_status": code,
        }
    except Exception as exc:
        # 非 ImportError · 真故障 · 保持原有失败语义
        return {"ok": False, "status": "failed", "config_id": config_id, "error": str(exc)}

    gateway = APIGateway()
    config = gateway.config_manager.get_config(config_id)
    if not config:
        return {"ok": False, "status": "failed", "config_id": config_id, "error": f"Config '{config_id}' not found"}
    if getattr(config, "service_type", None) != ServiceType.LLM:
        return {
            "ok": False,
            "status": "failed",
            "config_id": config_id,
            "error": f"{config_id} 不是 LLM 配置",
        }

    result = await test_config(config_id)
    declared_model = (
        getattr(config, "default_model", "")
        or getattr(config, "model_id", "")
        or getattr(config, "name", "")
    )
    actual_model = str(result.get("model") or "").strip()
    return {
        "ok": str(result.get("status", "")).lower() == "success",
        "status": result.get("status", "failed"),
        "config_id": config_id,
        "config_name": getattr(config, "name", config_id),
        "provider_id": getattr(config, "provider_id", ""),
        "declared_model": declared_model,
        "actual_model": actual_model or declared_model,
        "actual_model_source": (
            str(result.get("model_source") or "").strip()
            or ("provider_response" if actual_model else "declared_fallback")
        ),
        "latency_ms": result.get("latency_ms"),
        "message": result.get("message", ""),
        "error": result.get("error", ""),
    }

__siqqis_core_manifest__ = {
    "dimension": "dual_brain",
    "capabilities": [
        {
            "id": "king_console_llm",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "king_console/server_llm.py"},
            "upstream": ["services/model_router.py", "king_console/prompt_builder.py"],
            "downstream": ["data/model_usage_unified.jsonl"],
        },
        {
            "id": "funnel_history",
            "type": "function",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "king_console/server_llm.py"},
            "upstream": ["king_console_llm"],
            "downstream": ["king_console_llm", "data/model_usage_unified.jsonl"],
        }
    ]
}


def _funnel_history(history: list, recent_full: int = 5, max_total: int = 20) -> list:
    """漏斗式历史管理：最近 N 轮完整保留，更早的只保留摘要。

    替代 history[-20:] 裸截断，保留上下文连贯性。
    """
    if len(history) <= recent_full:
        return history

    recent = history[-recent_full:]
    older = history[:-recent_full]

    # 更早的消息保留首尾和关键转折
    compressed = []
    if older:
        compressed.append(older[0])  # 保留最早的一条
        step = max(1, len(older) // 3)
        for i in range(step, len(older) - 1, step):
            msg = older[i]
            content = msg.get("content", "") or ""
            compressed.append({
                "role": msg.get("role", "user"),
                "content": (content[:200] + "…") if len(content) > 200 else content,
            })
        if len(older) > 1:
            compressed.append(older[-1])  # 保留最近的一条

    result = compressed + recent
    return result[-max_total:]


class LlmMixin:
    """Mixin: LLM 单次/降级调用、大王对话（单聊+群聊）。"""

    _CLOUD_FALLBACK_CONFIGS = [
        "doubao_1769419634499",
        "doubao_1769332426469",
        "doubao_1769332343507",
    ]

    @staticmethod
    def _call_llm_once(endpoint: str, api_key: str, llm_body: dict) -> dict:
        """发一次 LLM 请求，返回 {"ok":True,"content":...,"usage":...} 或 {"ok":False,"error":...}。"""
        import urllib.request, urllib.error
        model_name = llm_body.get("model", "")
        req_data = json.dumps(llm_body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if api_key and api_key != "local":
            headers["Authorization"] = f"Bearer {api_key}"
        timeout = 180 if api_key == "local" else 120
        req = urllib.request.Request(
            endpoint, data=req_data, headers=headers, method="POST",
        )
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            ms = int((time.time() - t0) * 1000)
            choices = result.get("choices", [])
            usage = result.get("usage", {})
            tokens = usage.get("completion_tokens", 0) or usage.get("total_tokens", 0)
            if usage:
                logger.info("[LLM] token: prompt=%s comp=%s total=%s",
                            usage.get("prompt_tokens","?"), usage.get("completion_tokens","?"), usage.get("total_tokens","?"))
            try:
                from services.model_router import log_routing_decision
                log_routing_decision(
                    task_type="king_console_llm",
                    chosen_model=model_name,
                    latency_ms=ms,
                    success=True,
                    tokens=tokens,
                )
            except Exception:
                pass
            if not choices:
                return {"ok": True, "content": "LLM 未返回内容", "usage": usage}
            raw = choices[0].get("message", {}).get("content", "") or "LLM 未返回内容"
            if "<think>" in raw:
                import re
                m = re.search(r"</think>\s*(.*)", raw, re.DOTALL)
                raw = m.group(1).strip() if m else raw
            return {"ok": True, "content": raw, "usage": usage}
        except urllib.error.HTTPError as he:
            ms = int((time.time() - t0) * 1000)
            try:
                from services.model_router import log_routing_decision
                log_routing_decision(
                    task_type="king_console_llm",
                    chosen_model=model_name,
                    latency_ms=ms,
                    success=False,
                    tokens=0,
                )
            except Exception:
                pass
            err_body = ""
            try: err_body = he.read().decode("utf-8", errors="replace")[:500]
            except Exception: pass
            return {"ok": False, "error": f"HTTP {he.code}: {err_body or he.reason}"}
        except Exception as e:
            ms = int((time.time() - t0) * 1000)
            try:
                from services.model_router import log_routing_decision
                log_routing_decision(
                    task_type="king_console_llm",
                    chosen_model=model_name,
                    latency_ms=ms,
                    success=False,
                    tokens=0,
                )
            except Exception:
                pass
            return {"ok": False, "error": str(e)}

    @classmethod
    def _call_llm_with_fallback(cls, endpoint: str, api_key: str, llm_body: dict, model: str = "") -> dict:
        """先调主端点，连接失败时自动降级到云端配置。"""
        result = cls._call_llm_once(endpoint, api_key, llm_body)
        if result["ok"]:
            return result

        err = result.get("error", "")
        is_connection_error = any(k in err for k in ["WinError 10061", "Connection refused", "urlopen error", "timed out", "Errno 111"])
        if not is_connection_error:
            return result

        logger.warning("[LLM] 主端点连接失败 (%s)，尝试云端降级...", err[:80])
        try:
            from king_agent_daemon import _resolve_api_gateway_config
        except ImportError:
            return result

        for fallback_id in cls._CLOUD_FALLBACK_CONFIGS:
            try:
                gw = _resolve_api_gateway_config({}, override_config_id=fallback_id)
                if not gw or not gw.get("api_key"):
                    continue
                fb_body = dict(llm_body)
                if gw.get("model"):
                    fb_body["model"] = gw["model"]
                logger.info("[LLM] 降级到 %s (model=%s)", fallback_id, gw.get("model", "?"))
                fb_result = cls._call_llm_once(gw["endpoint"], gw["api_key"], fb_body)
                if fb_result["ok"]:
                    fb_result["_fallback"] = fallback_id
                    return fb_result
            except Exception as fe:
                logger.debug("[LLM] 降级 %s 失败: %s", fallback_id, fe)
                continue

        return result

    @staticmethod
    def _call_gateway_llm(config_id: str, provider_id: str, payload: dict) -> dict:
        """通过 API Gateway 原生适配器调用，避免非 OpenAI 厂商走错协议。"""
        import asyncio

        try:
            from api_gateway.adapters import get_adapter_registry
            from api_gateway.adapters.llm.gemini import GeminiAdapter
            from api_gateway.gateway import APIGateway
            from api_gateway.models.enums import ServiceType
            from api_gateway.models.request import APIRequest
        except ImportError as _e:
            return {
                "ok": False,
                "status": "not_implemented_in_siqqis_core_only",
                "config_id": config_id,
                "provider_id": provider_id,
                "error": "api_gateway not available in SIQQIS_CORE-only release",
                "hint": "该能力不在公开生命包内；如在本地运行，请先配置模型服务",
                "adr": "ADR-0016",
                "import_error": str(_e),
            }

        if provider_id in ("gemini", "gemini_enterprise"):
            try:
                get_adapter_registry().register_class(GeminiAdapter)
            except Exception:
                pass

        request = APIRequest(
            service_type=ServiceType.LLM,
            provider_id=provider_id,
            config_id=config_id,
            payload=dict(payload),
        )
        response = asyncio.run(APIGateway().execute(request))
        if not response or not response.is_success:
            error = getattr(response, "error", None)
            message = getattr(error, "message", "") if error else "gateway execute failed"
            return {"ok": False, "error": message or "gateway execute failed"}

        result = response.result or {}
        return {
            "ok": True,
            "content": result.get("content", "") or "",
            "tool_calls": result.get("tool_calls", []) or [],
            "model": result.get("model", payload.get("model", "")) or payload.get("model", ""),
            "usage": result.get("usage", {}) or {},
        }

    def _api_llm_ask(self, body: dict):
        """大王对话 — 支持单聊 + @圈人群聊。支持本地模型（Ollama/vLLM）。"""
        from king_console.server import (
            _load_prompts_config, _classify_intent, _collect_template_variables,
            _detect_designated_agent, _build_gov_data,
        )
        from king_console.tools import TOOL_DEFS, dispatch_tool
        from king_console.tools.agent_skill import AGENT_REGISTRY
        from king_console.tools.knowledge_base import match_knowledge, format_kb_context

        _rule_engine = None
        _context_mgr = None
        try:
            from siqqis_core.rules.rule_engine import get_rule_engine
            _rule_engine = get_rule_engine()
        except Exception:
            pass
        try:
            from king_console.context_711 import Context711Manager
            _context_mgr = Context711Manager()
        except Exception:
            pass

        question = body.get("question", "").strip()
        body_trace_id = str(body.get("trace_id") or "").strip()

        # D7: 大王锚定 — 检测"记住"指令
        _user_text = question if isinstance(question, str) else (question.get("content", "") if isinstance(question, dict) else "")
        if _user_text and any(kw in _user_text for kw in ("记住", "记下", "别忘了", "remember")):
            try:
                from scripts.agent.memory_bus import write_king_anchor
                _anchor_content = _user_text.replace("记住", "").replace("记下", "").replace("别忘了", "").replace("remember", "").strip()
                if _anchor_content and len(_anchor_content) > 2:
                    write_king_anchor(_anchor_content)
            except Exception:
                pass

        if not question:
            return _json_response_data({"ok": False, "message": "请输入问题"}, 400)
        cfg = _read_json(CONFIG_FILE) or {}
        params = cfg.get("llm_params", {})

        prompts = _load_prompts_config()
        intent_rules = prompts.get("intent_rules", [])
        intent_id = _classify_intent(question, intent_rules)

        if intent_id == "governance_action":
            return self._handle_governance_action(question, body)

        if intent_id in ("code_change", "pipeline_task"):
            return self._handle_cursor_dispatch(intent_id, question, body)

        # 8099 对齐策略：除少数分析型意图外，默认进入 thinking_loop 主链，
        # 让问答与 gate/route/memory/governance 的共享内核保持一致。
        use_native_override = body.get("use_thinking_loop")
        if isinstance(use_native_override, bool):
            use_native = use_native_override
        else:
            use_native = cfg.get("prefer_thinking_loop", True)

        if use_native:
            _analysis_only_intents = {"governance_analysis", "system_status", "risk_alert", "kg_query", "general_chat"}
            if intent_id not in _analysis_only_intents:
                return self._handle_thinking_loop(question, body)

        api_key = cfg.get("llm_api_key", "")
        provider_id = ""
        explicit_config_id = str(body.get("config_id") or "").strip()
        route_id = explicit_config_id
        try:
            from king_agent_daemon import _resolve_api_gateway_config, TASK_MODEL_ROUTING
            route_id = explicit_config_id or TASK_MODEL_ROUTING.get(intent_id) or cfg.get("api_config_id", "")
            gw = _resolve_api_gateway_config(cfg, override_config_id=route_id)
            if gw:
                api_key = gw["api_key"]
                cfg["_resolved_endpoint"] = gw["endpoint"]
                cfg["_resolved_model"] = gw["model"]
                provider_id = gw.get("provider_id", "")
                logger.info("[MODEL] intent=%s → config=%s provider=%s", intent_id, route_id, provider_id)
        except Exception:
            pass

        if not api_key:
            api_key = cfg.get("llm_api_key", "") or "local"

        templates = prompts.get("templates", {})
        tmpl_cfg = templates.get(intent_id, templates.get("general_chat", {}))
        try:
            variables = _collect_template_variables()
        except Exception:
            variables = {}
        template_str = tmpl_cfg.get("template", "")
        filled = _fill_template(template_str, variables) if template_str else ""

        from king_console.chat_engine import get_system_prompt as _get_sys_prompt_versioned
        base_sys_prompt = _get_sys_prompt_versioned()

        def _build_ask_sys_prompt(agent_id: str, model_id: str = "") -> str:
            """ask 通道统一走 prompt_builder 唯一入口（W4）。

            旧实现在这里“主链失败 → 手工拼 base_sys + console_persona”，
            等于拿第二条隐式链掩盖第一条链断裂：主链坏了系统照样“正常”回复，
            身份/权限错配永不显形。现在失败依旧降级可用，但是**声明式降级**
            （带标记 + 落盘留痕 + logger.error + 告知模型本次缺什么）。
            """
            from king_console.prompt_builder import build_sys_prompt_or_degraded

            return build_sys_prompt_or_degraded(
                agent_id,
                model_id=model_id or "sub_brain",
                phase="recon",
                task_hint=question,
                trace_id=body_trace_id,
                channel="ask",
                fallback_base=base_sys_prompt,
            )

        endpoint = cfg.get("_resolved_endpoint") or cfg.get("llm_endpoint") or "http://localhost:11434/v1/chat/completions"
        model = cfg.get("_resolved_model") or cfg.get("llm_model") or _get_sub_brain_model()

        valid_history = []
        history = body.get("history", [])
        if isinstance(history, list):
            valid_history = [m for m in history if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")]
        # 可选：前端传入 L1 压缩条，经漏斗与 trace_id 一并参与 8099 长对话（非第二事实源）
        l1 = str(body.get("memory_bus_l1") or "").strip()
        if l1:
            valid_history = [
                {"role": "user", "content": "[Memory Bus L1]\n" + l1[:1500]},
            ] + valid_history
            valid_history = _funnel_history(valid_history)
        else:
            valid_history = _funnel_history(valid_history)

        kb_entries = match_knowledge(question)
        kb_context = format_kb_context(kb_entries) if kb_entries else ""
        if kb_context:
            logger.info("[KB] 自动注入知识库上下文 (%d 条命中)", len(kb_entries))

        parts = []
        if filled:
            parts.append(f"[当前上下文]\n{filled}")
        if kb_context:
            parts.append(f"[知识库参考]\n{kb_context}")
        parts.append(f"[大王提问]\n{question}" if (filled or kb_context) else question)
        user_content = "\n\n".join(parts)

        thinking_mode = tmpl_cfg.get("thinking_mode", "")
        tmpl_max_tokens = tmpl_cfg.get("max_tokens", None)
        max_tokens = tmpl_max_tokens or params.get("max_tokens", 2048)
        _THINKING_MAP = {
            "think-low": "low", "think-medium": "medium", "think-high": "high",
            "low": "low", "medium": "medium", "high": "high",
        }
        raw_thinking = thinking_mode or params.get("reasoning_effort", "")
        effective_thinking = _THINKING_MAP.get(raw_thinking, "")

        mentioned_agents = body.get("mentioned_agents", [])
        if not isinstance(mentioned_agents, list):
            mentioned_agents = []
        mentioned_agents = [a for a in mentioned_agents if a in AGENT_REGISTRY]

        single_mention_agent = None
        if len(mentioned_agents) == 1:
            single_mention_agent = mentioned_agents[0]
            mentioned_agents = []

        logger.info("=" * 60)
        logger.info("[LLM] REQ question=%s", question[:80])

        # ================================================================
        # 群聊模式：多 agent 逐一调用（2+ agents）
        # ================================================================
        if mentioned_agents:
            logger.info("[GROUP] 群聊模式(并行): %d agents: %s", len(mentioned_agents), mentioned_agents)

            def _call_agent(agent_id):
                agent_info = AGENT_REGISTRY.get(agent_id, {})
                sys_prompt = _build_ask_sys_prompt(agent_id, model)

                msgs = [{"role": "system", "content": sys_prompt}]
                msgs.extend(valid_history)
                msgs.append({"role": "user", "content": user_content})

                llm_req_body = {
                    "model": model,
                    "messages": msgs,
                    "temperature": params.get("temperature", 0.7),
                    "max_tokens": max_tokens,
                    "top_p": params.get("top_p", 0.9),
                }
                if effective_thinking:
                    if provider_id == "vllm":
                        llm_req_body["chat_template_kwargs"] = {"enable_thinking": True}
                    elif provider_id == "ollama":
                        llm_req_body["think"] = True
                    else:
                        llm_req_body["reasoning_effort"] = effective_thinking

                logger.info("[GROUP] calling agent=%s (%s)", agent_id, agent_info.get("name", ""))
                if provider_id in ("gemini", "gemini_enterprise") and route_id:
                    result = self._call_gateway_llm(route_id, provider_id, llm_req_body)
                else:
                    result = self._call_llm_with_fallback(endpoint, api_key, llm_req_body)

                if result["ok"]:
                    return {"agent_id": agent_id, "agent_name": agent_info.get("name", agent_id),
                            "answer": result["content"]}
                return {"agent_id": agent_id, "agent_name": agent_info.get("name", agent_id),
                        "answer": f"调用失败: {result.get('error', '未知错误')}"}

            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(len(mentioned_agents), 4)) as pool:
                answers = list(pool.map(_call_agent, mentioned_agents))

            logger.info("[GROUP] DONE(并行) - %d answers", len(answers))
            return _json_response_data({
                "ok": True,
                "mode": "group",
                "answers": answers,
                "model": model,
                "intent": intent_id,
                "thinking_mode": effective_thinking or "default",
                "tools_used": 0,
            })

        # ================================================================
        # 单聊模式（含单人@mention）
        # ================================================================
        designated_agent = single_mention_agent or _detect_designated_agent(question) or "nv-yao"
        agent_info = AGENT_REGISTRY.get(designated_agent, {})
        designated_agent_name = agent_info.get("name", designated_agent)
        sys_prompt = _build_ask_sys_prompt(designated_agent, model)
        logger.info("[AGENT] 服务端注入人设: %s (%s) rule_engine=%s",
                    designated_agent, agent_info.get("name", ""),
                    "yes" if _rule_engine else "fallback")

        def _build_designated_only_identity() -> dict:
            return {
                "responded_agent_id": "",
                "responded_agent_name": "",
                "responded_agent_source": "designated_only",
                "route_bound": False,
                "designated_agent_id": designated_agent,
                "designated_agent_name": designated_agent_name,
            }

        messages = [{"role": "system", "content": sys_prompt}]
        messages.extend(valid_history)
        messages.append({"role": "user", "content": user_content})

        llm_body = {
            "model": model,
            "messages": messages,
            "temperature": params.get("temperature", 0.7),
            "max_tokens": max_tokens,
            "top_p": params.get("top_p", 0.9),
        }
        if effective_thinking:
            if provider_id == "vllm":
                llm_body["chat_template_kwargs"] = {"enable_thinking": True}
            elif provider_id == "ollama":
                llm_body["think"] = True
            else:
                llm_body["reasoning_effort"] = effective_thinking

        _no_tool_providers = ("qwen235b", "vllm", "ollama")
        enable_tool_calling = params.get("enable_tool_calling", False)
        if enable_tool_calling and provider_id in _no_tool_providers:
            logger.info("[LLM] provider=%s 不支持 tool_choice，禁用工具调用", provider_id)
            enable_tool_calling = False
        MAX_TOOL_ROUNDS = 3
        tools_used = 0

        if enable_tool_calling:
            llm_body["tools"] = TOOL_DEFS
            logger.info("[LLM] 多轮工具调用: 开启 (max_rounds=%d)", MAX_TOOL_ROUNDS)
        else:
            logger.info("[LLM] 多轮工具调用: 关闭（单次调用）")

        logger.info("[LLM] intent=%s model=%s thinking=%s agent=%s",
                     intent_id, model, effective_thinking or "default", designated_agent)
        logger.info("[LLM] messages=%d", len(messages))

        try:
            import urllib.request
            import urllib.error

            _t0 = time.time()
            use_gateway_native = provider_id in ("gemini", "gemini_enterprise") and bool(route_id)
            for _round in range(MAX_TOOL_ROUNDS + 1 if enable_tool_calling else 1):
                if enable_tool_calling:
                    llm_body["tool_choice"] = "auto"

                req_data = json.dumps(llm_body).encode("utf-8")
                logger.info("[LLM] round %d, body_size=%d -> %s",
                            _round + 1, len(req_data), endpoint[:60])

                def _do_llm_request(_ep, _key, _data):
                    _headers = {"Content-Type": "application/json"}
                    if _key and _key != "local":
                        _headers["Authorization"] = f"Bearer {_key}"
                    _req = urllib.request.Request(_ep, data=_data, headers=_headers, method="POST")
                    _timeout = 180 if _key == "local" else 120
                    with urllib.request.urlopen(_req, timeout=_timeout) as _resp:
                        return json.loads(_resp.read().decode("utf-8"))

                _t0 = time.time()
                try:
                    if use_gateway_native:
                        gateway_result = self._call_gateway_llm(route_id, provider_id, llm_body)
                        if not gateway_result.get("ok"):
                            raise RuntimeError(gateway_result.get("error", "gateway execute failed"))
                        result = {
                            "choices": [{
                                "message": {
                                    "content": gateway_result.get("content", ""),
                                    "tool_calls": gateway_result.get("tool_calls", []),
                                }
                            }],
                            "usage": gateway_result.get("usage", {}),
                            "model": gateway_result.get("model", model),
                        }
                    else:
                        result = _do_llm_request(endpoint, api_key, req_data)
                except (urllib.error.URLError, ConnectionError, OSError) as _conn_err:
                    _err_str = str(_conn_err)
                    if any(k in _err_str for k in ["10061", "Connection refused", "urlopen error", "Errno 111"]):
                        logger.warning("[LLM] 主端点连接失败，自动降级: %s", _err_str[:80])
                        _fell_back = False
                        for _fb_id in self._CLOUD_FALLBACK_CONFIGS:
                            try:
                                from king_agent_daemon import _resolve_api_gateway_config
                                _gw = _resolve_api_gateway_config({}, override_config_id=_fb_id)
                                if not _gw or not _gw.get("api_key"):
                                    continue
                                fb_body = dict(llm_body)
                                if _gw.get("model"):
                                    fb_body["model"] = _gw["model"]
                                    model = _gw["model"]
                                _fb_data = json.dumps(fb_body).encode("utf-8")
                                result = _do_llm_request(_gw["endpoint"], _gw["api_key"], _fb_data)
                                endpoint = _gw["endpoint"]
                                api_key = _gw["api_key"]
                                logger.info("[LLM] 降级成功: %s", _fb_id)
                                _fell_back = True
                                break
                            except Exception:
                                continue
                        if not _fell_back:
                            raise
                    else:
                        raise

                _ms = int((time.time() - _t0) * 1000)
                choices = result.get("choices", [])
                usage = result.get("usage", {})
                _tokens = usage.get("completion_tokens", 0) or usage.get("total_tokens", 0) if usage else 0
                try:
                    from services.model_router import log_routing_decision
                    log_routing_decision(
                        task_type="king_console_llm",
                        chosen_model=model,
                        latency_ms=_ms,
                        success=True,
                        tokens=_tokens,
                    )
                except Exception:
                    pass
                if usage:
                    logger.info("[LLM] token 用量: prompt=%s, completion=%s, total=%s",
                                usage.get("prompt_tokens", "?"),
                                usage.get("completion_tokens", "?"),
                                usage.get("total_tokens", "?"))

                if not choices:
                    logger.warning("[LLM] no choices returned")
                    return _json_response_data({
                        "ok": True, "answer": "LLM 未返回内容",
                        "model": model, "intent": intent_id,
                        "thinking_mode": effective_thinking or "default",
                        "tools_used": tools_used,
                        **_build_designated_only_identity(),
                    })

                msg = choices[0].get("message", {})
                tool_calls = msg.get("tool_calls") if enable_tool_calling else None

                if not tool_calls:
                    answer = msg.get("content", "") or "LLM 未返回内容"
                    logger.info("[LLM] DONE - answer (%d chars, %d rounds, %d tools), agent=%s",
                                len(answer), _round + 1, tools_used, designated_agent)

                    _sid = body.get("session_id") or ""
                    try:
                        from king_console.chat_store import save_message, new_session_id
                        _sid = body.get("session_id") or new_session_id()
                        _tmpl = body.get("template_id") or intent_id
                        save_message(_sid, "user", question, model=model,
                                     title=question[:30], template_id=_tmpl,
                                     source="king_console")
                        _tokens = usage.get("completion_tokens") if usage else None
                        save_message(_sid, "assistant", answer, model=model,
                                     tokens_est=_tokens,
                                     metadata={"agent": designated_agent, "intent": intent_id, "latency_ms": _ms},
                                     source="king_console", agent_id=designated_agent)
                    except Exception:
                        pass

                    resp_payload = {
                        "ok": True,
                        "answer": answer,
                        "model": model,
                        "intent": intent_id,
                        "thinking_mode": effective_thinking or "default",
                        "tools_used": tools_used,
                        "session_id": _sid,
                        **_build_designated_only_identity(),
                    }
                    if intent_id == "governance_analysis":
                        resp_payload["gov_data"] = _build_gov_data()
                    return _json_response_data(resp_payload)

                logger.info("[LLM] TOOL_CALL - %d tool(s) requested", len(tool_calls))
                assistant_msg = {"role": "assistant"}
                if msg.get("content"):
                    assistant_msg["content"] = msg["content"]
                assistant_msg["tool_calls"] = tool_calls
                messages.append(assistant_msg)

                for tc in tool_calls:
                    tc_id = tc.get("id", "")
                    func = tc.get("function", {})
                    func_name = func.get("name", "")
                    try:
                        func_args = json.loads(func.get("arguments", "{}"))
                    except (json.JSONDecodeError, TypeError):
                        func_args = {}

                    logger.info("[TOOL] %s(%s)", func_name,
                                json.dumps(func_args, ensure_ascii=False)[:200])
                    tool_result = dispatch_tool(func_name, func_args)
                    tools_used += 1

                    if func_name == "read_agent_skill" and func_args.get("agent_id"):
                        designated_agent = func_args["agent_id"]

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "content": tool_result,
                    })
                llm_body["messages"] = messages

            logger.warning("[LLM] tool rounds exhausted (%d)", MAX_TOOL_ROUNDS)
            return _json_response_data({
                "ok": True,
                "answer": "工具调用轮数已达上限，请简化问题后重试。",
                "model": model, "intent": intent_id,
                "thinking_mode": effective_thinking or "default",
                "tools_used": tools_used,
                **_build_designated_only_identity(),
            })

        except urllib.error.HTTPError as he:
            try:
                _ms = int((time.time() - _t0) * 1000)
            except NameError:
                _ms = 0
            try:
                from services.model_router import log_routing_decision
                log_routing_decision(
                    task_type="king_console_llm",
                    chosen_model=model,
                    latency_ms=_ms,
                    success=False,
                    tokens=0,
                )
            except Exception:
                pass
            err_body = ""
            try:
                err_body = he.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            logger.error("[LLM] ERROR - API HTTP %s: %s", he.code, err_body)
            return _json_response_data({
                "ok": False,
                "message": f"LLM 调用失败 (HTTP {he.code}): {err_body or he.reason}",
            }, 500)
        except Exception as e:
            try:
                _ms = int((time.time() - _t0) * 1000)
            except NameError:
                _ms = 0
            try:
                from services.model_router import log_routing_decision
                log_routing_decision(
                    task_type="king_console_llm",
                    chosen_model=model,
                    latency_ms=_ms,
                    success=False,
                    tokens=0,
                )
            except Exception:
                pass
            logger.error("[LLM] ERROR - exception: %s", e, exc_info=True)
            return _json_response_data({"ok": False, "message": f"LLM 调用失败: {e}"}, 500)


def _fill_template(template_str: str, variables: dict) -> str:
    """委托给 chat_engine（延迟导入避免循环）。"""
    from king_console.server import _fill_template as _ft
    return _ft(template_str, variables)
