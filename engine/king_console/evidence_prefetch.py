"""
8099 ThinkingLoop 确定性证据预取：知识库关键词命中 + doc_index 检索。
不依赖模型 function calling；配置见 king_console/config.json → llm_params。
"""
from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger("king_console.evidence_prefetch")


def _read_llm_params() -> Dict[str, Any]:
    try:
        from king_console.chat_engine import CONFIG_FILE, _read_json

        cfg = _read_json(CONFIG_FILE) or {}
        return cfg.get("llm_params") or {}
    except Exception as e:
        logger.debug("evidence_prefetch: no llm_params (%s)", e)
        return {}


def build_evidence_prefetch_block(user_message: str, *, recon_only: bool) -> str:
    """拼出注入 system 的预取块；recon_only 且未关闭 prefetch 时生效。"""
    if not recon_only:
        return ""
    text = (user_message or "").strip()
    if not text:
        return ""

    params = _read_llm_params()
    if params.get("prefetch_doc_index") is False:
        return ""

    max_chars = max(400, int(params.get("prefetch_max_chars", 2000)))
    max_doc_lines = max(5, int(params.get("prefetch_doc_max_lines", 25)))
    max_kb_chars = max(200, int(params.get("prefetch_kb_max_chars", 900)))

    chunks: list[str] = []

    try:
        from king_console.tools.knowledge_base import format_kb_context, match_knowledge

        kb_entries = match_knowledge(text)
        kb_ctx = format_kb_context(kb_entries) if kb_entries else ""
        if kb_ctx.strip():
            kb_ctx = kb_ctx.strip()
            if len(kb_ctx) > max_kb_chars:
                kb_ctx = kb_ctx[: max_kb_chars - 25] + "\n...(知识库片段已截断)"
            chunks.append("[知识库命中]\n" + kb_ctx)
    except Exception as e:
        logger.warning("evidence_prefetch KB: %s", e)

    keyword = text.split("\n")[0].strip()[:120]
    if len(keyword) >= 2:
        try:
            from scripts.search.project_search import search_docs

            lines = search_docs(keyword, brief=True)
            if lines:
                lines = lines[:max_doc_lines]
                body = "\n".join(lines)
                remain = max_chars - sum(len(c) + 2 for c in chunks)
                if len(body) > remain > 0:
                    body = body[: remain - 30] + "\n...(truncated)"
                elif remain <= 0:
                    body = ""
                if body:
                    chunks.append(
                        "[文档索引命中]\n"
                        + body
                        + "\n\n（以上为 data/doc_index.json 检索摘要；回答前可用 read_file 打开 path 核对。大改文档后请运行 "
                        "python scripts/search/build_all_indexes.py --only doc）"
                    )
        except Exception as e:
            logger.warning("evidence_prefetch doc_index: %s", e)

    if not chunks:
        return ""

    out = "\n\n".join(chunks)
    if len(out) > max_chars:
        out = out[: max_chars - 20] + "\n...(truncated)"
    return out
