"""
本地/远端 LLM 统一客户端（MoE 双脑）

- 副脑：`SUB_BRAIN_*`（现=qwen3.8-flash · 百炼；模型由 config.sub_brain + 配置中心 config_id 定）
- 小脑：`CEREBELLUM_*`（现=qwen3.8-flash · 百炼）

命名铁律（ADR-0376/0378）：以角色（副脑/小脑）为规范名，**不得再把具体模型名（如旧 122B）当角色别称写进代码**；
真需具体模型处由配置中心单一真源解出。历史：副脑曾用 122B/zensign、小脑曾用 Qwen3-Coder-Next 80B/9701（已退役为旧卡）。

降级链：副脑 → Gemini(企业) → 豆包2.0。小脑直调不参与该链。

持久化 httpx.AsyncClient 复用 TCP 连接。MoE 服务层通过本模块调用。
"""

import os
import json
import re
import time
import logging
import asyncio
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

import httpx

# 独立脚本直接 import 本模块时也必须先加载 .env，否则 API Gateway 会读到本地
# data/gateway/configs.json 的旧凭证，而不是 NAS 上的有效配置中心。
try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:
    pass

from services.model_router import log_routing_decision

logger = logging.getLogger(__name__)

__siqqis_core_manifest__ = {
    "dimension": "dual_brain",
    "capabilities": [
        {
            "id": "local_llm_unified_client",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "services/local_llm_client.py"},
            "upstream": ["api_gateway/config/__init__.py"],
            "downstream": ["data/model_usage_unified.jsonl"],
        }
    ],
}

# ── 副脑/小脑配置（单一源：config.sub_brain） ──────────────────
from config.sub_brain import (
    SUB_BRAIN_MODEL,
    SUB_BRAIN_CONFIG_ID,
    SUB_BRAIN_BASE_URL,
    SUB_BRAIN_TASK_BACKEND,
    SUB_BRAIN_UPGRADE_TARGET,
    SUB_BRAIN_TIMEOUT,
    CEREBELLUM_MODEL,
    CEREBELLUM_CONFIG_ID,
    CEREBELLUM_BASE_URL,
    CEREBELLUM_TIMEOUT,
)

VLLM_GENERAL_BASE = os.environ.get("OLLAMA_BASE_URL", CEREBELLUM_BASE_URL)
VLLM_CODER_BASE = os.environ.get("VLLM_BASE_URL", "http://39.96.187.73:9702")
OLLAMA_BASE = VLLM_GENERAL_BASE
SUB_BRAIN_REMOTE_BASE = SUB_BRAIN_BASE_URL
DEFAULT_TIMEOUT = int(os.environ.get("LOCAL_LLM_VLLM_TIMEOUT", "180"))
SUB_BRAIN_REMOTE_TIMEOUT = SUB_BRAIN_TIMEOUT

