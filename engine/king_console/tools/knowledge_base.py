"""
硅炁街道委员会知识库 — 关键词匹配 + 知识检索。

提供：
- load_knowledge_base(): 加载并缓存 config/knowledge_base.json
- match_knowledge(question): 关键词匹配，返回命中条目
- query_knowledge_base(topic): Tool-Calling 入口（供 LLM 主动调用）
- format_kb_context(entries): 将命中条目格式化为注入上下文字符串
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("king_console.tools.kb")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
KB_FILE = BASE_DIR / "config" / "knowledge_base.json"

# ── 内存缓存 ──────────────────────────────────────────────
_kb_cache: Optional[Dict] = None


def load_knowledge_base(force_reload: bool = False) -> Dict:
    """加载并缓存 knowledge_base.json。

    首次调用从磁盘读取，后续直接返回缓存。
    传入 force_reload=True 可强制重新读取。
    """
    global _kb_cache
    if _kb_cache is not None and not force_reload:
        return _kb_cache

    if not KB_FILE.exists():
        logger.warning("[KB] 知识库文件不存在: %s", KB_FILE)
        _kb_cache = {"entries": [], "retrieval_config": {}, "response_style_hint": ""}
        return _kb_cache

    try:
        with open(KB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        _kb_cache = data
        logger.info("[KB] 知识库已加载: %d 条知识条目", len(data.get("entries", [])))
        return _kb_cache
    except Exception as e:
        logger.error("[KB] 加载知识库失败: %s", e)
        _kb_cache = {"entries": [], "retrieval_config": {}, "response_style_hint": ""}
        return _kb_cache


def match_knowledge(question: str) -> List[Dict]:
    """关键词匹配，返回命中的知识条目列表（按命中关键词数降序）。

    Args:
        question: 用户问题原文

    Returns:
        命中条目列表，每条为 {"id", "title", "content", "keywords", "hits"} 格式。
        最多返回 max_entries_per_query 条。
    """
    if not question or not question.strip():
        return []

    kb = load_knowledge_base()
    entries = kb.get("entries", [])
    config = kb.get("retrieval_config", {})
    max_entries = config.get("max_entries_per_query", 2)
    min_hits = config.get("min_keyword_hits", 1)

    ql = question.lower().strip()
    results = []

    for entry in entries:
        keywords = entry.get("keywords", [])
        hits = sum(1 for kw in keywords if kw in ql)
        if hits >= min_hits:
            results.append({
                "id": entry.get("id", ""),
                "title": entry.get("title", ""),
                "content": entry.get("content", ""),
                "keywords": keywords,
                "hits": hits,
            })

    # 按命中数降序排列
    results.sort(key=lambda x: -x["hits"])
    matched = results[:max_entries]

    if matched:
        logger.info("[KB] 命中 %d 条知识 (展示前%d): %s",
                     len(results), len(matched),
                     ", ".join(f"{e['title']}({e['hits']}hits)" for e in matched))
    return matched


def query_knowledge_base(topic: str) -> Dict[str, Any]:
    """Tool-Calling 入口 — 供 LLM 主动查询知识库。

    Args:
        topic: 查询主题关键词，如 "党建引领"、"网格治理"

    Returns:
        {"ok": True, "matched": [...], "style_hint": "..."} 或错误信息
    """
    if not topic or not topic.strip():
        return {"ok": False, "error": "请提供查询主题关键词"}

    matched = match_knowledge(topic)
    if not matched:
        for chunk in re.split(r"[\s\?\uFF1F\u3001\uFF0C,。;；、]+", topic):
            c = chunk.strip()
            if len(c) < 2:
                continue
            matched = match_knowledge(c)
            if matched:
                break
    kb = load_knowledge_base()
    style_hint = kb.get("response_style_hint", "")

    if not matched:
        return {
            "ok": True,
            "matched": [],
            "message": f"未找到与「{topic}」相关的知识条目",
            "style_hint": style_hint,
        }

    return {
        "ok": True,
        "matched": [
            {"id": e["id"], "title": e["title"], "content": e["content"]}
            for e in matched
        ],
        "style_hint": style_hint,
    }


def format_kb_context(entries: List[Dict]) -> str:
    """将命中条目格式化为注入上下文字符串。

    采用 Labeled Blocks 模式，每条知识用标签隔离。

    Args:
        entries: match_knowledge() 返回的条目列表

    Returns:
        格式化的知识上下文字符串，可直接注入 user message
    """
    if not entries:
        return ""

    kb = load_knowledge_base()
    style_hint = kb.get("response_style_hint", "")

    parts = []
    if style_hint:
        parts.append(f"【回答要求】{style_hint}")

    for i, entry in enumerate(entries, 1):
        title = entry.get("title", f"知识{i}")
        content = entry.get("content", "")
        parts.append(f"【知识{i}: {title}】\n{content}")

    return "\n\n".join(parts)
