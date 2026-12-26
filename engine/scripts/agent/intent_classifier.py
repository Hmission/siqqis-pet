"""
意图分类引擎 v1.0 — 本地8b语义分类 + 关键词兜底

职责：
  - 读取 config/agent_intents.json 意图分类配置
  - 调用本地 Ollama 8b 模型做语义意图分类
  - 失败时回退到关键词匹配算法
  - 返回推荐 agent_id + 置信度 + 是否需要鸿雁规划

调用方式：
  python scripts/agent/intent_classifier.py "画布节点保存后引脚丢失"
  python scripts/agent/intent_classifier.py --raw "前端那个球不亮了"

程序化调用：
  from scripts.agent.intent_classifier import classify_intent
  result = classify_intent(user_input)

设计约束：
  - 8b 模型延迟硬上限 3s，超时自动降级关键词匹配
  - 分类结果不阻塞路由，仅作为路由建议增强
  - 所有分类走同一个 prompt 模板，不做微调

修改前置条件：
  - 读取 config/agent_intents.json 理解意图类别与关键词映射
  - 读取 scripts/agent/agent_router_registry.py 理解 AGENT_REGISTRY
  - 理解该模块是路由增强层，不替代 agent_router.py 的关键词路由

修改约束：
  - 不引入新的路由协议，仅增强路由建议
  - LLM 调用超时 < 3s，关键字匹配 < 10ms
  - 新增意图类别需要同步更新 config/agent_intents.json
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_CONFIG_PATH = _PROJECT_ROOT / "config" / "agent_intents.json"

# ── 默认意图配置（文件不存在时使用）────────────────
_DEFAULT_INTENTS: list[dict] = [
    {
        "id": "analysis",
        "primary_agent": "nv-yao",
        "fallback_agent": None,
        "needs_planning": False,
        "complexity_tier": "T2",
        "keywords": ["分析", "评估", "建议", "想法", "闲聊"],
    }
]


def _load_intents() -> list[dict]:
    """加载意图配置，文件不存在时返回默认配置。"""
    try:
        if _CONFIG_PATH.exists():
            raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
            return raw.get("intent_categories", _DEFAULT_INTENTS)
    except (OSError, json.JSONDecodeError):
        pass
    return _DEFAULT_INTENTS


def _load_llm_config() -> dict:
    """加载 LLM 配置段。"""
    try:
        if _CONFIG_PATH.exists():
            raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
            return raw.get("llm_config", {})
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _load_fallback_config() -> dict:
    """加载关键词兜底策略配置段。"""
    try:
        if _CONFIG_PATH.exists():
            raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
            return raw.get("fallback_strategy", {})
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _build_intent_list_text(intents: list[dict]) -> str:
    """把意图类别列表转成 LLM prompt 可读文本。"""
    lines = []
    for intent in intents:
        keywords_str = ", ".join(intent.get("keywords", [])[:5])
        lines.append(
            f"- {intent['id']} ({intent.get('label', intent['id'])}): {intent.get('description_zh', '')} | 关键词示例: {keywords_str}"
        )
    return "\n".join(lines)


def classify_by_llm(user_input: str, intents: list[dict], config: dict) -> dict | None:
    """使用本地 8b 模型做语义意图分类。超时或失败返回 None。"""
    model = config.get("model", "qwen3-8b")
    timeout_ms = config.get("timeout_ms", 3000)
    temperature = config.get("temperature", 0.1)
    max_tokens = config.get("max_tokens", 256)
    prompt_template = config.get("prompt_template", "")

    intent_list_text = _build_intent_list_text(intents)
    prompt = prompt_template.replace("{intent_list}", intent_list_text).replace("{user_input}", user_input)

    try:
        import subprocess

        # Windows: 使用 CREATE_NO_WINDOW 避免弹窗
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

        result = subprocess.run(
            [
                "ollama",
                "run",
                model,
                "--format",
                "json",
                "--options",
                f"temperature={temperature}",
                "--options",
                f"num_predict={max_tokens}",
            ],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=timeout_ms / 1000.0,
            creationflags=creationflags, encoding="utf-8", errors="replace",
        )

        if result.returncode != 0:
            return None

        raw_output = (result.stdout or "").strip()
        if not raw_output:
            return None

        # 提取 JSON（可能被 markdown 代码块包裹）
        json_match = re.search(r"\{[^{}]*\}", raw_output, re.DOTALL)
        if not json_match:
            return None

        parsed = json.loads(json_match.group(0))
        intent_id = parsed.get("intent_id", "")
        confidence = float(parsed.get("confidence", 0))
        reasoning = parsed.get("reasoning", "")

        if not intent_id or confidence <= 0:
            return None

        return {
            "intent_id": intent_id,
            "confidence": min(confidence, 1.0),
            "method": "llm",
            "reasoning": reasoning,
        }

    except subprocess.TimeoutExpired:
        return None
    except (OSError, json.JSONDecodeError, ValueError, FileNotFoundError):
        return None


def classify_by_keywords(user_input: str, intents: list[dict], config: dict) -> dict:
    """关键词匹配兜底分类。按关键词命中数排序，取最高分。"""
    min_overlap = config.get("min_keyword_overlap", 1)
    ambiguous_threshold = config.get("ambiguous_threshold", 0.5)
    default_intent = config.get("default_intent", "analysis")

    input_lower = user_input.lower()
    scored: list[tuple[str, int, float]] = []

    for intent in intents:
        keywords = intent.get("keywords", [])
        if not keywords:
            continue

        hits = sum(1 for kw in keywords if kw.lower() in input_lower)
        if hits < min_overlap:
            continue

        # 归一化分数：命中数 / 关键词总数
        score = hits / max(len(keywords), 1)
        scored.append((intent["id"], hits, score))

    if not scored:
        return {
            "intent_id": default_intent,
            "confidence": 0.1,
            "method": "keyword_fallback",
            "reasoning": f"无关键词命中，使用默认意图 {default_intent}",
        }

    # 按分数降序排列
    scored.sort(key=lambda x: x[1], reverse=True)
    best_id, best_hits, best_score = scored[0]

    # 如果最高分低于模糊阈值，标记为低置信度
    is_ambiguous = best_score < ambiguous_threshold or (len(scored) > 1 and scored[1][1] >= best_hits - 1)

    return {
        "intent_id": best_id,
        "confidence": round(best_score, 2),
        "method": "keyword_match",
        "reasoning": f"关键词命中: {best_hits}个 (分数: {best_score:.2f})",
        "ambiguous": is_ambiguous,
        "all_matches": [{"id": s[0], "hits": s[1], "score": round(s[2], 2)} for s in scored[:3]],
    }


def resolve_agent(intent_id: str, intents: list[dict]) -> dict:
    """根据意图 ID 解析推荐智能体。"""
    for intent in intents:
        if intent["id"] == intent_id:
            return {
                "suggested_agent": intent.get("primary_agent", "nv-yao"),
                "fallback_agent": intent.get("fallback_agent"),
                "needs_planning": intent.get("needs_planning", False),
                "complexity_tier": intent.get("complexity_tier", "T2"),
                "intent_label": intent.get("label", intent_id),
            }
    return {
        "suggested_agent": "nv-yao",
        "fallback_agent": None,
        "needs_planning": False,
        "complexity_tier": "T2",
        "intent_label": intent_id,
    }


def classify_intent(user_input: str) -> dict:
    """主入口：意图分类。

    Args:
        user_input: 用户原始输入文本

    Returns:
        {
            "ok": true,
            "intent_id": "debug_canvas",
            "intent_label": "画布/节点调试",
            "suggested_agent": "liu-yi-fei",
            "fallback_agent": "zhuo-mu-niao",
            "confidence": 0.87,
            "method": "llm" | "keyword_match" | "keyword_fallback",
            "needs_planning": false,
            "complexity_tier": "T2",
            "reasoning": "...",
            "elapsed_ms": 1234,
            "llm_attempted": true,
        }
    """
    start_time = time.time()
    user_input = (user_input or "").strip()

    if not user_input:
        elapsed = int((time.time() - start_time) * 1000)
        return {
            "ok": True,
            "intent_id": "analysis",
            "intent_label": "分析/咨询",
            "suggested_agent": "nv-yao",
            "fallback_agent": None,
            "confidence": 0.0,
            "method": "empty_input",
            "needs_planning": False,
            "complexity_tier": "T2",
            "reasoning": "空输入，默认分析意图",
            "elapsed_ms": elapsed,
        }

    intents = _load_intents()
    llm_config = _load_llm_config()
    fallback_config = _load_fallback_config()

    # Step 1: 尝试 LLM 分类
    llm_result = classify_by_llm(user_input, intents, llm_config)
    llm_attempted = True

    if llm_result:
        intent_id = llm_result["intent_id"]
        confidence = llm_result["confidence"]
        method = "llm"

        # 验证 LLM 返回的 intent_id 是否有效
        valid_ids = {i["id"] for i in intents}
        if intent_id not in valid_ids:
            # LLM 返回了无效意图——退化到关键词
            kw_result = classify_by_keywords(user_input, intents, fallback_config)
            intent_id = kw_result["intent_id"]
            confidence = kw_result["confidence"]
            method = "keyword_match"
            reasoning = f"LLM 返回无效意图 ({llm_result['intent_id']})，退化关键词匹配"
        else:
            reasoning = llm_result.get("reasoning", "")
    else:
        # Step 2: LLM 失败 → 关键词兜底
        kw_result = classify_by_keywords(user_input, intents, fallback_config)
        intent_id = kw_result["intent_id"]
        confidence = kw_result["confidence"]
        method = kw_result["method"]
        reasoning = kw_result.get("reasoning", "")
        llm_attempted = False

    agent_info = resolve_agent(intent_id, intents)
    elapsed = int((time.time() - start_time) * 1000)

    return {
        "ok": True,
        "intent_id": intent_id,
        "intent_label": agent_info.get("intent_label", intent_id),
        "suggested_agent": agent_info["suggested_agent"],
        "fallback_agent": agent_info.get("fallback_agent"),
        "confidence": confidence,
        "method": method,
        "needs_planning": agent_info["needs_planning"],
        "complexity_tier": agent_info["complexity_tier"],
        "reasoning": reasoning,
        "elapsed_ms": elapsed,
        "llm_attempted": llm_attempted,
    }


# ── CLI 入口 ──────────────────────────────────────
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="意图分类引擎")
    parser.add_argument("text", nargs="+", help="用户输入文本")
    parser.add_argument("--raw", action="store_true", help="输出纯 JSON（不含额外信息）")
    args = parser.parse_args()

    user_input = " ".join(args.text)
    result = classify_intent(user_input)

    if args.raw:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
