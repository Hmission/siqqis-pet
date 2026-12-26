"""9D 记忆上下文注入器 (ADR-0240).

对接 9D 记忆独立存储，按任务提示词检索相关记忆并生成注入文本。
集成到 agent_router 的上下文装填管道中。

遵循漏斗记忆原则：无任务时不注入，零上下文浪费。

SSOT: docs/platform/NINE_D_MEMORY_INDEPENDENT_STORE_SSOT.md
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger("siqqis_core.context_injector")

# ── 9D 维度显示标签 ──
_DIMENSION_LABELS: Dict[str, str] = {
    "D1": "身份基底",
    "D2": "态势感知",
    "D3": "领域知识",
    "D4": "伤疤记忆",
    "D5": "链路上文",
    "D6": "知识检索",
    "D7": "大王锚定",
    "D7.5": "用户画像",
    "D8": "演化谱系",
    "D9": "任务图谱",
    "D_CONT": "连续性契约",
    "D_GOV": "治理记录",
    "": "通用",
}


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    en = len(text) - cn
    return int(cn / 1.5 + en / 4)


def _dimension_label(dim: str) -> str:
    return _DIMENSION_LABELS.get(dim, dim or "通用")


def inject_memory_context(
    task_hint: str = "",
    *,
    max_tokens: int = 500,
    max_items: int = 8,
    include_overview: bool = False,
    include_stale: bool = False,
) -> str:
    """主入口：按任务提示词检索并生成上下文注入文本。

    Args:
        task_hint: 任务描述（用于检索相关记忆）
        max_tokens: 注入内容 token 上限
        max_items: 最多注入条数
        include_overview: 是否在开头附加统计概览
        include_stale: 是否包含过期记忆

    Returns:
        格式化的注入文本，无匹配时返回空字符串
    """
    if not task_hint or not task_hint.strip():
        logger.debug("上下文注入跳过：无 task_hint")
        return ""

    try:
        from scripts.agent.nine_d_memory_api import search_memory as _search
    except ImportError:
        logger.debug("nine_d_memory_api 不可用，跳过注入")
        return ""

    memories = _search(
        query=task_hint,
        limit=max_items * 2,  # 多取一些用于去重和筛选
        include_stale=include_stale,
        use_kg=True,
    )

    if not memories:
        logger.debug("上下文注入跳过：无匹配记忆 (query=%s)", task_hint[:60])
        return ""

    return _format_injection(
        memories,
        max_tokens=max_tokens,
        max_items=max_items,
        include_overview=include_overview,
    )


def _format_injection(
    memories: List[dict],
    max_tokens: int,
    max_items: int,
    include_overview: bool,
) -> str:
    """将检索到的记忆格式化为注入文本。"""
    parts: list[str] = []
    token_budget = max_tokens

    # 概览头
    if include_overview:
        try:
            from scripts.agent.nine_d_memory_store import count as _count
            total = _count()
        except Exception:
            total = len(memories)
        overview = f"[9D 记忆注入 · 索引 {total} 条 · 匹配 {len(memories)} 条]"
        parts.append(overview)
        token_budget -= _estimate_tokens(overview) + 10

    # 维度分组
    grouped: Dict[str, list[dict]] = {}
    for mem in memories[:max_items]:
        dim = mem.get("dimension", "")
        grouped.setdefault(dim, []).append(mem)

    # 按维度输出
    dim_order = ["D7", "D4", "D5", "D8", "D1", "D2", "D3", "D6", "D9", "D_CONT", "D_GOV", ""]
    for dim in dim_order:
        if dim not in grouped:
            continue
        for mem in grouped[dim][:3]:
            label = _dimension_label(dim)
            header = f"[{label}] {mem.get('title', '')}"
            body = mem.get("content", "")
            if len(body) > 400:
                body = body[:397] + "…"

            snippet = f"{header}\n{body}"
            tok = _estimate_tokens(snippet)
            if token_budget - tok < 30:
                break
            parts.append(snippet)
            token_budget -= tok

        if token_budget < 100:
            break

    # 总 token 超出预算 → 尾部截断
    result = "\n\n---\n".join(parts)
    total_tok = _estimate_tokens(result)
    if total_tok > max_tokens:
        ratio = max_tokens / max(total_tok, 1)
        cut = int(len(result) * ratio * 0.9)
        result = result[:cut] + "\n…(截断)"

    return result


def inject_slim_overview(
    task_hint: str = "",
    max_tokens: int = 200,
) -> str:
    """轻量概览注入：仅注入标题 + 分类，不含内容。

    用于 cursor 环境下的极简注入（不占用过多上下文预算）。
    """
    if not task_hint or not task_hint.strip():
        return ""

    try:
        from scripts.agent.nine_d_memory_api import search_memory as _search
    except ImportError:
        return ""

    memories = _search(query=task_hint, limit=5, include_stale=False, use_kg=False)
    if not memories:
        return ""

    items = []
    for mem in memories[:5]:
        label = _dimension_label(mem.get("dimension", ""))
        items.append(f"- [{label}] {mem.get('title', '')}")

    result = "[9D 记忆速览]\n" + "\n".join(items)
    return result[:max_tokens * 4]  # 粗略估计 1 tok ≈ 4 字符


# ── 便捷函数 ──


def get_injection_for_agent(
    agent_id: str,
    task_hint: str,
    env: str = "console",
) -> str:
    """为特定 agent 生成上下文注入。

    Args:
        agent_id: 智能体 ID（用于 D1/D4 筛选）
        task_hint: 任务描述
        env: 环境 (console → 完整注入, cursor → 轻量注入)

    Returns:
        注入文本
    """
    if env == "cursor":
        return inject_slim_overview(task_hint)
    return inject_memory_context(task_hint, include_overview=True)
