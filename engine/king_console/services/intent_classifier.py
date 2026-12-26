"""
小模型意图分类器（Wave 61 D6）。

使用本地小模型（model_gateway）做意图预分类。
分类类别：task_execute, code_query, doc_query, chat, config, debug
置信度低于 0.6 时 fallback 到关键词分类。
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Tuple

from config.sub_brain import SUB_BRAIN_CONFIG_ID

logger = logging.getLogger("king_console.intent_classifier")

# 小模型已切到 QwenNext 副脑/小脑。
SMALL_MODEL_CONFIG_IDS = [SUB_BRAIN_CONFIG_ID]

INTENT_CATEGORIES = [
    "task_execute", "code_query", "doc_query", "chat", "config", "debug"
]

# 新 6 类 → 现有 intent_id 映射（供 chat_engine 兼容）
INTENT_TO_LEGACY = {
    "task_execute": "code_change",  # 或 pipeline_task，由关键词细分
    "code_query": "code_health",
    "doc_query": "evolution_suggest",
    "chat": "general_chat",
    "config": "system_status",
    "debug": "risk_alert",
}

_CONFIDENCE_THRESHOLD = 0.6
_CLASSIFY_PROMPT = """将用户消息分类为以下之一（只回复类别名，不要其他文字）：
task_execute - 执行任务、改代码、跑流水线
code_query - 问代码、问实现、技术问题
doc_query - 问文档、问说明、查资料
chat - 闲聊、问候、简单问答
config - 问配置、状态、设置
debug - 排错、报错、排查问题

用户消息："""


def _call_small_model(question: str) -> Tuple[str, float]:
    """调用小模型分类，返回 (intent, confidence)。失败时返回 ("", 0.0)。"""
    try:
        from scripts.model.model_gateway import ModelGateway
        gw = ModelGateway()
        prompt = _CLASSIFY_PROMPT + question.strip()[:500]
        for config_id in SMALL_MODEL_CONFIG_IDS:
            try:
                result = gw.chat(
                    prompt,
                    system_prompt="你是一个意图分类器。只输出一个类别名，不要解释。",
                    task_type="summarization",
                    config_id=config_id,
                )
                if not result.get("ok"):
                    continue
                raw = (result.get("content") or "").strip().lower()
                # 解析输出：可能是 "task_execute" 或 "task_execute\n" 或带前缀
                for cat in INTENT_CATEGORIES:
                    if cat in raw or raw == cat:
                        return (cat, 0.85)
                # 模糊匹配
                if raw:
                    for cat in INTENT_CATEGORIES:
                        if cat[:4] in raw or raw[:4] in cat:
                            return (cat, 0.65)
                return ("chat", 0.5)  # 无法解析时低置信度
            except Exception as e:
                logger.debug("intent_classifier config %s failed: %s", config_id, e)
                continue
    except Exception as e:
        logger.warning("intent_classifier model_gateway failed: %s", e)
    return ("", 0.0)


def classify_with_confidence(
    question: str,
    intent_rules: list = None,
) -> Tuple[str, float]:
    """
    意图分类（含置信度）。
    返回 (intent_id, confidence)。
    confidence < 0.6 时，调用方应 fallback 到大模型或通用处理。
    """
    if not question or not question.strip():
        return ("general_chat", 0.0)

    intent, conf = _call_small_model(question)
    if conf >= _CONFIDENCE_THRESHOLD and intent:
        return (intent, conf)

    # Fallback: 关键词分类（无置信度，视为 0.55 以触发 fallback 提示）
    from king_console.chat_engine import classify_intent
    legacy = classify_intent(question, intent_rules)
    # 将 legacy 映射回 6 类之一（近似）
    rev_map = {
        "code_change": "task_execute",
        "pipeline_task": "task_execute",
        "governance_action": "task_execute",
        "code_health": "code_query",
        "evolution_suggest": "doc_query",
        "system_status": "config",
        "task_planning": "task_execute",
        "risk_alert": "debug",
        "general_chat": "chat",
        "kg_query": "code_query",
    }
    mapped = rev_map.get(legacy, "chat")
    return (mapped, 0.55)


def classify_for_routing(question: str, intent_rules: list = None) -> str:
    """
    供 server_llm 调用的分类接口。
    返回 legacy intent_id（与现有路由兼容）。
    governance_action / kg_query 优先走关键词匹配。
    """
    from king_console.chat_engine import classify_intent
    legacy = classify_intent(question, intent_rules)
    if legacy in ("governance_action", "kg_query"):
        return legacy
    intent, conf = classify_with_confidence(question, intent_rules)
    legacy = INTENT_TO_LEGACY.get(intent, "general_chat")
    if intent == "task_execute":
        q = question.lower()
        if any(kw in q for kw in ["流水线", "pipeline", "画布", "节点", "workflow"]):
            return "pipeline_task"
        return "code_change"
    return legacy


# ── 误分类率监控（基于 chat.messages 统计）────────────────
def get_intent_metrics(days: int = 7) -> dict:
    """返回意图分类统计，供 /api/chat/intent-metrics。"""
    try:
        from king_console.chat_store import get_intent_metrics_from_db
        return get_intent_metrics_from_db(days)
    except Exception as e:
        logger.warning("intent_metrics failed: %s", e)
        return {"ok": False, "message": str(e), "by_intent": {}, "total": 0}