# 2026-09-06 评分体检（ADR-0376 L9）：本文件曾有四处各自拼 endpoint，其中小脑（GENERAL）
# 那条无条件追加 `/v1`，而它的 base 已带 `/compatible-mode/v1` → 双 `/v1/` 恒 404，
# 表现为“复盘洞察永为空”的静默降级。endpoint 归一改走 utils.llm_endpoint 单一实现。
from utils.llm_endpoint import chat_completions_url  # noqa: E402
QWEN_SECONDARY_TIMEOUT = int(os.environ.get("LOCAL_LLM_SECONDARY_TIMEOUT", "10"))
DOUBAO_FALLBACK_TIMEOUT = int(os.environ.get("LOCAL_LLM_DOUBAO_TIMEOUT", "15"))
LOCAL_RUNTIME_SUB_BRAIN_WARN_PROMPT_TOKENS = int(
    os.environ.get(
        "LOCAL_RUNTIME_SUB_BRAIN_WARN_PROMPT_TOKENS",
        os.environ.get("LOCAL_RUNTIME_122B_WARN_PROMPT_TOKENS", "4000"),
    )
)
LOCAL_RUNTIME_CEREBELLUM_WARN_PROMPT_TOKENS = int(
    os.environ.get(
        "LOCAL_RUNTIME_CEREBELLUM_WARN_PROMPT_TOKENS",
        str(LOCAL_RUNTIME_SUB_BRAIN_WARN_PROMPT_TOKENS),
    )
)
MODEL_CLIENT_TRUST_ENV = os.environ.get("SIQQIS_MODEL_CLIENT_TRUST_ENV", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
SUB_BRAIN_CEREBELLUM_FALLBACK = os.environ.get(
    "SIQQIS_SUB_BRAIN_CEREBELLUM_FALLBACK",
    "1",
).strip().lower() not in {"0", "false", "no", "off"}

PRIMARY_MODEL = SUB_BRAIN_MODEL
SECONDARY_MODEL = os.environ.get("LOCAL_LLM_SECONDARY_MODEL", CEREBELLUM_MODEL)
PRIMARY_CONFIG_ID = SUB_BRAIN_CONFIG_ID
SECONDARY_CONFIG_ID = os.environ.get("LOCAL_LLM_SECONDARY_CONFIG_ID", CEREBELLUM_CONFIG_ID)
GEMINI_FALLBACK_IDS = [
    s.strip()
    for s in os.environ.get(
        "LOCAL_LLM_GEMINI_CONFIG_IDS",
        "gemini-enterprise-llm-pro,gemini_enterprise_1773510200000,gemini_enterprise_1770432829663",
    ).split(",")
    if s.strip()
]

# ────────────────────────────────────────────────────────────────────────────
# per-loop 单例（修 cerebellum_health.subbrain_coach 的 asyncio 跨 loop bug）
#
# 旧实现把 httpx.AsyncClient 作为模块级全局单例；在 sync→async 桥接路径
# （call_*_sync → asyncio.run）下，client 在第一次 asyncio.run 里被创建，
# 内部 anyio.Event 绑到那个 loop；之后每次 asyncio.run() 都新建 loop，
# 老 client 被跨 loop 复用 → 抛 "<asyncio.Event ...> is bound to a
# different event loop"，导致 subbrain_coach 成功率稳定跌到 ~0.80。
#
# 修法：per-loop 字典，**key 用 loop 对象本身**（不用 id(loop)——CPython
# 会回收死 loop 的内存并把 id 分给新 loop，命中旧条目，bug 仍在）。
# 字典持有 loop 对象的强引用，因此 id 不会被 Python 回收；每次查询前
# 先 prune 掉 `loop.is_closed()` 的死条目，避免长期泄漏。
# ────────────────────────────────────────────────────────────────────────────
_vllm_general_clients: "Dict[asyncio.AbstractEventLoop, httpx.AsyncClient]" = {}
_vllm_coder_clients: "Dict[asyncio.AbstractEventLoop, httpx.AsyncClient]" = {}
_sub_brain_clients: "Dict[asyncio.AbstractEventLoop, httpx.AsyncClient]" = {}


def _prune_dead_loops(
    registry: "Dict[asyncio.AbstractEventLoop, httpx.AsyncClient]",
) -> None:
    """摘除 loop 已关闭或 client 已关闭的条目，避免 registry 累积死 loop。"""
    stale = [loop for loop, client in registry.items() if loop.is_closed() or client.is_closed]
    for loop in stale:
        registry.pop(loop, None)


def _get_or_create_client(
    registry: "Dict[asyncio.AbstractEventLoop, httpx.AsyncClient]",
    *,
    timeout,
    limits: httpx.Limits,
    trust_env: bool = True,
) -> httpx.AsyncClient:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError as exc:
        raise RuntimeError(
            "services.local_llm_client getters must be called within a running event loop; "
            "use call_*_sync wrappers or wrap in asyncio.run()."
        ) from exc

    _prune_dead_loops(registry)

    client = registry.get(loop)
    if client is not None and not client.is_closed:
        return client

    new_client = httpx.AsyncClient(timeout=timeout, limits=limits, trust_env=trust_env)
    registry[loop] = new_client
    return new_client


def _get_vllm_general_client() -> httpx.AsyncClient:
    return _get_or_create_client(
        _vllm_general_clients,
        timeout=DEFAULT_TIMEOUT,
        limits=httpx.Limits(max_connections=5, max_keepalive_connections=3),
        trust_env=False,
    )


def _get_vllm_coder_client() -> httpx.AsyncClient:
    return _get_or_create_client(
        _vllm_coder_clients,
        timeout=DEFAULT_TIMEOUT,
        limits=httpx.Limits(max_connections=5, max_keepalive_connections=3),
        trust_env=False,
    )


def _get_sub_brain_client() -> httpx.AsyncClient:
    return _get_or_create_client(
        _sub_brain_clients,
        timeout=SUB_BRAIN_REMOTE_TIMEOUT,
        limits=httpx.Limits(max_connections=3, max_keepalive_connections=2),
        # Windows may expose Cursor's system proxy as socks4://127.0.0.1:1080.
        # httpx cannot use that scheme, so model calls bypass env proxies by default.
        trust_env=MODEL_CLIENT_TRUST_ENV,
    )


def _config_center_available() -> bool:
    try:
        import api_gateway.config  # noqa: F401

        return True
    except Exception:
        return False


def _user_model_config() -> Optional[Dict[str, Any]]:
    """产品态（无 api_gateway 配置中心）回落：读用户在本机填写的模型配置（env / model_config.json）。

    母仓有完整配置中心时不介入，保持配置中心单一真源。
    """
    if _config_center_available():
        return None
    try:
        from siqqis_core.model_config import resolve_model_config

        cfg = resolve_model_config()
    except Exception:
        return None
    if not cfg or cfg.get("error") or not cfg.get("endpoint") or not cfg.get("model"):
        return None
    return cfg


def _get_sub_brain_api_key() -> str:
    """从 API 配置中心（加密）获取本地大模型 API Key；产品态回落本机用户模型配置。"""
    try:
        from api_gateway.config import get_config_manager

        mgr = get_config_manager()
        for cfg_id in (PRIMARY_CONFIG_ID, SECONDARY_CONFIG_ID, "qwen235b_1777314480908"):
            cfg = mgr.get_config(cfg_id)
            if not cfg:
                continue
            creds = mgr.resolve_credentials(cfg_id)
            if creds and creds.get("api_key"):
                return creds.get("api_key", "")
    except Exception:
        pass
    uc = _user_model_config()
    if uc:
        return str(uc.get("api_key") or "")
    return ""


def _use_cerebellum_for_subbrain_tasks() -> bool:
    return SUB_BRAIN_TASK_BACKEND in {
        "cerebellum",
        "small_brain",
        "qwen3_80b",
        "qwen3-coder-next",
        "qwennext",
        "qwen_next",
    }


def _get_cerebellum_credentials() -> Dict[str, str]:
    """从 API 配置中心获取小脑凭证；产品态回落本机用户模型配置。不得在日志里打印返回值。"""
    try:
        from api_gateway.config import get_config_manager

        mgr = get_config_manager()
        creds = mgr.resolve_credentials(CEREBELLUM_CONFIG_ID)
        return creds or {}
    except Exception:
        uc = _user_model_config()
        if uc:
            return {"api_key": str(uc.get("api_key") or "")}
        return {}


def _build_auth_headers(creds: Dict[str, str]) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    api_key = str(creds.get("api_key") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def estimate_tokens(text: str, chars_per_token: int = 4) -> int:
    """粗估 token 数（中文约 2 字/token，英文约 4 字符/token，取折中）。"""
    return max(1, len(text) // chars_per_token)


def _classify_local_model_family(model: str) -> str:
    low = (model or "").lower()
    if "122b" in low or "235b" in low or ("gptq" in low and "qwen" in low):
        return "sub_brain_legacy_alias"
    if "qwen3-coder-next" in low or "qwennext" in low:
        return "cerebellum"
    if "deepseek" in low and "v4" in low:
        return "cerebellum"
    if "coder" in low and "32b" in low:
        return "cerebellum_legacy_alias"
    if "32b" in low or "qwen3:32b" in low:
        return "cerebellum_legacy_alias"
    if "sub_brain" in low:
        return "sub_brain"
    return "local_other"


def _runtime_prompt_threshold(model: str) -> int:
    family = _classify_local_model_family(model)
    if family in {"cerebellum", "cerebellum_legacy_alias"}:
        return LOCAL_RUNTIME_CEREBELLUM_WARN_PROMPT_TOKENS
    return LOCAL_RUNTIME_SUB_BRAIN_WARN_PROMPT_TOKENS


def _classify_runtime_error(error: str) -> str | None:
    low = (error or "").lower()
    if not low:
        return None
    if "api key" in low or "未配置" in error:
        return "credentials"
    if "timeout" in low:
        return "timeout"
    if low.startswith("http "):
        return "http"
    if "connection" in low or "connect" in low:
        return "connection"
    return "other"


def _build_runtime_log_extra(
    *,
    prompt: str,
    system_prompt: str,
    model: str,
    max_tokens: int,
    endpoint: str,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    error: str = "",
) -> dict:
    prompt_text = f"{system_prompt}\n{prompt}" if system_prompt else prompt
    estimated_prompt_tokens = estimate_tokens(prompt_text)
    resolved_prompt_tokens = prompt_tokens if (prompt_tokens or 0) > 0 else estimated_prompt_tokens
    threshold = _runtime_prompt_threshold(model)
    family = _classify_local_model_family(model)
    return {
        "prompt_tokens": resolved_prompt_tokens,
        "prompt_tokens_estimated": estimated_prompt_tokens,
        "prompt_tokens_source": "api_usage" if (prompt_tokens or 0) > 0 else "estimated",
        "completion_tokens": completion_tokens if completion_tokens is not None else 0,
        "max_tokens": max_tokens,
        "prompt_chars": len(prompt),
        "system_prompt_chars": len(system_prompt or ""),
        "input_chars_total": len(prompt_text),
        "model_family": family,
        "runtime_endpoint": endpoint,
        "prompt_warn_threshold": threshold,
        "prompt_budget_ratio": round(resolved_prompt_tokens / threshold, 3) if threshold else None,
        "input_over_budget": resolved_prompt_tokens >= threshold if threshold else False,
        "error_kind": _classify_runtime_error(error),
    }


def _merge_usage_log_extra(base: dict, usage_log_extra: Optional[Dict[str, Any]]) -> dict:
    if not usage_log_extra:
        return base
    merged = dict(base)
    merged.update(usage_log_extra)
    return merged


def _vllm_failure_usage_extra(error: Exception, *, timeout: int, latency_ms: int, transport_mode: str) -> dict:
    error_text = str(error or "")
    return {
        "failure_stage": "vllm_collect",
        "timeout_s": timeout,
        "transport_mode": transport_mode,
        "client_timeout_without_error": (not error_text.strip()) and latency_ms >= max(0, timeout * 1000 - 10000),
    }


@dataclass
class LLMResult:
    """模型调用结果。"""

    ok: bool
    content: str = ""
    reasoning: str = ""
    model: str = ""
    latency_ms: int = 0
    tokens_input: int = 0
    tokens_output: int = 0
    error: str = ""
    retries: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)
    # call_with_degradation：副脑/小脑→Gemini→豆包 全部未返回可用内容时为 True
    degradation_exhausted: bool = False


def _split_thinking(text: str) -> Tuple[str, str]:
    """分离 <think>...</think> 推理过程和最终回答。"""
    m = re.search(r"<think>(.*?)</think>", text, re.DOTALL)
    if m:
        return text[m.end() :].strip(), m.group(1).strip()
    m_open = re.search(r"<think>(.*)", text, re.DOTALL)
    if m_open:
        return "", m_open.group(1).strip()
    return text, ""


async def _stream_vllm_collect(
    client: httpx.AsyncClient,
    url: str,
    body: Dict[str, Any],
    timeout: int,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[str, str, int, int]:
    """SSE streaming 收集：通过持续数据流避免 FRP 隧道 idle 断连。

    Returns (content, reasoning, prompt_tokens, completion_tokens).
    """
    content_parts: List[str] = []
    reasoning_parts: List[str] = []
    prompt_tokens = 0
    completion_tokens = 0

    async with client.stream(
        "POST",
        url,
        json=body,
        headers=headers or {"Content-Type": "application/json"},
        timeout=timeout,
    ) as resp:
        if resp.status_code != 200:
            body_text = ""
            async for chunk in resp.aiter_text():
                body_text += chunk
                if len(body_text) > 500:
                    break
            raise httpx.HTTPStatusError(
                f"HTTP {resp.status_code}: {body_text[:200]}",
                request=resp.request,
                response=resp,
            )

        async for line in resp.aiter_lines():
            if not line.startswith("data: "):
                continue
            payload = line[6:].strip()
            if payload == "[DONE]":
                break
            try:
                evt = json.loads(payload)
                delta = (evt.get("choices") or [{}])[0].get("delta", {})
                if delta.get("content"):
                    content_parts.append(delta["content"])
                if delta.get("reasoning_content"):
                    reasoning_parts.append(delta["reasoning_content"])
                usage = evt.get("usage")
                if usage:
                    prompt_tokens = usage.get("prompt_tokens", prompt_tokens)
                    completion_tokens = usage.get("completion_tokens", completion_tokens)
            except (json.JSONDecodeError, IndexError, KeyError):
                continue

    return "".join(content_parts), "".join(reasoning_parts), prompt_tokens, completion_tokens


async def _post_vllm_collect(
    client: httpx.AsyncClient,
    url: str,
    body: Dict[str, Any],
    timeout: int,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[str, str, int, int]:
    """非流式 OpenAI-compatible 收集；用于 80B 流式链路超时后的同源回退。"""
    request_body = dict(body)
    request_body["stream"] = False
    request_body.pop("stream_options", None)
    resp = await client.post(
        url,
        json=request_body,
        headers=headers or {"Content-Type": "application/json"},
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise httpx.HTTPStatusError(
            f"HTTP {resp.status_code}: {resp.text[:200]}",
            request=resp.request,
            response=resp,
        )
    data = resp.json()
    content = ""
    reasoning = ""
    choices = data.get("choices") or []
    if choices:
        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        reasoning = msg.get("reasoning") or msg.get("reasoning_content") or ""
    usage = data.get("usage") or {}
    return (
        content,
        reasoning,
        int(usage.get("prompt_tokens") or 0),
        int(usage.get("completion_tokens") or 0),
    )


async def _collect_vllm_chat(
    client: httpx.AsyncClient,
    url: str,
    body: Dict[str, Any],
    timeout: int,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[str, str, int, int]:
    if "9701" in url or "qwen3-coder-next" in str(body.get("model", "")).lower():
        return await _post_vllm_collect(client, url, body, timeout, headers=headers)
    try:
        return await _stream_vllm_collect(client, url, body, timeout, headers=headers)
    except (httpx.TimeoutException, httpx.RemoteProtocolError):
        return await _post_vllm_collect(client, url, body, timeout, headers=headers)


# ── 外部 LLM 流式调用（统一入口 · Chat Completions / Responses API 双格式）──

def _is_responses_api(endpoint_url: str) -> bool:
    """检测是否为 Responses API 端点（/v3/responses）。"""
    return "/responses" in str(endpoint_url or "").lower().rstrip("/")


def _build_external_chat_body(
    model: str,
    messages: List[Dict[str, str]],
    max_tokens: int,
    temperature: float,
    extra_body: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """构建 Chat Completions API 请求体。"""
    body: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
    }
    if extra_body:
        body.update(extra_body)
    return body


def _build_external_responses_body(
    model: str,
    messages: List[Dict[str, str]],
    max_tokens: int,
    temperature: float,
    extra_body: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """构建 Responses API 请求体（input 字段替代 messages）。"""
    input_items: List[Dict[str, Any]] = []
    for m in messages:
        input_items.append({"role": m.get("role", "user"), "content": m.get("content", "")})
    body: Dict[str, Any] = {
        "model": model,
        "input": input_items,
        "max_output_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
    }
    if extra_body:
        # Responses API 不支持 top_p / reasoning_effort，静默跳过
        pass
    return body


def _parse_external_stream_chunk(payload: Dict[str, Any], is_responses: bool) -> str:
    """解析单个 SSE chunk，返回 token 文本。"""
    if is_responses:
        # Responses API: {"type": "response.output_text.delta", "delta": "..."}
        return str(payload.get("delta") or payload.get("content") or "")
    else:
        # Chat Completions API: {"choices": [{"delta": {"content": "..."}}]}
        delta = (payload.get("choices") or [{}])[0].get("delta", {})
        return str(delta.get("content") or "")


async def call_external_llm_stream(
    *,
    messages: List[Dict[str, str]],
    model: str,
    endpoint_url: str,
    api_key: str,
    max_tokens: int = 4096,
    temperature: float = 0.7,
    timeout: int = 120,
    extra_body: Optional[Dict[str, Any]] = None,
    proxy: Optional[str] = None,
) -> AsyncGenerator[str, None]:
    """统一外部 LLM 流式调用。

    自动检测 API 类型（Chat Completions / Responses API），
    适配请求体格式和 SSE 响应解析。

    Args:
        messages: 消息列表 [{"role": "user", "content": "..."}]
        model: 模型名称
        endpoint_url: API 端点 URL
        api_key: API 密钥
        max_tokens: 最大输出 tokens（Chat Completions 用 max_tokens，Responses 用 max_output_tokens）
        temperature: 采样温度
        timeout: 超时秒数
        extra_body: 额外请求体字段（如 top_p, reasoning_effort），仅 Chat Completions 生效
        proxy: HTTP 代理地址（如 http://proxy:8080）

    Yields:
        str: 每个 token 的文本内容

    Raises:
        httpx.HTTPStatusError: API 返回非 200 状态码
    """
    is_responses = _is_responses_api(endpoint_url)

    if is_responses:
        body = _build_external_responses_body(model, messages, max_tokens, temperature, extra_body)
    else:
        body = _build_external_chat_body(model, messages, max_tokens, temperature, extra_body)

    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    async with httpx.AsyncClient(timeout=timeout, trust_env=False, proxy=proxy) as client:
        async with client.stream("POST", endpoint_url, headers=headers, json=body) as resp:
            if resp.status_code != 200:
                body_text = ""
                async for chunk in resp.aiter_text():
                    body_text += chunk
                    if len(body_text) > 500:
                        break
                raise httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}: {body_text[:200]}",
                    request=resp.request,
                    response=resp,
                )

            async for line in resp.aiter_lines():
                if not line or not line.startswith("data: "):
                    continue
                data_str = line[6:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                    token = _parse_external_stream_chunk(chunk, is_responses)
                    if token:
                        yield token
                except (json.JSONDecodeError, IndexError, KeyError):
                    continue


async def call_vllm_general(
    prompt: str,
    system_prompt: str = "",
    model: str = CEREBELLUM_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.3,
    think: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """兼容旧本地通才入口：默认 Qwen3-Coder-Next 80B 小脑（9701），不得使用副脑 122B 模型名。"""
    messages: List[Dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    uc = _user_model_config()
    if uc:
        model = str(uc["model"])
        url = str(uc["endpoint"])
        creds = {"api_key": str(uc.get("api_key") or "")}
    else:
        url = chat_completions_url(VLLM_GENERAL_BASE)
        creds = _get_cerebellum_credentials()

    body: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if think:
        body["chat_template_kwargs"] = {"enable_thinking": True}

    t0 = time.time()
    try:
        client = _get_vllm_general_client()
        headers = _build_auth_headers(creds)
        content, reasoning, prompt_tokens, completion_tokens = await _collect_vllm_chat(
            client,
            url,
            body,
            timeout,
            headers=headers,
        )
        ms = int((time.time() - t0) * 1000)

        if not reasoning and "<think>" in content:
            content, reasoning = _split_thinking(content)

        log_routing_decision(
            task_type="local_vllm",
            chosen_model=model,
            latency_ms=ms,
            success=True,
            tokens=prompt_tokens + completion_tokens,
            source="services.local_llm_client",
            extra=_merge_usage_log_extra(
                _build_runtime_log_extra(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    model=model,
                    max_tokens=max_tokens,
                    endpoint=url,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                ),
                usage_log_extra,
            ),
        )
        return LLMResult(
            ok=True,
            content=content,
            reasoning=reasoning,
            model=model,
            latency_ms=ms,
            tokens_input=prompt_tokens,
            tokens_output=completion_tokens,
        )
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        log_routing_decision(
            task_type="local_vllm",
            chosen_model=model,
            latency_ms=ms,
            success=False,
            tokens=0,
            source="services.local_llm_client",
            error=str(e),
            extra=_merge_usage_log_extra(
                _build_runtime_log_extra(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    model=model,
                    max_tokens=max_tokens,
                    endpoint=url,
                    completion_tokens=0,
                    error=str(e),
                ),
                _merge_usage_log_extra(
                    _vllm_failure_usage_extra(e, timeout=timeout, latency_ms=ms, transport_mode="post_9701"),
                    usage_log_extra,
                ),
            ),
        )
        return LLMResult(ok=False, model=model, latency_ms=ms, error=str(e))


async def call_vllm_coder(
    prompt: str,
    system_prompt: str = "",
    model: str = CEREBELLUM_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.1,
    enable_thinking: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """兼容旧本地代码入口：默认 Qwen3-Coder-Next 80B 小脑，避免 122B 名打到本机错误端口。"""
    messages: List[Dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    body: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if enable_thinking:
        body["chat_template_kwargs"] = {"enable_thinking": True}

    t0 = time.time()
    try:
        client = _get_vllm_coder_client()
        url = chat_completions_url(VLLM_CODER_BASE)
        headers = _build_auth_headers(_get_cerebellum_credentials())
        raw_content, reasoning, prompt_tokens, completion_tokens = await _collect_vllm_chat(
            client,
            url,
            body,
            timeout,
            headers=headers,
        )
        ms = int((time.time() - t0) * 1000)

        if not reasoning:
            raw_content, reasoning = _split_thinking(raw_content)

        log_routing_decision(
            task_type="local_vllm",
            chosen_model=model,
            latency_ms=ms,
            success=True,
            tokens=prompt_tokens + completion_tokens,
            source="services.local_llm_client",
            extra=_merge_usage_log_extra(
                _build_runtime_log_extra(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    model=model,
                    max_tokens=max_tokens,
                    endpoint=url,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                ),
                usage_log_extra,
            ),
        )
        return LLMResult(
            ok=True,
            content=raw_content,
            reasoning=reasoning,
            model=model,
            latency_ms=ms,
            tokens_input=prompt_tokens,
            tokens_output=completion_tokens,
        )
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        log_routing_decision(
            task_type="local_vllm",
            chosen_model=model,
            latency_ms=ms,
            success=False,
            tokens=0,
            source="services.local_llm_client",
            error=str(e),
            extra=_merge_usage_log_extra(
                _build_runtime_log_extra(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    model=model,
                    max_tokens=max_tokens,
                    endpoint=chat_completions_url(VLLM_CODER_BASE),
                    completion_tokens=0,
                    error=str(e),
                ),
                _merge_usage_log_extra(
                    _vllm_failure_usage_extra(e, timeout=timeout, latency_ms=ms, transport_mode="post_9701"),
                    usage_log_extra,
                ),
            ),
        )
        return LLMResult(ok=False, model=model, latency_ms=ms, error=str(e))


# ── 重试 & 降级配置 ───────────────────────────────────────────────
SUB_BRAIN_MAX_RETRIES = int(os.environ.get("LOCAL_LLM_MAX_RETRIES", "0"))
RETRY_BACKOFF_BASE = int(os.environ.get("LOCAL_LLM_RETRY_BACKOFF", "1"))
DOUBAO_BASE = os.environ.get("DOUBAO_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
DOUBAO_TIMEOUT = 60
DOUBAO_CONFIG_ID = "doubao_1771347312056"  # 豆包 Seed 2.0
_doubao_clients: Dict[int, httpx.AsyncClient] = {}


def _get_doubao_client() -> httpx.AsyncClient:
    return _get_or_create_client(
        _doubao_clients,
        timeout=DOUBAO_TIMEOUT,
        limits=httpx.Limits(max_connections=5, max_keepalive_connections=3),
        trust_env=MODEL_CLIENT_TRUST_ENV,
    )


def _get_doubao_credentials() -> Dict[str, str]:
    """从 API 配置中心获取豆包2.0的凭据。"""
    try:
        from api_gateway.config import get_config_manager

        mgr = get_config_manager()
        creds = mgr.resolve_credentials(DOUBAO_CONFIG_ID)
        return creds or {}
    except Exception:
        return {}


async def _call_sub_brain_once(
    prompt: str,
    system_prompt: str = "",
    model: str = PRIMARY_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.2,
    timeout: int = SUB_BRAIN_REMOTE_TIMEOUT,
) -> LLMResult:
    """副脑单次调用（无重试）。产品态无配置中心时用本机用户模型配置的 endpoint/model/key。"""
    uc = _user_model_config()
    if uc:
        model = str(uc["model"])
        api_key = str(uc.get("api_key") or "")
        endpoint = str(uc["endpoint"])
    else:
        api_key = _get_sub_brain_api_key()
        endpoint = chat_completions_url(SUB_BRAIN_REMOTE_BASE)
    if not api_key and not (uc and uc.get("is_local")):
        return LLMResult(ok=False, model=model, error="副脑 API key not configured")

    messages: List[Dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    body: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }

    t0 = time.time()
    try:
        client = _get_sub_brain_client()

        async def _post_with_key(active_key: str) -> httpx.Response:
            headers = {"Content-Type": "application/json"}
            if active_key:
                headers["Authorization"] = f"Bearer {active_key}"
            return await client.post(endpoint, json=body, headers=headers, timeout=timeout)

        resp = await _post_with_key(api_key)
        if resp.status_code in (401, 403):
            refreshed = _get_sub_brain_api_key()
            if refreshed and refreshed != api_key:
                logger.warning("副脑鉴权失败后刷新配置中心凭证并重试一次")
                api_key = refreshed
                resp = await _post_with_key(api_key)
        ms = int((time.time() - t0) * 1000)

        if resp.status_code != 200:
            return LLMResult(ok=False, model=model, latency_ms=ms, error=f"HTTP {resp.status_code}: {resp.text[:200]}")

        data = resp.json()
        content = ""
        reasoning = ""
        choices = data.get("choices", [])
        if choices:
            msg = choices[0].get("message") or {}
            content = msg.get("content") or ""
            reasoning = msg.get("reasoning") or msg.get("reasoning_content") or ""
            if not content and reasoning:
                content, extra_reasoning = _split_thinking(reasoning)
                if extra_reasoning:
                    reasoning = extra_reasoning
        usage = data.get("usage", {})

        return LLMResult(
            ok=True,
            content=content,
            reasoning=reasoning,
            model=model,
            latency_ms=ms,
            tokens_input=usage.get("prompt_tokens", 0),
            tokens_output=usage.get("completion_tokens", 0),
            raw=data,
        )
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        return LLMResult(ok=False, model=model, latency_ms=ms, error=str(e))


async def call_sub_brain_remote(
    prompt: str,
    system_prompt: str = "",
    model: str = PRIMARY_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.2,
    timeout: int = SUB_BRAIN_REMOTE_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """异步调用副脑/备大模型，自带短重试。默认走 122B 主力模型。"""
    last_result = None
    for attempt in range(SUB_BRAIN_MAX_RETRIES + 1):
        result = await _call_sub_brain_once(prompt, system_prompt, model, max_tokens, temperature, timeout)
        if result.ok:
            if attempt > 0:
                logger.info("副脑调用重试成功 #%d", attempt)
            log_routing_decision(
                task_type="local_sub_brain",
                chosen_model=result.model,
                latency_ms=result.latency_ms,
                success=True,
                tokens=result.tokens_input + result.tokens_output,
                source="services.local_llm_client",
                extra=_merge_usage_log_extra(
                    _build_runtime_log_extra(
                        prompt=prompt,
                        system_prompt=system_prompt,
                        model=result.model,
                        max_tokens=max_tokens,
                        endpoint=SUB_BRAIN_REMOTE_BASE,
                        prompt_tokens=result.tokens_input,
                        completion_tokens=result.tokens_output,
                    ),
                    usage_log_extra,
                ),
            )
            return result
        last_result = result
        if attempt < SUB_BRAIN_MAX_RETRIES:
            delay = RETRY_BACKOFF_BASE * (2**attempt)
            logger.warning(
                "call_primary attempt %d failed (%s), retrying in %ds", attempt + 1, result.error[:80], delay
            )
            await asyncio.sleep(delay)
    log_routing_decision(
        task_type="local_sub_brain",
        chosen_model=last_result.model if last_result else model,
        latency_ms=last_result.latency_ms if last_result else 0,
        success=False,
        tokens=0,
        source="services.local_llm_client",
        error=last_result.error if last_result else "local_sub_brain_failed",
        extra=_merge_usage_log_extra(
            _build_runtime_log_extra(
                prompt=prompt,
                system_prompt=system_prompt,
                model=last_result.model if last_result else model,
                max_tokens=max_tokens,
                endpoint=SUB_BRAIN_REMOTE_BASE,
                completion_tokens=0,
                error=last_result.error if last_result else "local_sub_brain_failed",
            ),
            usage_log_extra,
        ),
    )
    return last_result


async def call_doubao(
    prompt: str,
    system_prompt: str = "",
    model: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    timeout: int = DOUBAO_TIMEOUT,
) -> LLMResult:
    """异步调用豆包 Seed 2.0（火山引擎，OpenAI 兼容格式）。"""
    creds = _get_doubao_credentials()
    api_key = creds.get("api_key", "")
    if not api_key:
        return LLMResult(ok=False, model="doubao-seed-2", error="Doubao API key not configured")

    sent_model = creds.get("endpoint_id") or creds.get("model_id") or model or "doubao-seed-2-250615"

    messages: List[Dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    body: Dict[str, Any] = {
        "model": sent_model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if temperature is not None:
        body["temperature"] = temperature

    endpoint = f"{DOUBAO_BASE.rstrip('/')}/chat/completions"

    t0 = time.time()
    try:
        client = _get_doubao_client()
        resp = await client.post(
            endpoint,
            json=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=timeout,
        )
        ms = int((time.time() - t0) * 1000)

        if resp.status_code != 200:
            return LLMResult(
                ok=False, model=sent_model, latency_ms=ms, error=f"HTTP {resp.status_code}: {resp.text[:200]}"
            )

        data = resp.json()
        content = ""
        choices = data.get("choices", [])
        if choices:
            content = (choices[0].get("message") or {}).get("content", "")
        usage = data.get("usage", {})

        return LLMResult(
            ok=True,
            content=content,
            model=sent_model,
            latency_ms=ms,
            tokens_input=usage.get("prompt_tokens", 0),
            tokens_output=usage.get("completion_tokens", 0),
            raw=data,
        )
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        return LLMResult(ok=False, model=sent_model, latency_ms=ms, error=str(e))


async def call_with_degradation(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """智能降级链：副脑/小脑 → Gemini(企业) → 豆包2.0。Opus 永远不在此链中。

    返回的 LLMResult 中 model 字段标识实际使用的模型。
    若整链无成功响应，最后一跳 ok=False 且 degradation_exhausted=True（供 MoE 归因）。
    """

    async def _call_via_gateway_config(config_id: str, p: str, s: str, m: int, t: float) -> LLMResult:
        try:
            from api_gateway.gateway import APIGateway
            from api_gateway.models import APIRequest
            from api_gateway.models.enums import ServiceType
            from api_gateway.config import get_config_manager

            gw = APIGateway()
            cm = get_config_manager()
            cfg = cm.get_config(config_id)
            if not cfg:
                return LLMResult(ok=False, model=config_id, error="config_not_found")
            provider_id = getattr(cfg, "provider_id", "") or ""
            try:
                reg = gw.adapter_registry
                if provider_id in ("gemini", "gemini_enterprise") and reg.get("gemini") is None:
                    from api_gateway.adapters.llm.gemini import GeminiAdapter

                    reg.register(GeminiAdapter())
                if provider_id == "doubao" and reg.get("doubao") is None:
                    from api_gateway.adapters.llm.doubao import DoubaoAdapter

                    reg.register(DoubaoAdapter())
            except Exception:
                pass
            started = time.time()
            req = APIRequest(
                service_type=ServiceType.LLM,
                provider_id=provider_id,
                config_id=config_id,
                payload={
                    "prompt": p,
                    "system_prompt": s,
                    "max_tokens": m,
                    "temperature": t,
                },
                user_id="system",
            )
            resp = await gw.execute(req)
            dur = int((time.time() - started) * 1000)
            if not getattr(resp, "is_success", False):
                err_msg = "gateway_failed"
                if getattr(resp, "error", None):
                    err_msg = getattr(resp.error, "message", err_msg) or err_msg
                return LLMResult(ok=False, model=config_id, latency_ms=dur, error=err_msg)
            result_payload = getattr(resp, "result", {}) or {}
            content_text = result_payload.get("content", "") or ""
            if not str(content_text).strip():
                return LLMResult(
                    ok=False, model=result_payload.get("model", config_id), latency_ms=dur, error="empty_response"
                )
            return LLMResult(
                ok=True,
                content=content_text,
                model=result_payload.get("model", config_id),
                latency_ms=dur,
                tokens_input=estimate_tokens((s or "") + (p or "")),
                tokens_output=estimate_tokens(content_text),
                raw=result_payload,
            )
        except Exception as e:
            return LLMResult(ok=False, model=config_id, error=str(e))

    chain = [
        (
            "122b_primary",
            lambda p, s, m, t: call_sub_brain(
                p,
                s,
                model=PRIMARY_MODEL,
                max_tokens=m,
                temperature=t,
                timeout=SUB_BRAIN_REMOTE_TIMEOUT,
                usage_log_extra=usage_log_extra,
            ),
        ),
    ]
    existing_gemini_cfgs: List[str] = []
    try:
        from api_gateway.config import get_config_manager

        cm = get_config_manager()
        for cfg_id in GEMINI_FALLBACK_IDS:
            if cm.get_config(cfg_id):
                existing_gemini_cfgs.append(cfg_id)
    except Exception:
        existing_gemini_cfgs = []

    for gemini_cfg in existing_gemini_cfgs:
        chain.append(
            (
                f"gemini:{gemini_cfg}",
                lambda p, s, m, t, cfg=gemini_cfg: _call_via_gateway_config(cfg, p, s, m, t),
            )
        )
    chain.append(
        (
            "doubao",
            lambda p, s, m, t: call_doubao(p, s, max_tokens=m, temperature=t, timeout=DOUBAO_FALLBACK_TIMEOUT),
        )
    )
    last_result = None
    for name, fn in chain:
        try:
            result = await fn(prompt, system_prompt, max_tokens, temperature)
            if result.ok:
                if last_result is not None:
                    logger.info("Degradation: succeeded with %s after prior failures", name)
                log_routing_decision(
                    task_type="local_degradation",
                    chosen_model=result.model,
                    latency_ms=result.latency_ms,
                    success=True,
                    tokens=result.tokens_input + result.tokens_output,
                    source="services.local_llm_client",
                    extra=usage_log_extra,
                )
                return result
            last_result = result
            logger.warning(
                "Degradation: %s failed (%s), trying next", name, result.error[:80] if result.error else "unknown"
            )
        except Exception as e:
            logger.warning("Degradation: %s exception (%s), trying next", name, str(e)[:80])
            last_result = LLMResult(ok=False, model=name, error=str(e))
    if last_result:
        log_routing_decision(
            task_type="local_degradation",
            chosen_model=last_result.model,
            latency_ms=last_result.latency_ms,
            success=False,
            tokens=0,
            source="services.local_llm_client",
            error=last_result.error,
            extra=usage_log_extra,
        )
        last_result.degradation_exhausted = True
    return last_result


async def call_parallel(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    think: bool = False,
) -> Tuple[LLMResult, LLMResult]:
    """兼容旧并行接口：两路都走当前 Qwen3-Coder-Next 80B 小脑。"""
    r_gen, r_cod = await asyncio.gather(
        call_vllm_general(prompt, system_prompt, max_tokens=max_tokens, temperature=temperature, think=think),
        call_vllm_coder(prompt, system_prompt, max_tokens=max_tokens, temperature=0.1, enable_thinking=think),
    )
    return r_gen, r_cod


def call_vllm_general_sync(
    prompt: str,
    system_prompt: str = "",
    model: str = CEREBELLUM_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.3,
    think: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """同步兼容旧本地通才入口。"""
    return asyncio.run(
        call_vllm_general(prompt, system_prompt, model, max_tokens, temperature, think, timeout, usage_log_extra)
    )


def call_vllm_coder_sync(
    prompt: str,
    system_prompt: str = "",
    model: str = CEREBELLUM_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.1,
    enable_thinking: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """同步兼容旧本地代码入口。"""
    return asyncio.run(
        call_vllm_coder(
            prompt, system_prompt, model, max_tokens, temperature, enable_thinking, timeout, usage_log_extra
        )
    )


def call_sub_brain_remote_sync(
    prompt: str,
    system_prompt: str = "",
    model: str = PRIMARY_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.2,
    timeout: int = SUB_BRAIN_REMOTE_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """同步版副脑远程调用（内含重试）。具体模型由 config.sub_brain/配置中心定（现=qwen3.8-flash）。"""
    return asyncio.run(call_sub_brain_remote(prompt, system_prompt, model, max_tokens, temperature, timeout, usage_log_extra))


async def call_sub_brain(
    prompt: str,
    system_prompt: str = "",
    model: str = PRIMARY_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.2,
    timeout: int = SUB_BRAIN_REMOTE_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """副脑正式入口；节日期间可临时优先走小脑，失败时按健康闸回退。"""
    if _use_cerebellum_for_subbrain_tasks():
        result = await call_vllm_general(
            prompt=prompt,
            system_prompt=system_prompt,
            model=CEREBELLUM_MODEL,
            max_tokens=max_tokens,
            temperature=temperature,
            think=False,
            timeout=max(timeout, CEREBELLUM_TIMEOUT),
            usage_log_extra=_merge_usage_log_extra(
                {
                    "task_type": "local_sub_brain",
                    "default_layer": "subbrain_coach",
                    "actual_layer": "cerebellum_high_freq",
                    "temporary_backend": "cerebellum",
                    "upgrade_target": SUB_BRAIN_UPGRADE_TARGET,
                },
                usage_log_extra,
            ),
        )
        if result.ok or not SUB_BRAIN_CEREBELLUM_FALLBACK:
            return result
        logger.warning(
            "临时副脑→小脑路由失败，按健康闸回退副脑：%s",
            result.error[:120],
        )
    return await call_sub_brain_remote(
        prompt=prompt,
        system_prompt=system_prompt,
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        timeout=timeout,
        usage_log_extra=usage_log_extra,
    )


def call_sub_brain_sync(
    prompt: str,
    system_prompt: str = "",
    model: str = PRIMARY_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.2,
    timeout: int = SUB_BRAIN_REMOTE_TIMEOUT,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """同步版副脑正式入口。"""
    return asyncio.run(call_sub_brain(prompt, system_prompt, model, max_tokens, temperature, timeout, usage_log_extra))


def call_doubao_sync(
    prompt: str,
    system_prompt: str = "",
    model: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    timeout: int = DOUBAO_TIMEOUT,
) -> LLMResult:
    """同步版豆包 Seed 2.0 调用。"""
    return asyncio.run(call_doubao(prompt, system_prompt, model, max_tokens, temperature, timeout))


def call_with_degradation_sync(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    usage_log_extra: Optional[Dict[str, Any]] = None,
) -> LLMResult:
    """同步版智能降级链：副脑/小脑 → Gemini → 豆包2.0。"""
    return asyncio.run(call_with_degradation(prompt, system_prompt, max_tokens, temperature, usage_log_extra))


def call_parallel_sync(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    think: bool = False,
) -> Tuple[LLMResult, LLMResult]:
    """同步版并行双模型调用。"""
    return asyncio.run(call_parallel(prompt, system_prompt, max_tokens, temperature, think))


async def call_32b_audit(
    prompt: str,
    checklist: List[str],
    model: str = "cross",
    max_tokens: int = 2048,
    temperature: float = 0.1,
) -> Dict[str, Any]:
    """兼容旧审计通道：实际利用当前 Qwen3-Coder-Next 80B 小脑做合规检查。

    Args:
        prompt: 待审计的内容或描述
        checklist: 检查项列表，每项是一条规则描述
        model: "general" / "coder" / "cross"（交叉审计，两个模型独立检查）
        max_tokens: 最大输出token
        temperature: 低温确保确定性

    Returns:
        {"pass": bool, "checks": [...], "consensus": bool, "models_used": [...]}
    """
    checklist_text = "\n".join(f"- {r}" for r in checklist)
    sys_prompt = (
        "You are a strict compliance auditor. Check the content against EACH rule. "
        'Return JSON: {"checks": [{"rule": "...", "pass": true/false, "detail": "..."}], "overall_pass": true/false}'
    )
    full_prompt = f"Content to audit:\n{prompt}\n\nChecklist:\n{checklist_text}"

    if model in ("cross", "ollama"):
        r_general, r_coder = await call_parallel(full_prompt, sys_prompt, max_tokens, temperature, think=False)
        results = []
        for tag, r in [("qwennext_general", r_general), ("qwennext_coder", r_coder)]:
            parsed = _try_parse_json(r.content) if r.ok else None
            results.append({"model": tag, "ok": r.ok, "parsed": parsed, "raw": r.content[:500] if r.ok else r.error})

        pass_votes = sum(1 for r in results if r["parsed"] and r["parsed"].get("overall_pass"))
        return {
            "pass": pass_votes >= 1,
            "consensus": pass_votes == len(results) or pass_votes == 0,
            "checks": results,
            "models_used": ["qwennext_general", "qwennext_coder"],
        }

    elif model == "general":
        r = await call_vllm_general(full_prompt, sys_prompt, max_tokens=max_tokens, temperature=temperature)
        parsed = _try_parse_json(r.content) if r.ok else None
        return {
            "pass": parsed.get("overall_pass", False) if parsed else False,
            "consensus": True,
            "checks": [{"model": "qwennext_general", "ok": r.ok, "parsed": parsed}],
            "models_used": ["qwennext_general"],
        }

    else:
        r = await call_vllm_coder(full_prompt, sys_prompt, max_tokens=max_tokens, temperature=temperature)
        parsed = _try_parse_json(r.content) if r.ok else None
        return {
            "pass": parsed.get("overall_pass", False) if parsed else False,
            "consensus": True,
            "checks": [{"model": "qwennext_coder", "ok": r.ok, "parsed": parsed}],
            "models_used": ["qwennext_coder"],
        }


def call_32b_audit_sync(
    prompt: str,
    checklist: List[str],
    model: str = "cross",
    max_tokens: int = 2048,
    temperature: float = 0.1,
) -> Dict[str, Any]:
    """同步版兼容旧审计通道。"""
    return asyncio.run(call_32b_audit(prompt, checklist, model, max_tokens, temperature))


def _try_parse_json(text: str) -> Optional[Dict]:
    """尝试从LLM输出中提取JSON。"""
    import re as _re

    if not text:
        return None
    text = text.strip()
    # try direct parse
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        pass
    # try extracting from code block
    m = _re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, _re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except (json.JSONDecodeError, ValueError):
            pass
    # try finding first { ... }
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except (json.JSONDecodeError, ValueError):
            pass
    return None


# ── 副脑正式接口（推荐使用）─────────────────────────────────────────
call_sub_brain_once = _call_sub_brain_once

# ── 向后兼容别名（旧 Ollama/vLLM 入口统一转到 Qwen3-Coder-Next 80B 小脑）───────
call_ollama = call_vllm_general
call_ollama_sync = call_vllm_general_sync
call_vllm = call_vllm_coder
call_vllm_sync = call_vllm_coder_sync
_get_ollama_client = _get_vllm_general_client
_get_vllm_client = _get_vllm_coder_client
VLLM_BASE = VLLM_CODER_BASE
