# <!-- D-FORMAT:v1 -->
"""
统一模型网关CLI层 — 包装 api_gateway + king_agent_daemon._call_llm。

非替代品：CLI 包装 + Thinking 模式映射 + 用量追踪。

用法：
  python scripts/model/model_gateway.py chat --prompt "Hello" [--task-type coding] [--config-id xxx]
  python scripts/model/model_gateway.py embed --texts '["text1"]' [--config-id xxx]
  python scripts/model/model_gateway.py list-models   # 列出可用模型配置
  python scripts/model/model_gateway.py usage-report # 显示用量统计
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from services.model_usage_observability import input_fingerprint, result_observation

# 确保项目根在 sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows 终端 UTF-8 输出
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

__siqqis_core_manifest__ = {
    "dimension": "dual_brain",
    "capabilities": [
        {
            "id": "model_gateway_cli",
            "type": "script",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "scripts/model/model_gateway.py"},
            "upstream": ["api_gateway/config/__init__.py"],
            "downstream": [],
            "downstream": ["api_gateway/routers/openai_compat.py", "daemon/llm.py", "king_console/services/intent_classifier.py"],
        }
    ],
}

# ── 用量日志路径 ─────────────────────────────────────
USAGE_LOG_PATH = PROJECT_ROOT / "data" / "model_usage.jsonl"

# ── Thinking 模式映射（task_type → effort）────────────────────────
THINKING_POLICY = {
    "coding": {"effort": "high"},
    "test_generation": {"effort": "high"},
    "simple_code": {"effort": "medium"},
    "governance": {"effort": "low"},
    "summarization": {"effort": "low"},
    "doc_writing": {"effort": "minimal"},
    "response_drafter": {"effort": "minimal"},
    "embedding_prep": {"effort": "minimal"},
    "visual_judgment": {"effort": "high"},
    "debug": {"effort": "high"},
    "planning": {"effort": "medium"},
    "meiyu_classroom": {"effort": "medium"},
    "openmaic_bridge": {"effort": "medium"},
}

# effort → _call_llm 的 thinking_mode（think-high / think-medium / think-low / 空=no_think）
EFFORT_TO_THINKING_MODE = {
    "high": "think-high",
    "medium": "think-medium",
    "low": "think-low",
    "minimal": "",
}
DEFAULT_EFFORT = "medium"  # 未知 task_type 时的默认


def _canonical_config_id(config_id: Optional[str]) -> Optional[str]:
    """将路由别名统一映射为真实 API Gateway config_id。"""
    raw = (config_id or "").strip()
    if not raw:
        return None
    try:
        from services.model_router import resolve_config_id

        return resolve_config_id(raw) or raw
    except Exception:
        return raw


def _effort_for_task_type(task_type: str) -> str:
    """根据 task_type 获取 thinking effort，映射到 _call_llm 的 thinking_mode。"""
    policy = THINKING_POLICY.get(task_type, {})
    effort = policy.get("effort", DEFAULT_EFFORT)
    return EFFORT_TO_THINKING_MODE.get(effort, EFFORT_TO_THINKING_MODE.get(DEFAULT_EFFORT, "think-medium"))


# ── EFF-01: Token 估算 + 成本计算 ──────────────────────
_COST_PER_10K_TOKENS = {
    "claude-sonnet-4-20250514": {"input": 0.30, "output": 1.50},
    "claude-4-opus": {"input": 0.93, "output": 0.93},
    "gemini-2.5-flash": {"input": 0.015, "output": 0.06},
    "qwen3-235b": {"input": 0.0, "output": 0.0},
    "sub_brain": {"input": 0.0, "output": 0.0},
}


def _estimate_tokens(text: str) -> int:
    """粗估 token 数：中英混合文本 ≈ len/2（保守值，优于记 0）。"""
    if not text:
        return 0
    return max(1, len(text) // 2)


def _estimate_cost(model: str, prompt_tok: int, completion_tok: int) -> float:
    pricing = _COST_PER_10K_TOKENS.get(model)
    if not pricing:
        for k, v in _COST_PER_10K_TOKENS.items():
            if k in (model or ""):
                pricing = v
                break
    if not pricing:
        pricing = {"input": 0.10, "output": 0.30}
    return round(prompt_tok / 10000 * pricing["input"] + completion_tok / 10000 * pricing["output"], 6)


def _append_usage_log(entry: Dict[str, Any]) -> None:
    """追加一行到 data/model_usage.jsonl + 统一追踪。"""
    USAGE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(USAGE_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    try:
        from services.model_router import log_routing_decision

        log_routing_decision(
            task_type=entry.get("task_type", "model_gateway"),
            chosen_model=entry.get("model", "unknown"),
            latency_ms=entry.get("latency_ms", 0),
            success=not entry.get("error"),
            tokens=entry.get("prompt_tokens", 0) + entry.get("completion_tokens", 0),
            provider=entry.get("provider"),
            source="scripts.model.model_gateway",
            error=entry.get("error"),
            extra={key: entry[key] for key in (
                "purpose", "input_fingerprint", "result_digest", "result_changed",
                "result_change_scope", "telemetry_version",
            ) if key in entry},
        )
    except Exception:
        pass


class ModelGateway:
    """
    统一模型网关 CLI 层。

    尝试加载 api_gateway，降级到 king_agent_daemon._call_llm。
    """

    def __init__(self) -> None:
        self._api_gateway_ok = False
        self._king_available = False
        try:
            from api_gateway.config import get_config_manager

            get_config_manager()
            self._api_gateway_ok = True
        except Exception:
            pass
        try:
            from king_agent_daemon import _call_llm, load_king_config

            self._call_llm_fn = _call_llm
            # 传输层是否支持 usage_out（daemon.llm._call_llm 支持；测试替身可能不支持）。
            # 用签名探测而非运行时猜，避免给不兼容实现硬增 kwarg。
            try:
                import inspect

                self._transport_accepts_usage_out = (
                    "usage_out" in inspect.signature(_call_llm).parameters
                )
            except (TypeError, ValueError):
                self._transport_accepts_usage_out = False
            self._load_king_config_fn = load_king_config
            self._king_available = True
        except ImportError:
            self._call_llm_fn = None
            self._load_king_config_fn = None
            # 传输层都没了，探测位必须同步置 False:否则下游读它会直接 AttributeError，
            # 把“king 不可用”这个可解释降级变成一个莫名的崩溃。
            self._transport_accepts_usage_out = False

    def _resolve_model_name(self, config: Optional[Dict[str, Any]]) -> str:
        """解析 config 得到模型名，用于用量日志。"""
        if not config:
            return "unknown"
        if config.get("api_config_id"):
            try:
                from api_gateway.config import get_config_manager

                cm = get_config_manager()
                resolved_config_id = _canonical_config_id(config["api_config_id"])
                pc = cm.get_config(resolved_config_id)
                if pc:
                    return pc.default_model or config.get("llm_model", "unknown")
                creds = cm.resolve_credentials(resolved_config_id)
                return creds.get("model_id") or "unknown"
            except Exception:
                pass
        return config.get("llm_model", "unknown")

    def chat(
        self,
        prompt: str,
        system_prompt: str = "",
        task_type: str = "coding",
        config_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        1. 查 THINKING_POLICY 确定 effort
        2. 解析 config_id → 凭证（或使用 king config）
        3. 调用 LLM
        4. 写用量日志
        5. 返回 {"ok": True, "content": "...", "model": "...", "usage": {...}}
        """
        if not self._king_available or not self._call_llm_fn:
            return {"ok": False, "error": "king_agent_daemon._call_llm 不可用"}

        policy = THINKING_POLICY.get(task_type, {})
        effort_raw = policy.get("effort", DEFAULT_EFFORT)
        thinking_mode = _effort_for_task_type(task_type)

        config: Optional[Dict[str, Any]] = None
        if config_id:
            config = {"api_config_id": _canonical_config_id(config_id)}
        else:
            try:
                config = self._load_king_config_fn() if self._load_king_config_fn else None
            except Exception:
                config = None

        model_name = self._resolve_model_name(config)

        start_ms = int(time.time() * 1000)
        # 真实用量回接（W5b 后半）：只有传输函数支持 usage_out 时才传，
        # 避免给测试替身/其他实现硬增 kwarg 造成 TypeError。
        real_usage: Dict[str, Any] = {}
        call_kwargs: Dict[str, Any] = {"config": config, "thinking_mode": thinking_mode}
        if self._transport_accepts_usage_out:
            call_kwargs["usage_out"] = real_usage
        try:
            content = self._call_llm_fn(
                prompt,
                system_prompt,
                **call_kwargs,
            )
        except Exception as primary_err:
            try:
                from services.model_router import circuit_record_failure, model_display_to_router_slot

                circuit_record_failure(model_display_to_router_slot(model_name))
            except Exception:
                pass
            duration_ms = int(time.time() * 1000) - start_ms
            err_prompt_tok = _estimate_tokens(prompt + system_prompt)
            _append_usage_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "task_type": task_type,
                    "model": model_name,
                    "prompt_tokens": err_prompt_tok,
                    "completion_tokens": 0,
                    "estimated_cost_usd": _estimate_cost(model_name, err_prompt_tok, 0),
                    "duration_ms": duration_ms,
                    "thinking_effort": effort_raw or "none",
                    "error": str(primary_err),
                    "purpose": task_type,
                    "input_fingerprint": input_fingerprint(prompt, system_prompt),
                    **result_observation(task_type, None),
                }
            )
            content = self._try_degradation_chain(
                prompt,
                system_prompt,
                thinking_mode,
                task_type,
                effort_raw,
                model_name,
                config_id,
            )
            if content is not None:
                fallback_duration = int(time.time() * 1000) - start_ms
                fb_prompt_tok = _estimate_tokens(prompt + system_prompt)
                fb_comp_tok = _estimate_tokens(content.get("text", ""))
                return {
                    "ok": True,
                    "content": content["text"],
                    "model": content["model"],
                    "degraded_from": model_name,
                    "usage": {
                        "prompt_tokens": fb_prompt_tok,
                        "completion_tokens": fb_comp_tok,
                        "estimated_cost_usd": _estimate_cost(content["model"], fb_prompt_tok, fb_comp_tok),
                        "duration_ms": fallback_duration,
                        "thinking_effort": effort_raw or "none",
                        **result_observation(task_type, content.get("text", "")),
                    },
                }
            return {"ok": False, "error": str(primary_err), "content": ""}

        duration_ms = int(time.time() * 1000) - start_ms
        try:
            from services.model_router import circuit_record_success, model_display_to_router_slot

            circuit_record_success(model_display_to_router_slot(model_name))
        except Exception:
            pass
        # 能用供应商真值就不用估算；但两种口径必须分开标清（usage_source），
        # 否则成本账本会把“估的”和“报的”混在同一列里，谁也信不了。
        real_p = real_usage.get("prompt_tokens")
        real_c = real_usage.get("completion_tokens")
        has_real = isinstance(real_p, int) and real_p > 0
        prompt_tok = real_p if has_real else _estimate_tokens(prompt + system_prompt)
        completion_tok = (
            real_c if isinstance(real_c, int) and real_c > 0
            else (_estimate_tokens(content) if isinstance(content, str) else 0)
        )
        cached_tok = real_usage.get("cached_tokens")  # None = 供应商未上报，不等于 0
        cost_usd = _estimate_cost(model_name, prompt_tok, completion_tok)
        telemetry = result_observation(task_type, content)
        usage_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "task_type": task_type,
            "model": model_name,
            "prompt_tokens": prompt_tok,
            "completion_tokens": completion_tok,
            "cached_tokens": cached_tok,
            "usage_source": "provider" if has_real else "estimated",
            "estimated_cost_usd": cost_usd,
            "duration_ms": duration_ms,
            "thinking_effort": effort_raw or "none",
            "purpose": task_type,
            "input_fingerprint": input_fingerprint(prompt, system_prompt),
            **telemetry,
        }
        _append_usage_log(usage_entry)

        return {
            "ok": True,
            "content": content,
            "model": model_name,
            "usage": {
                "prompt_tokens": prompt_tok,
                "completion_tokens": completion_tok,
                "cached_tokens": cached_tok,
                "usage_source": "provider" if has_real else "estimated",
                "estimated_cost_usd": cost_usd,
                "duration_ms": duration_ms,
                "thinking_effort": effort_raw or "none",
                **telemetry,
            },
        }

    def _try_degradation_chain(
        self,
        prompt: str,
        system_prompt: str,
        thinking_mode: str,
        task_type: str,
        effort_raw: str,
        failed_model: str,
        config_id: Optional[str],
    ) -> Optional[Dict[str, str]]:
        """Walk the degradation chain after primary model failure."""
        try:
            from services.model_router import (
                get_adaptive_degradation_chain,
                resolve_model_name,
                resolve_config_id,
                circuit_record_failure,
                circuit_record_success,
            )

            chain = get_adaptive_degradation_chain(task_type, failed_model)
        except Exception:
            return None
        if not chain:
            return None

        import logging

        logger = logging.getLogger(__name__)

        for fallback in chain:
            actual_name = resolve_model_name(fallback)
            fb_cfg_id = resolve_config_id(fallback) or config_id
            logger.info("degradation: trying %s (%s) config_id=%s", fallback, actual_name, fb_cfg_id)
            try:
                fb_config: Optional[Dict[str, Any]] = None
                if fb_cfg_id:
                    fb_config = {"api_config_id": _canonical_config_id(fb_cfg_id)}
                else:
                    try:
                        fb_config = self._load_king_config_fn() if self._load_king_config_fn else None
                    except Exception:
                        fb_config = None
                if fb_config:
                    fb_config["llm_model"] = actual_name

                fb_start = int(time.time() * 1000)
                text = self._call_llm_fn(
                    prompt,
                    system_prompt,
                    config=fb_config,
                    thinking_mode=thinking_mode,
                )
                fb_dur = int(time.time() * 1000) - fb_start
                fb_p = _estimate_tokens(prompt + system_prompt)
                fb_c = _estimate_tokens(text) if isinstance(text, str) else 0
                _append_usage_log(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                        "task_type": task_type,
                        "model": actual_name,
                        "prompt_tokens": fb_p,
                        "completion_tokens": fb_c,
                        "estimated_cost_usd": _estimate_cost(actual_name, fb_p, fb_c),
                        "duration_ms": fb_dur,
                        "thinking_effort": effort_raw or "none",
                        "degraded_from": failed_model,
                    }
                )
                try:
                    circuit_record_success(fallback)
                except Exception:
                    pass
                return {"text": text, "model": actual_name}
            except Exception as e:
                logger.warning("degradation %s failed: %s", fallback, e)
                try:
                    circuit_record_failure(fallback)
                except Exception:
                    pass
                fb_p_err = _estimate_tokens(prompt + system_prompt)
                _append_usage_log(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                        "task_type": task_type,
                        "model": actual_name,
                        "prompt_tokens": fb_p_err,
                        "completion_tokens": 0,
                        "estimated_cost_usd": _estimate_cost(actual_name, fb_p_err, 0),
                        "duration_ms": int(time.time() * 1000) - fb_start,
                        "thinking_effort": effort_raw or "none",
                        "error": str(e),
                        "degraded_from": failed_model,
                    }
                )
                continue
        return None

    _embed_cache: Dict[str, List[float]] = {}

    # 本地 embedding 服务地址（可通过环境变量覆盖）
    _local_embed_url: Optional[str] = os.environ.get(
        "SIQQIS_LOCAL_EMBED_URL", "http://127.0.0.1:8877"
    )

    def _try_local_embed(self, texts: List[str]) -> Optional[Dict[str, Any]]:
        """尝试调用本地 embedding 服务。"""
        if not self._local_embed_url:
            return None
        try:
            import urllib.request

            data = json.dumps({"texts": texts, "batch_size": 32}).encode("utf-8")
            req = urllib.request.Request(
                f"{self._local_embed_url}/embed",
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                if body.get("ok"):
                    return body
                return None
        except Exception:
            return None

    def embed(self, texts: List[str], config_id: Optional[str] = None) -> Dict[str, Any]:
        """
        获取文本向量。优先级:
          ① 本地 embedding 服务 (http://127.0.0.1:8877)
          ② api_gateway embedding 适配器
          ③ 降级返回空向量

        支持 batch，带内存缓存（同一 session 内去重）。
        """
        if not texts:
            return {"ok": True, "embeddings": [], "cached": 0}

        uncached_texts, uncached_idxs = [], []
        results: List = [None] * len(texts)
        for i, t in enumerate(texts):
            cached = self._embed_cache.get(t)
            if cached is not None:
                results[i] = cached
            else:
                uncached_texts.append(t)
                uncached_idxs.append(i)

        if not uncached_texts:
            return {"ok": True, "embeddings": results, "cached": len(texts)}

        # ① 优先尝试本地 embedding 服务
        local_result = self._try_local_embed(uncached_texts)
        if local_result and local_result.get("embeddings"):
            embs = local_result["embeddings"]
            for j, idx in enumerate(uncached_idxs):
                if j < len(embs):
                    results[idx] = embs[j]
                    self._embed_cache[uncached_texts[j]] = embs[j]
            return {
                "ok": True,
                "embeddings": results,
                "dimensions": local_result.get("dim", 0),
                "source": "local",
                "cached": len(texts) - len(uncached_texts),
            }

        # ② 降级到 api_gateway embedding 适配器
        try:
            import asyncio
            from api_gateway.gateway import APIGateway
            from api_gateway.config import get_config_manager
            from api_gateway.models import APIRequest
            from api_gateway.models.enums import ServiceType

            gw = APIGateway()

            # Resolve config_id for embedding
            effective_config_id = _canonical_config_id(config_id)
            embedding_provider = "openai-embedding"
            if not effective_config_id:
                # Auto-discover: find first enabled embedding config
                try:
                    cm = get_config_manager()
                    configs = cm.list_configs(service_type=ServiceType.EMBEDDING, enabled_only=True)
                    if configs:
                        effective_config_id = configs[0].config_id
                        # provider 必须跟着解析出的卡片走：旧实现把 config_id 自动发现好了
                        # 却硬编 provider_id="openai-embedding"，卡片一旦换 provider
                        # 就会在网关里报 Adapter not found（本次复盘现场就是这类错位）。
                        embedding_provider = str(
                            getattr(configs[0], "provider_id", "") or embedding_provider
                        )
                except Exception:
                    pass
            if not effective_config_id:
                effective_config_id = embedding_provider
                logger.warning(
                    "[embedding] 配置中心无可用 embedding 卡，回退 %s；如非本意请在 API 配置中心登记",
                    embedding_provider,
                )

            req = APIRequest(
                service_type=ServiceType.EMBEDDING,
                provider_id=embedding_provider,
                config_id=effective_config_id,
                payload={"input": uncached_texts},
                user_id="system",
            )

            loop = None
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                pass

            if loop and loop.is_running():
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    resp = pool.submit(lambda: asyncio.run(gw.execute(req))).result(timeout=60)
            else:
                resp = asyncio.run(gw.execute(req))

            if resp.is_success and resp.result:
                embs = resp.result.get("embeddings", [])
                for j, idx in enumerate(uncached_idxs):
                    if j < len(embs):
                        results[idx] = embs[j]
                        self._embed_cache[uncached_texts[j]] = embs[j]
                return {
                    "ok": True,
                    "embeddings": results,
                    "dimensions": resp.result.get("dimensions", 0),
                    "source": "api_gateway",
                    "cached": len(texts) - len(uncached_texts),
                }
            else:
                error_msg = resp.error.message if resp.error else "Unknown embedding error"
                return {"ok": False, "error": error_msg, "embeddings": [], "source": "error"}

        except Exception as e:
            # ③ 全部失败，返回空向量（调用方自行降级处理）
            return {"ok": False, "error": str(e), "embeddings": [], "source": "error"}

    def list_models(self) -> Dict[str, Any]:
        """列出所有配置的 LLM 模型。"""
        items: List[Dict[str, Any]] = []
        try:
            from api_gateway.config import get_config_manager
            from api_gateway.models.enums import ServiceType

            cm = get_config_manager()
            configs = cm.list_configs(service_type=ServiceType.LLM, enabled_only=True)
            for c in configs:
                items.append(
                    {
                        "config_id": c.config_id,
                        "provider_id": c.provider_id,
                        "name": c.name,
                        "default_model": c.default_model or "",
                    }
                )
        except Exception as e:
            return {"ok": False, "error": str(e), "models": []}

        # 补充 king 默认配置
        try:
            cfg = self._load_king_config_fn() if self._load_king_config_fn else None
            if cfg and cfg.get("api_config_id"):
                aid = cfg["api_config_id"]
                if not any(m.get("config_id") == aid for m in items):
                    items.append(
                        {
                            "config_id": aid,
                            "provider_id": "king_default",
                            "name": f"大王默认 ({aid})",
                            "default_model": cfg.get("llm_model", ""),
                        }
                    )
        except Exception:
            pass

        return {"ok": True, "models": items}

    def usage_report(self) -> Dict[str, Any]:
        """读取 model_usage.jsonl 统计用量。"""
        if not USAGE_LOG_PATH.exists():
            return {
                "ok": True,
                "total_calls": 0,
                "errors": 0,
                "total_duration_ms": 0,
                "by_task_type": {},
                "by_model": {},
            }

        by_task: Dict[str, int] = {}
        by_model: Dict[str, int] = {}
        total_calls = 0
        total_duration_ms = 0
        total_prompt_tokens = 0
        total_completion_tokens = 0
        total_cost_usd = 0.0
        errors = 0

        with open(USAGE_LOG_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                total_calls += 1
                if entry.get("error"):
                    errors += 1
                tt = entry.get("task_type", "unknown")
                by_task[tt] = by_task.get(tt, 0) + 1
                model = entry.get("model", "unknown")
                by_model[model] = by_model.get(model, 0) + 1
                total_duration_ms += entry.get("duration_ms", 0)
                total_prompt_tokens += entry.get("prompt_tokens", 0)
                total_completion_tokens += entry.get("completion_tokens", 0)
                total_cost_usd += entry.get("estimated_cost_usd", 0)

        return {
            "ok": True,
            "total_calls": total_calls,
            "errors": errors,
            "total_duration_ms": total_duration_ms,
            "total_prompt_tokens": total_prompt_tokens,
            "total_completion_tokens": total_completion_tokens,
            "total_cost_usd": round(total_cost_usd, 4),
            "by_task_type": by_task,
            "by_model": by_model,
        }


def _main() -> int:
    parser = argparse.ArgumentParser(description="统一模型网关 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # chat
    p_chat = sub.add_parser("chat", help="调用 LLM 对话")
    p_chat.add_argument("--prompt", required=True, help="用户提示词")
    p_chat.add_argument("--system-prompt", default="", help="系统提示词")
    p_chat.add_argument("--task-type", default="coding", help="任务类型，影响 thinking effort")
    p_chat.add_argument("--config-id", default=None, help="API Gateway 配置 ID")

    # embed
    p_embed = sub.add_parser("embed", help="调用 embedding API（暂未实现）")
    p_embed.add_argument("--texts", required=True, help='JSON 数组，如 \'["text1","text2"]\'')
    p_embed.add_argument("--config-id", default=None, help="API Gateway 配置 ID")

    # list-models
    sub.add_parser("list-models", help="列出可用模型配置")

    # usage-report
    sub.add_parser("usage-report", help="显示用量统计")

    args = parser.parse_args()
    gw = ModelGateway()

    if args.cmd == "chat":
        out = gw.chat(
            prompt=args.prompt,
            system_prompt=args.system_prompt,
            task_type=args.task_type,
            config_id=args.config_id,
        )
    elif args.cmd == "embed":
        try:
            texts = json.loads(args.texts)
            if not isinstance(texts, list):
                texts = [str(texts)]
        except json.JSONDecodeError:
            out = {"ok": False, "error": "Invalid --texts JSON"}
        else:
            out = gw.embed(texts=texts, config_id=args.config_id)
    elif args.cmd == "list-models":
        out = gw.list_models()
    elif args.cmd == "usage-report":
        out = gw.usage_report()
    else:
        out = {"ok": False, "error": f"未知命令: {args.cmd}"}

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok", False) else 1


if __name__ == "__main__":
    sys.exit(_main())
