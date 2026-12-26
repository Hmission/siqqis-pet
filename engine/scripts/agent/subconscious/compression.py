"""潜意识压缩引擎（L1 通才压缩 / L2 副脑深度分析）。

本模块是 `subconscious_loader.py` 的内部切分之一（L3 renovation wave 2）：
把调 LLM 的三块职责集中到一个文件——压缩、深度分析、层级/task_type 选路。

外部 API 稳定性：
  - 所有函数通过 `subconscious_loader` 做 re-export，调用面 100% 向后兼容。
  - `tests/platform/test_subconscious_loader_model_profile.py` 里对
    `_compress_with_32b` / `_should_trigger_l2` / `_deep_analysis_with_sub_brain`
    的 monkeypatch 依然走 `loader.<name>` 路径，因为主文件 re-export 把
    这些名字重新绑到 loader.globals，测试 setattr 仍能拦截。

依赖：
  - services.local_llm_client（延迟 import，避免模块加载期拉 httpx）
  - services.model_router.TASK_LAYER_*（稳定枚举）
  - scripts.agent.subconscious.constants.L2_TRIGGER_KEYWORDS
"""

from __future__ import annotations

import logging
import re
import socket
from typing import Any, Dict, List, Tuple
from urllib.parse import urlparse

from services.model_router import (
    TASK_LAYER_CEREBELLUM_HIGH_FREQ,
    TASK_LAYER_SUBBRAIN_COACH,
)

from scripts.agent.subconscious.constants import L2_TRIGGER_KEYWORDS

CEREBELLUM_CONNECT_TIMEOUT = 5

__all__ = [
    "_strip_thinking",
    "_compress_with_32b",
    "_deep_analysis_with_sub_brain",
    "_should_trigger_l2",
    "_resolve_subbrain_coach_task_type",
    "_subbrain_usage_log_extra",
]

logger = logging.getLogger(__name__)


def _strip_thinking(text: str) -> str:
    """剥离 <think>...</think> 思考块（含无闭合标签）。"""
    if "<think>" not in text:
        return text
    cleaned = re.sub(r"<think>[\s\S]*?(?:</think>|$)", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    return cleaned or text


def _cerebellum_reachable() -> bool:
    """TCP 连通性预检：小脑 vLLM 端口是否可达（5s 超时）。

    防止 session_closure 等管理脚本在 vLLM 不可达时被 httpx 长超时（180s）卡死。
    单次 TCP connect 远快于 httpx 全链路超时，且不依赖 import local_llm_client。
    """
    try:
        from config.sub_brain import CEREBELLUM_BASE_URL
    except Exception:
        return False
    try:
        parsed = urlparse(CEREBELLUM_BASE_URL)
        host = parsed.hostname
        port = parsed.port
        if not host or not port:
            return False
        with socket.create_connection((host, port), timeout=CEREBELLUM_CONNECT_TIMEOUT):
            return True
    except Exception:
        return False


def _compress_with_32b(signals: List[str], max_tokens: int = 400) -> Tuple[str, int, bool]:
    """L1: 用 QwenNext 小脑压缩信号。返回 (compressed, tokens_est, used_model)。

    vLLM 不可达时直接走 fallback，避免被内部 httpx 180s 超时卡死。
    """
    if not signals:
        return "", 0, False

    if not _cerebellum_reachable():
        logger.debug("小脑 vLLM 不可达，跳过压缩直接 fallback")
    else:
        system_prompt = (
            "你是认知操作系统的潜意识模块。将以下信号压缩为≤400 tokens的中文摘要，"
            "格式用D-FORMAT v3（极致压缩，只保留决策关键信息）。每条信号一行，前缀⚠/💡/🎯表示类型。"
        )
        prompt = "\n".join(signals)

        try:
            from services.local_llm_client import call_vllm_general_sync

            result = call_vllm_general_sync(
                prompt=prompt,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                temperature=0.2,
                think=False,
                usage_log_extra={
                    "chain_health_eligible": False,
                    "task_type": "subconscious_pack_draft",
                    "default_layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
                    "actual_layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
                    "high_frequency_offload": True,
                },
            )
            if result.ok and result.content:
                raw = _strip_thinking(result.content.strip())
                if (not raw) or len(raw) < 40:
                    raise ValueError("QwenNext 返回空内容")
                tokens_est = result.tokens_output or len(raw) // 2
                return raw, tokens_est, True
        except Exception as e:
            logger.debug("QwenNext 小脑压缩不可用: %s", e)

    fallback_lines = []
    for s in signals[:10]:
        fallback_lines.append((s[:50] + "…") if len(s) > 50 else s)
    compressed = "\n".join(fallback_lines)
    return compressed, len(compressed) // 2, False


def _deep_analysis_with_sub_brain(task_hint: str, signals: List[str], max_tokens: int = 500) -> Tuple[str, int]:
    """L2: 用副脑对复杂任务做针对性深度推理。返回 (analysis, tokens_est)。"""
    try:
        from services.local_llm_client import call_sub_brain_sync

        context = "\n".join(signals[:15])
        prompt = (
            f"任务: {task_hint}\n\n"
            f"背景信号:\n{context}\n\n"
            "基于以上背景，针对该任务给出≤3条最关键的注意事项和风险预判。"
            "极致压缩，D-FORMAT v3，只保留决策关键信息。"
        )
        result = call_sub_brain_sync(
            prompt=prompt,
            system_prompt="你是认知操作系统的深度分析模块。给出针对性建议，不要泛泛而谈。",
            max_tokens=max_tokens,
            temperature=0.2,
            usage_log_extra=_subbrain_usage_log_extra(task_hint),
        )
        if result.ok and result.content:
            raw = _strip_thinking(result.content.strip())
            if raw:
                tokens_est = result.tokens_output or len(raw) // 2
                return raw, tokens_est
    except Exception as e:
        logger.debug("122B 深度分析不可用: %s", e)

    return "", 0


def _should_trigger_l2(task_hint: str) -> bool:
    """判断是否触发 L2 深度层。"""
    if not task_hint:
        return False
    return any(kw in task_hint for kw in L2_TRIGGER_KEYWORDS)


def _resolve_subbrain_coach_task_type(task_hint: str) -> str:
    low = (task_hint or "").lower()
    if any(kw in low for kw in ("retro", "复盘", "阶段总结", "stage")):
        return "daily_or_stage_retro"
    if any(kw in low for kw in ("rule", "规则", "候选")):
        return "rule_candidate_generation"
    if any(kw in low for kw in ("failure", "归因", "根因", "reason")):
        return "failure_reason_analysis"
    if any(kw in low for kw in ("upgrade", "升级", "proposal", "建议")):
        return "small_brain_upgrade_proposal"
    return "long_context_preprocess"


def _subbrain_usage_log_extra(task_hint: str) -> Dict[str, Any]:
    coach_task_type = _resolve_subbrain_coach_task_type(task_hint)
    return {
        "chain_health_eligible": False,
        "task_type": coach_task_type,
        "default_layer": TASK_LAYER_SUBBRAIN_COACH,
        "actual_layer": TASK_LAYER_SUBBRAIN_COACH,
        "escalated": True,
        "escalation_source": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "escalation_target": TASK_LAYER_SUBBRAIN_COACH,
        "high_frequency_offload": False,
    }
