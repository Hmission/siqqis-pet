"""LLM 调用 + 报告模块。"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from . import BASE_DIR, DATA_DIR, KING_DIR, SUGGESTIONS_DIR, logger
from .config import load_king_config
from services.model_usage_observability import input_fingerprint, result_observation


def _get_sub_brain_model() -> str:
    """副脑模型默认值（单一源：config.sub_brain）。"""
    try:
        from config.sub_brain import SUB_BRAIN_MODEL
        return SUB_BRAIN_MODEL
    except ImportError:
        return "Qwen3.5-122B-A10B-GPTQ-Int4"


__siqqis_core_manifest__ = {
    "dimension": "dual_brain",
    "capabilities": [
        {
            "id": "daemon_llm_caller",
            "type": "function",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "daemon/llm.py"},
            "upstream": ["services/model_router.py"],
            "downstream": ["data/model_usage_unified.jsonl"],
        }
    ]
}

# MoE v4 任务→模型路由：所有开发任务 → 副脑
TASK_MODEL_ROUTING: Dict[str, str] = {
    "system_status": "sub_brain",
    "general_chat": "sub_brain",
    "risk_alert": "sub_brain",
    "governance_analysis": "sub_brain",
    "code_health": "sub_brain",
    "evolution_suggest": "sub_brain",
    "task_planning": "sub_brain",
    "code_change": "sub_brain",
    "pipeline_task": "sub_brain",
}

# B4 失败追踪计数器
_b4_fail_counts: Dict[str, int] = {}
_LLM_RUNTIME_HEALTH_FILE = KING_DIR / "llm_runtime_health.json"


def _write_llm_runtime_health(status: str, reason: str, *, detail: str = "", model: str = "") -> None:
    try:
        _LLM_RUNTIME_HEALTH_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "status": status,
            "reason": reason,
            "detail": detail[:300],
            "model": model,
        }
        with open(_LLM_RUNTIME_HEALTH_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _canonical_config_id(config_id: str) -> str:
    """将路由别名统一映射为真实 API Gateway config_id。"""
    raw = (config_id or "").strip()
    if not raw:
        return ""
    try:
        from services.model_router import resolve_config_id

        return resolve_config_id(raw) or raw
    except Exception:
        return raw


def _resolve_public_model_config() -> Optional[Dict]:
    """Standalone model config for public/siqqis engine (no api_gateway)."""
    endpoint = os.environ.get("SIQQIS_MODEL_ENDPOINT", "").strip()
    model = os.environ.get("SIQQIS_MODEL_NAME", "").strip()
    if not endpoint or not model:
        return None
    api_key = os.environ.get("SIQQIS_MODEL_API_KEY", "").strip()
    provider_id = os.environ.get("SIQQIS_MODEL_PROVIDER", "openai_compatible").strip() or "openai_compatible"
    is_local = provider_id in ("ollama", "vllm") or not api_key
    base = endpoint.rstrip("/")
    if any(part in base for part in ("/chat/completions", "/responses", "/images/", "/contents/")):
        url = base
    elif base.endswith("/v1") or "/v1/" in base:
        url = f"{base}/chat/completions"
    else:
        url = f"{base}/v1/chat/completions"
    return {
        "api_key": api_key or "local",
        "endpoint": url,
        "model": model,
        "source": "siqqis_env",
        "provider_id": provider_id,
        "is_local": is_local,
    }


def _resolve_api_gateway_config(config: Dict, override_config_id: str = "") -> Optional[Dict]:
    """从 API Gateway 解析 LLM 配置（api_config_id → endpoint + model）。

    本地模型（ollama/vllm）无需 api_key，自动构造 OpenAI 兼容端点。
    """
    api_config_id = _canonical_config_id(override_config_id or config.get("api_config_id", ""))
    if not api_config_id:
        return None
    try:
        from api_gateway.config import get_config_manager
        cm = get_config_manager()
        provider_config = cm.get_config(api_config_id)
        if not provider_config:
            public = _resolve_public_model_config()
            if public:
                return public
            logger.warning("API Gateway 配置不存在: %s", api_config_id)
            return None
        creds = cm.resolve_credentials(api_config_id)
        provider_id = provider_config.provider_id
        is_local = provider_id in ("ollama", "vllm")

        api_key = creds.get("api_key", "")
        if not api_key and not is_local:
            logger.warning("API Gateway 凭证为空: %s", api_config_id)
            return None

        base = (creds.get("endpoint") or provider_config.endpoint or "").rstrip("/")
        if not base:
            endpoint = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
        elif "/chat/completions" in base or "/responses" in base or "/images/" in base or "/contents/" in base:
            endpoint = base
        elif provider_id in ("qwen235b", "sub_brain") and base.endswith("/msv1"):
            endpoint = f"{base[:-5]}/v1/chat/completions"
        elif base.endswith("/v1") or "/v1/" in base:
            endpoint = f"{base}/chat/completions"
        else:
            endpoint = f"{base}/v1/chat/completions"

        model = creds.get("model_id") or provider_config.default_model or ""
        raw_router = (override_config_id or config.get("api_config_id", "")).strip()
        if raw_router in ("qwen3-32b", "qwen25-coder-32b"):
            try:
                from services.model_router import resolve_model_name

                model = resolve_model_name(raw_router)
            except Exception:
                pass
        return {
            "api_key": api_key or "local",
            "endpoint": endpoint,
            "model": model,
            "source": "api_gateway",
            "provider_id": provider_id,
            "is_local": is_local,
        }
    except ImportError:
        public = _resolve_public_model_config()
        if public:
            return public
        # 2026-09-05 P2 废兜底（审计 D5-1）：api_gateway 实体缺失不再静默降级假凭证，
        # 显式失败写健康文件，断链当轮暴露而非装死数小时。
        _msg = f"API 配置中心实体缺失(api_gateway ImportError)，config_id={api_config_id}"
        logger.error("[LLM] fail-fast: %s", _msg)
        _write_llm_runtime_health("degraded", "config_center_missing", detail=_msg)
        raise RuntimeError(_msg) from None
    except RuntimeError:
        raise
    except Exception as e:
        # 配置中心在但解析异常：不降级，上报后由调用方决定
        _msg = f"API Gateway 解析失败 config_id={api_config_id}: {e}"
        logger.error("[LLM] fail-fast: %s", _msg)
        _write_llm_runtime_health("degraded", "config_resolve_failed", detail=_msg)
        raise RuntimeError(_msg) from e


def _normalize_usage(result: Dict[str, Any], is_responses_api: bool) -> Dict[str, Any]:
    """从供应商响应里抽真实用量（无网络、纯函数、可单测）。

    旧行为：本文件 line 305 已拿到完整 usage，却只取 completion_tokens 做健康统计，
    prompt_tokens / cached_tokens 就地丢弃——上游有真值、下游只能用估算，典型半接线。

    三态硬要求：cached 拿不到时保持 **None**（未上报），不得写成 0；
    0 与 None 在成本口径里是两件事（未命中 vs 没上报）。
    """
    usage = result.get("usage") or {}
    if not isinstance(usage, dict):
        usage = {}

    if is_responses_api:
        prompt = usage.get("input_tokens")
        completion = usage.get("output_tokens")
        details = usage.get("input_tokens_details")
    else:
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        details = usage.get("prompt_tokens_details")

    cached: Optional[int] = None
    if isinstance(details, dict):
        for key in ("cached_tokens", "cache_read_input_tokens", "cache_position_count"):
            if isinstance(details.get(key), int):
                cached = details[key]
                break
    if cached is None and isinstance(usage.get("cache_read_input_tokens"), int):
        cached = usage["cache_read_input_tokens"]

    total = usage.get("total_tokens")
    if not isinstance(total, int) and isinstance(prompt, int) and isinstance(completion, int):
        total = prompt + completion

    return {
        "prompt_tokens": prompt if isinstance(prompt, int) else None,
        "completion_tokens": completion if isinstance(completion, int) else None,
        "total_tokens": total if isinstance(total, int) else None,
        "cached_tokens": cached,
    }


def _record_usage_to_ledger(
    usage: Dict[str, Any],
    model: str,
    duration_ms: int,
    provider: str = "",
    *,
    purpose: str = "daemon_llm",
    input_fp: str | None = None,
    result_telemetry: Dict[str, Any] | None = None,
) -> None:
    """把真实用量落进统一账本 ``data/model_usage.jsonl``（R4，2026-09-15）。

    为何必须在这一层写：daemon 的 LLM 调用是直连 HTTP，不经 `ModelGateway.chat`，
    所以该账本此前只有 ModelGateway 调用方的行 —— **产品主干的用量是空的**，
    成本口径因此只能靠估算。本函数把 provider 上报的真值补进去。

    两个诚实约束：
    - 只有调用方未传 ``usage_out``（即自己未记账）时才写，避免与 ModelGateway 双边重复计数；
    - provider 什么都没报时不写空行冒充（宁缺勿假）。
    """
    if usage.get("prompt_tokens") is None and usage.get("completion_tokens") is None:
        return
    try:
        from scripts.model.model_gateway import _append_usage_log
    except Exception as exc:  # 账本写入口不可用不得影响回复
        logger.warning("用量账本写入入口不可用（不影响回复）: %s: %s", type(exc).__name__, exc)
        return
    _append_usage_log(
        {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "task_type": "daemon_llm",
            "model": model,
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "cached_tokens": usage.get("cached_tokens"),
            "usage_source": "provider",
            "duration_ms": duration_ms,
            "provider": provider,
            "role": "daemon",
            "purpose": purpose,
            "input_fingerprint": input_fp,
            **dict(result_telemetry or {}),
        }
    )


def _call_llm(prompt: str, system_prompt: str = "", config: Optional[Dict] = None,
              thinking_mode: str = "", max_tokens_override: Optional[int] = None,
              override_config_id: str = "",
              usage_out: Optional[Dict[str, Any]] = None,
              purpose: str = "daemon_llm") -> str:
    """调用 LLM API。支持云端和本地模型（Ollama/vLLM）。

    路由优先级：override_config_id > config.api_config_id > 直接配置。
    本地模型自动适配 vLLM chat_template_kwargs 思考模式。

    usage_out：传入一个 dict 就会被填上**供应商真实用量**（含 cached_tokens）。
    签名仍返回 str，所以对全部现有调用方零破坏；不传就不多算一步。
    """
    if config is None:
        config = load_king_config()

    gw = _resolve_api_gateway_config(config, override_config_id=override_config_id)
    if gw:
        api_key = gw["api_key"]
        endpoint = gw["endpoint"]
        model = gw.get("model") or config.get("llm_model") or _get_sub_brain_model()
        provider_id = gw.get("provider_id", "")
        is_local = gw.get("is_local", False)
        logger.debug("LLM via API Gateway: %s (model=%s, provider=%s)",
                     override_config_id or config.get("api_config_id"), model, provider_id)
    else:
        api_key = config.get("llm_api_key", "")
        if not api_key:
            _write_llm_runtime_health(
                "degraded",
                "credentials_missing",
                detail="直接配置和 API Gateway 均无可用凭证",
            )
            raise ValueError("LLM API Key 未配置（直接配置和API Gateway均无可用凭证）")
        endpoint = config.get("llm_endpoint",
                              "https://ark.cn-beijing.volces.com/api/v3/chat/completions")
        model = config.get("llm_model") or _get_sub_brain_model()
        provider_id = ""
        is_local = False

    params = config.get("llm_params", {})

    is_responses_api = "/responses" in endpoint

    if is_responses_api:
        input_items = []
        if system_prompt:
            input_items.append({"role": "system", "content": [{"type": "input_text", "text": system_prompt}]})
        input_items.append({"role": "user", "content": [{"type": "input_text", "text": prompt}]})
        body: dict = {
            "model": model,
            "input": input_items,
            "temperature": params.get("temperature", 0.7),
            "max_output_tokens": max_tokens_override or params.get("max_tokens", 2048),
            "top_p": params.get("top_p", 0.9),
        }
    else:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        body = {
            "model": model,
            "messages": messages,
            "temperature": params.get("temperature", 0.7),
            "max_tokens": max_tokens_override or params.get("max_tokens", 2048),
            "top_p": params.get("top_p", 0.9),
        }

    _THINKING_MAP = {
        "think-low": "low", "think-medium": "medium", "think-high": "high",
        "low": "low", "medium": "medium", "high": "high",
    }
    raw_thinking = thinking_mode or params.get("reasoning_effort", "")
    effective_thinking = _THINKING_MAP.get(raw_thinking, "")

    if effective_thinking:
        if provider_id == "vllm":
            enable = effective_thinking in ("low", "medium", "high")
            body["chat_template_kwargs"] = {"enable_thinking": enable}
        elif provider_id == "ollama":
            body["think"] = effective_thinking in ("low", "medium", "high")
        elif provider_id not in ("doubao", "doubao_enterprise", "gemini", "gemini_enterprise"):
            body["reasoning_effort"] = effective_thinking

    timeout = 180 if is_local else 120

    import urllib.request
    import urllib.error

    def _build_request(active_api_key: str) -> urllib.request.Request:
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if active_api_key and active_api_key != "local":
            headers["Authorization"] = f"Bearer {active_api_key}"
        return urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )

    t0 = time.time()
    retried_after_auth_refresh = False
    while True:
        try:
            req = _build_request(api_key)
            resp_obj = urllib.request.urlopen(req, timeout=timeout)
            break
        except urllib.error.HTTPError as he:
            if (
                he.code in (401, 403)
                and gw
                and not retried_after_auth_refresh
            ):
                refreshed = _resolve_api_gateway_config(config, override_config_id=override_config_id)
                refreshed_key = (refreshed or {}).get("api_key", "")
                if refreshed_key and refreshed_key != api_key:
                    api_key = refreshed_key
                    retried_after_auth_refresh = True
                    logger.warning("LLM 鉴权失败后已刷新配置中心凭证并重试一次")
                    continue
            ms = int((time.time() - t0) * 1000)
            try:
                from services.model_router import log_routing_decision
                log_routing_decision(
                    task_type="daemon_llm",
                    chosen_model=model,
                    latency_ms=ms,
                    success=False,
                    tokens=0,
                    provider=provider_id,
                    source="daemon.llm",
                    error=f"HTTP {he.code}",
                )
            except Exception:
                pass
            err_body = ""
            try:
                err_body = he.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            reason = "key_auth_failed" if he.code in (401, 403) else "http_error"
            _write_llm_runtime_health("degraded", reason, detail=f"HTTP {he.code}: {err_body}", model=model)
            logger.error("LLM API HTTP %s: %s (model=%s, endpoint=%s, thinking=%s)",
                        he.code, err_body, model, endpoint, effective_thinking or "none")
            raise
        except urllib.error.URLError as ue:
            _write_llm_runtime_health("degraded", "network_error", detail=str(ue), model=model)
            raise
    with resp_obj:
        result = json.loads(resp_obj.read().decode("utf-8"))

    ms = int((time.time() - t0) * 1000)
    input_fp = input_fingerprint(prompt, system_prompt)
    result_payload = result.get("output") if is_responses_api else result.get("choices", result)
    result_telemetry = result_observation(purpose, json.dumps(result_payload, ensure_ascii=False, sort_keys=True))
    if usage_out is not None:
        try:
            usage_out.update(_normalize_usage(result, is_responses_api))
        except Exception as exc:  # 用量透传不得影响主链路，但也不能静默：至少留痕
            logger.warning("usage_out 归一化失败（不影响回复）: %s: %s", type(exc).__name__, exc)
    else:
        # 调用方未自己记账 → 由本层把真值落进统一账本（R4）。
        # 失败不得影响回复主链路，但必须出声。
        try:
            _record_usage_to_ledger(
                _normalize_usage(result, is_responses_api), model, ms, provider_id,
                purpose=purpose, input_fp=input_fp, result_telemetry=result_telemetry,
            )
        except Exception as exc:
            logger.warning("用量账本落行失败（不影响回复）: %s: %s", type(exc).__name__, exc)
    tokens_out = 0
    if not is_responses_api:
        usage = result.get("usage", {})
        tokens_out = usage.get("completion_tokens", 0) or usage.get("total_tokens", 0)
    else:
        output = result.get("output", [])
        for item in output:
            for c in item.get("content", []):
                if c.get("type") == "output_text":
                    tokens_out += len(c.get("text", "")) // 4
                    break
    try:
        from services.model_router import log_routing_decision
        log_routing_decision(
            task_type="daemon_llm",
            chosen_model=model,
            latency_ms=ms,
            success=True,
            tokens=tokens_out,
            provider=provider_id,
            source="daemon.llm",
                extra={"purpose": purpose, "input_fingerprint": input_fp, **result_telemetry},
        )
    except Exception:
        pass
    _write_llm_runtime_health("ok", "healthy", model=model)

    if is_responses_api:
        output = result.get("output", [])
        for item in output:
            content = item.get("content", [])
            for c in content:
                if c.get("type") == "output_text":
                    return c.get("text", "")
        return ""
    else:
        choices = result.get("choices", [])
        if choices:
            raw = choices[0].get("message", {}).get("content", "")
            if provider_id == "vllm" and "<think>" in raw:
                import re
                m = re.search(r"</think>\s*(.*)", raw, re.DOTALL)
                return m.group(1).strip() if m else raw
            return raw
        return ""


def _has_llm_available(config: Optional[Dict] = None) -> bool:
    """检查是否有可用的 LLM（直接配置或 API Gateway 本地模型均可）。"""
    if config is None:
        config = load_king_config()
    if config.get("llm_api_key"):
        return True
    try:
        gw = _resolve_api_gateway_config(config)
    except RuntimeError:
        if os.environ.get("SIQQIS_STANDALONE") == "1":
            logger.warning("SIQQIS_STANDALONE: 模型未配置，生命服务以降级模式启动")
            return False
        raise
    return gw is not None


def _task_evolution_suggest(payload: Dict) -> Dict:
    """进化建议：使用模板提示词调用 LLM 分析系统治理状态。KING-CFG-3 降级。"""
    from .tasks import _load_prompts_config
    from .health import _write_king_outbox_message, _api_degraded_response

    config = load_king_config()
    if not _has_llm_available(config):
        return _api_degraded_response("LLM 未配置（无 API Key 且无本地模型）")

    # ── 加载提示词配置 ──
    prompts_cfg = _load_prompts_config()

    # ── 收集上下文 ──
    system_state = {}
    try:
        from scripts.agent.agent_inbox_utils import read_system_state

        system_state = read_system_state()
    except Exception as e:
        logger.warning("llm read_system_state: %s", e)
    gov_check = {}
    gov_file = DATA_DIR / "governance" / "latest_check.json"
    if gov_file.exists():
        try:
            with open(gov_file, "r", encoding="utf-8") as f:
                gov_check = json.load(f)
        except Exception:
            pass

    # ── 使用模板或回退到内置提示词 ──
    templates = prompts_cfg.get("templates", {})
    tmpl = templates.get("evolution_suggest", {})
    sys_prompt = prompts_cfg.get("system_prompt", "")
    thinking_mode = tmpl.get("thinking_mode", "")
    tmpl_max_tokens = tmpl.get("max_tokens", None)

    if tmpl.get("template"):
        # 填充模板变量
        context_json = json.dumps({
            "system_state": system_state,
            "latest_governance_check": gov_check,
        }, ensure_ascii=False, indent=2)
        variables = {
            "system_state_json": context_json[:3000],
            "metrics_history": json.dumps(
                system_state.get("metrics_history", [])[-5:],
                ensure_ascii=False, indent=2
            ) if system_state.get("metrics_history") else "暂无",
            "over_limit_count": str(len(system_state.get("files_over_limit", []))),
            "score": str(system_state.get("governance_score", "未知")),
        }
        prompt = tmpl["template"]
        for key, value in variables.items():
            prompt = prompt.replace("{{" + key + "}}", value)
    else:
        # 回退到内置提示词
        sys_prompt = (
            "你是大王智能体守护进程的分析引擎。分析系统治理状态并给出改进建议。\n"
            "规则: 1)分析governance_score和各检查项 2)给出≤5条建议 "
            "3)每条含issue/action/priority(高|中|低) "
            '4)输出JSON:{"suggestions":[{"issue":"...","action":"...","priority":"高|中|低"}]}'
        )
        context = json.dumps({
            "system_state": system_state,
            "latest_governance_check": gov_check,
        }, ensure_ascii=False, indent=2)
        prompt = f"分析以下系统状态并给出进化建议：\n\n{context}"

    try:
        route_id = TASK_MODEL_ROUTING.get("evolution_suggest", "")
        response = _call_llm(prompt, sys_prompt, config,
                             thinking_mode=thinking_mode,
                             max_tokens_override=tmpl_max_tokens,
                             override_config_id=route_id,
                             purpose="evolution_suggest")
        try:
            suggestions = json.loads(response)
        except json.JSONDecodeError:
            suggestions = {"raw_response": response}
        SUGGESTIONS_DIR.mkdir(parents=True, exist_ok=True)
        fname = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_evolution.json"
        with open(SUGGESTIONS_DIR / fname, "w", encoding="utf-8") as f:
            json.dump({
                "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "model": config.get("llm_model"),
                "thinking_mode": thinking_mode,
                "suggestions": suggestions,
                "context_snapshot": {
                    "governance_score": system_state.get("governance_score"),
                    "files_over_limit": len(system_state.get("files_over_limit", [])),
                },
            }, f, ensure_ascii=False, indent=2)
        _write_king_outbox_message(
            title="进化建议已生成",
            body="守护进程 LLM 已分析系统状态并生成建议，请到控制台查看。",
            priority="normal",
        )
        logger.info("进化建议已生成: %s (thinking=%s)", fname, thinking_mode or "default")
        return {"status": "completed", "data": suggestions}
    except Exception as e:
        logger.error("进化建议生成失败: %s", e)
        return _api_degraded_response(f"LLM 调用失败: {e}")


def _b4_track_failure(func_name: str) -> None:
    """B4失败追踪：连续失败3次写入收件箱告警。"""
    from .health import _write_king_outbox_message

    _b4_fail_counts[func_name] = _b4_fail_counts.get(func_name, 0) + 1
    if _b4_fail_counts[func_name] >= 3:
        _write_king_outbox_message(
            title=f"B4告警: {func_name} 连续失败{_b4_fail_counts[func_name]}次",
            body=f"守护进程函数 {func_name} 连续失败{_b4_fail_counts[func_name]}次，可能LLM服务不可用",
            priority="high"
        )
        logger.warning("B4 %s 连续失败 %d 次", func_name, _b4_fail_counts[func_name])


def _b4_reset_failure(func_name: str) -> None:
    _b4_fail_counts[func_name] = 0


def _llm_governance_report() -> None:
    """B4d: 用本地8b生成简短治理报告并写入收件箱。"""
    from .health import _write_king_outbox_message

    try:
        gov_file = DATA_DIR / "governance" / "cursor_health.json"
        if not gov_file.exists():
            return
        gov_data = json.loads(gov_file.read_text(encoding="utf-8"))
        score = gov_data.get("score", "?")
        checks = gov_data.get("checks", [])
        failed = [c for c in checks if not c.get("passed", True)]
        if not failed:
            return
        prompt = f"治理分{score}/100，{len(failed)}项失败: {', '.join(c.get('name','?') for c in failed[:5])}。用1-2句中文总结风险和建议。"
        config = load_king_config()
        result = _call_llm(
            prompt, system_prompt="你是系统治理分析员，简洁回复。", config=config,
            purpose="governance_report",
        )
        if result and result.get("reply"):
            _write_king_outbox_message(
                title=f"治理日报: {score}分",
                body=result["reply"],
                priority="normal"
            )
            logger.info("B4d: 治理报告已写入收件箱")
            _b4_reset_failure("governance_report")
        else:
            _b4_track_failure("governance_report")
    except Exception as e:
        logger.debug("llm_governance_report: %s", e)
        _b4_track_failure("governance_report")


def _llm_commit_suggestion() -> None:
    """B4e: 检查未提交文件，用8b生成commit建议写入收件箱。"""
    from .health import _write_king_outbox_message

    try:
        import subprocess
        result = subprocess.run(
            ["git", "diff", "--stat", "--cached"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=15,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        diff_stat = result.stdout.strip()
        if not diff_stat:
            result = subprocess.run(
                ["git", "status", "--porcelain"],
                capture_output=True,
                text=True,
                cwd=str(BASE_DIR),
                timeout=15,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            status = result.stdout.strip()
            if not status or len(status.split("\n")) < 3:
                return
            diff_stat = f"未暂存变更:\n{status[:500]}"
        prompt = f"以下是git变更摘要:\n{diff_stat[:800]}\n用1-2句中文生成commit message建议。"
        config = load_king_config()
        llm_result = _call_llm(
            prompt, system_prompt="你是代码提交助手，生成简洁的commit message。", config=config,
            purpose="commit_suggestion",
        )
        if llm_result and llm_result.get("reply"):
            _write_king_outbox_message(
                title="Commit建议",
                body=llm_result["reply"],
                priority="low"
            )
            logger.info("B4e: Commit建议已写入收件箱")
            _b4_reset_failure("commit_suggestion")
        else:
            _b4_track_failure("commit_suggestion")
    except Exception as e:
        logger.debug("llm_commit_suggestion: %s", e)
        _b4_track_failure("commit_suggestion")


def _llm_chain_daily_summary() -> None:
    """B4f: 汇总今日执行链路日志，用8b生成日报。"""
    from .health import _write_king_outbox_message

    try:
        chain_dir = DATA_DIR / "chain_logs"
        if not chain_dir.exists():
            return
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        today_entries = []
        for f in sorted(chain_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]:
            for line in f.read_text(encoding="utf-8").strip().split("\n"):
                try:
                    entry = json.loads(line)
                    if entry.get("ts", "").startswith(today):
                        today_entries.append(entry)
                except Exception:
                    continue
        if len(today_entries) < 2:
            return
        summary_input = ""
        for e in today_entries[:20]:
            summary_input += f"- {e.get('event','?')} {e.get('agent_name','?')} {e.get('status','?')}\n"
        prompt = f"今日执行链路({len(today_entries)}条):\n{summary_input[:600]}\n用2-3句中文总结今天的工作成果和效率。"
        config = load_king_config()
        result = _call_llm(
            prompt, system_prompt="你是项目管理助手，简洁总结当日工作。", config=config,
            purpose="chain_daily_summary",
        )
        if result and result.get("reply"):
            _write_king_outbox_message(
                title=f"执行链日报 {today}",
                body=result["reply"],
                priority="low"
            )
            logger.info("B4f: 执行链日报已写入收件箱")
            _b4_reset_failure("chain_summary")
            try:
                import httpx

                # 2026-12-12 链路修复 D-1：原硬编码 http://localhost:8888——那是“包外生命服务”，
                # 发行包里不存在，这条推送在干净设备上必然失败。改为**本进程自己的控制台端口**
                # （daemon 用 start_console() 在 console_port 上就承载着同一个 app），
                # 不再假定任何外部服务在监听（报错不是兜底：这里只有一个自己人）。
                _console_port = int(load_king_config().get("console_port", 8099))
                _r = httpx.post(
                    f"http://127.0.0.1:{_console_port}/api/siqqis/kernel-events/push",
                    json={
                        "level": "info",
                        "message": f"执行链日报: {result['reply'][:80]}",
                    },
                    timeout=5,
                )
                if _r.status_code >= 400:
                    logger.warning("B4f: kernel-events push HTTP %s", _r.status_code)
            except Exception as _push_err:
                logger.warning("B4f: kernel-events push failed: %s", _push_err)
        else:
            _b4_track_failure("chain_summary")
    except Exception as e:
        logger.debug("llm_chain_summary: %s", e)
        _b4_track_failure("chain_summary")
