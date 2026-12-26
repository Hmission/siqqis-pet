"""9D 记忆独立 API 层 (ADR-0240).

对标 Qoder UpdateMemory/SearchMemory 接口，提供：
- create_memory / search_memory / update_memory / delete_memory
- KG 语义增强检索
- 显式启用的 dormant Qoder bridge（默认关闭）
- 上下文按需注入

SSOT: docs/platform/NINE_D_MEMORY_INDEPENDENT_STORE_SSOT.md
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import nine_d_memory_store as _store

logger = logging.getLogger("siqqis_core.nine_d_memory_api")

# ── 9D 维度 → Qoder category 映射 ──
DIMENSION_CATEGORY_MAP = {
    "D1": "agent_identity",
    "D2": "system_situation",
    "D3": "domain_knowledge",
    "D4": "common_pitfalls_experience",
    "D5": "expert_experience",
    "D6": "knowledge_retrieval",
    "D7": "project_introduction",
    "D7.5": "user_behavior",
    "D8": "important_decision_experience",
    "D9": "task_graph",
    "D_CONT": "continuity_context",
    "D_GOV": "governance_record",
}

# ── Qoder category → 9D 维度反向映射 ──
CATEGORY_DIMENSION_MAP = {v: k for k, v in DIMENSION_CATEGORY_MAP.items()}

# Qoder 原生分类（无直接 9D 维度对应）
QODER_NATIVE_CATEGORIES = frozenset({
    "user_info", "user_hobby", "user_communication",
    "project_tech_stack", "project_build_configuration",
    "project_dependency_configuration", "project_ide_configuration",
    "project_scm_configuration", "project_environment_configuration",
    "project_introduction",
    "development_code_specification", "development_practice_specification",
    "development_test_specification", "development_comment_specification",
    "expert_experience", "learned_skill_experience",
    "task_summary_experience", "important_decision_experience",
    "common_pitfalls_experience", "task_breakdown_experience",
    "task_flow_experience", "tool_experience",
})


def _estimate_tokens(text: str) -> int:
    """粗估 token 数。"""
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    en = len(text) - cn
    return int(cn / 1.5 + en / 4)


def _category_to_dimension(category: str) -> str:
    """Qoder category → 9D dimension 反向映射。"""
    if category in CATEGORY_DIMENSION_MAP:
        return CATEGORY_DIMENSION_MAP[category]
    # D 开头的直接返回
    if category.startswith("D") and len(category) <= 6:
        return category
    return ""


def _dimension_to_category(dimension: str) -> str:
    """9D dimension → Qoder category 映射。"""
    return DIMENSION_CATEGORY_MAP.get(dimension, dimension)


# ── 主 API ──


def create_memory(
    title: str,
    content: str,
    *,
    category: str = "",
    dimension: str = "",
    keywords: str = "",
    usage_scenario: str = "",
    scope: str = "workspace",
    precedence: int = 0,
    stale_after_sec: Optional[int] = None,
    supersedes: Optional[list[str]] = None,
    metadata: Optional[dict] = None,
    sync_to_qoder: bool = False,
    stable_id: str = "",
) -> dict:
    """创建 9D 记忆，对标 Qoder UpdateMemory(action="create")。

    Args:
        title: 记忆标题（≤100 字符）
        content: 记忆内容
        category: 分类（Qoder category 或 9D dimension）
        dimension: 9D 维度 (D1-D9, D_CONT, D_GOV)
        keywords: 逗号分隔关键词
        usage_scenario: 使用场景
        scope: workspace / global
        precedence: 优先级
        stale_after_sec: 过期秒数
        supersedes: 被本记忆取代的 stable_id 列表
        metadata: 扩展元数据
        sync_to_qoder: 是否显式启用 dormant bridge 清单；默认 False，不写宿主

    Returns:
        创建的完整记录
    """
    # 自动推导 category/dimension
    if not category and dimension:
        category = _dimension_to_category(dimension)
    if not dimension and category:
        dimension = _category_to_dimension(category)

    # 生成 stable_id（维度前缀 + 时间戳 hash）；调用方提供确定性主键时优先采用
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    if not stable_id:
        stable_id = f"{dimension}:{ts}:{title[:30]}" if dimension else f"mem:{ts}:{title[:30]}"

    # 先写入 9D 存储
    record = _store.create(
        title=title,
        content=content,
        category=category,
        dimension=dimension,
        keywords=keywords,
        usage_scenario=usage_scenario,
        scope=scope,
        stable_id=stable_id,
        precedence=precedence,
        stale_after_sec=stale_after_sec,
        supersedes=supersedes,
        metadata=metadata,
    )

    # 显式 dormant bridge（默认关闭）
    if sync_to_qoder and not os.environ.get("SIQQIS_SKIP_QODER_SYNC"):
        _sync_to_qoder_async(record)

    return record


def upsert_memory_by_stable_id(
    stable_id: str,
    title: str,
    content: str,
    *,
    category: str = "",
    dimension: str = "",
    keywords: str = "",
    usage_scenario: str = "",
    scope: str = "workspace",
    precedence: int = 0,
    stale_after_sec: Optional[int] = None,
    supersedes: Optional[list[str]] = None,
    metadata: Optional[dict] = None,
    sync_to_qoder: bool = False,
) -> dict:
    """按稳定 ID 原子新增或更新 9D 记忆；默认不启用 dormant bridge。"""
    if not category and dimension:
        category = _dimension_to_category(dimension)
    if not dimension and category:
        dimension = _category_to_dimension(category)
    record = _store.upsert_by_stable_id(
        stable_id,
        title,
        content,
        category=category,
        dimension=dimension,
        keywords=keywords,
        usage_scenario=usage_scenario,
        scope=scope,
        precedence=precedence,
        stale_after_sec=stale_after_sec,
        supersedes=supersedes,
        metadata=metadata,
    )
    if sync_to_qoder and not os.environ.get("SIQQIS_SKIP_QODER_SYNC"):
        _sync_to_qoder_async(record, action="upsert")
    return record


def search_memory(
    query: str = "",
    *,
    keywords: str = "",
    category: str = "",
    dimension: str = "",
    scope: str = "",
    limit: int = 10,
    include_stale: bool = False,
    use_kg: bool = True,
) -> list[dict]:
    """检索 9D 记忆，对标 Qoder SearchMemory。

    检索策略（三级降级链）：
    1. PG tsvector 全文索引 + ILIKE 降级（JSON 模式内存过滤）
    2. KG 语义增强（若 use_kg=True）
    3. 按 precedence + 时间排序

    Args:
        query: 搜索查询词
        keywords: 逗号分隔关键词
        category: 按分类筛选
        dimension: 按维度筛选
        scope: 按作用域筛选
        limit: 返回上限
        include_stale: 是否包含过期记忆
        use_kg: 是否启用洋葱 KG 语义增强

    Returns:
        记忆列表
    """
    # L1: 存储层检索（PG tsvector 或 JSON 内存过滤）
    results = _store.search(
        query=query,
        category=category,
        dimension=dimension,
        keywords=keywords,
        scope=scope,
        limit=max(limit * 2, 20) if use_kg else limit,
        include_stale=include_stale,
    )

    # L2: KG 语义增强
    if use_kg and (query or keywords):
        kg_results = _kg_semantic_search(query or keywords)
        # 三态返回：None=KG 证据不可用 / []=查询完成但无候选 —— 两者都不贡献 KG 项，
        # 只有非空有效候选才参与下面的合并去重。
        if kg_results:
            # 合并去重（KG 结果优先级更高）
            existing_ids = {r["id"] for r in results}
            for kg_item in kg_results:
                if kg_item.get("id") and kg_item["id"] not in existing_ids:
                    results.insert(0, kg_item)
                    existing_ids.add(kg_item["id"])

    return results[:limit]


def update_memory(
    mem_id: str,
    *,
    title: Optional[str] = None,
    content: Optional[str] = None,
    category: Optional[str] = None,
    dimension: Optional[str] = None,
    keywords: Optional[str] = None,
    usage_scenario: Optional[str] = None,
    scope: Optional[str] = None,
    precedence: Optional[int] = None,
    stale_after_sec: Optional[int] = None,
    metadata: Optional[dict] = None,
    sync_to_qoder: bool = False,
) -> Optional[dict]:
    """更新 9D 记忆，对标 Qoder UpdateMemory(action="update")。

    Args:
        mem_id: 记忆 ID
        **kwargs: 要更新的字段（None 表示不更新）

    Returns:
        更新后的记录，不存在返回 None
    """
    record = _store.update(
        mem_id,
        title=title,
        content=content,
        category=category,
        dimension=dimension,
        keywords=keywords,
        usage_scenario=usage_scenario,
        scope=scope,
        precedence=precedence,
        stale_after_sec=stale_after_sec,
        metadata=metadata,
    )

    if record and sync_to_qoder and not os.environ.get("SIQQIS_SKIP_QODER_SYNC"):
        _sync_to_qoder_async(record, action="update")

    return record


def delete_memory(mem_id: str, soft: bool = True) -> bool:
    """删除 9D 记忆，对标 Qoder UpdateMemory(action="delete")。

    Args:
        mem_id: 记忆 ID
        soft: True=软删除，False=物理删除
    """
    return _store.delete(mem_id, soft=soft)


def get_memory(mem_id: str) -> Optional[dict]:
    """按 ID 获取记忆。"""
    return _store.get_by_id(mem_id)


def list_memories(
    category: str = "",
    dimension: str = "",
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """列出记忆（分页）。"""
    return _store.list_all(
        category=category,
        dimension=dimension,
        limit=limit,
        offset=offset,
    )


def get_stats() -> dict:
    """获取存储统计。"""
    return _store.get_stats()


# ── 上下文注入 ──


def get_context_injection(
    task_hint: str = "",
    max_tokens: int = 500,
    max_items: int = 8,
    include_overview: bool = False,
) -> str:
    """按任务提示词检索相关记忆，生成上下文注入文本。

    对标 Qoder 每轮自动注入的 <memory_overview>。
    遵循漏斗记忆原则：无 task_hint 时返回空串，不浪费上下文。

    Args:
        task_hint: 任务描述（用于关键词检索）
        max_tokens: 注入内容 token 上限
        max_items: 最多返回条数
        include_overview: 是否包含索引级概览

    Returns:
        格式化的注入文本（可能为空）
    """
    if not task_hint.strip():
        return ""

    # 检索相关记忆
    memories = search_memory(
        query=task_hint,
        limit=max_items,
        include_stale=False,
        use_kg=True,
    )

    if not memories:
        return ""

    # 组装注入文本
    parts: list[str] = []
    if include_overview:
        total = _store.count()
        parts.append(f"[9D 记忆索引] 共 {total} 条记忆，本次检索到 {len(memories)} 条相关")

    token_budget = max_tokens
    for mem in memories:
        label = f"[{mem.get('dimension', '?')}:{mem.get('category', '?')}]"
        snippet = f"{label} {mem.get('title', '')}\n{mem.get('content', '')[:300]}"
        tok = _estimate_tokens(snippet)
        if token_budget - tok < 50:
            break
        parts.append(snippet)
        token_budget -= tok

    return "\n\n---\n".join(parts)


# ── Qoder 桥接 ──


def _sync_to_qoder_async(record: dict, action: str = "create") -> None:
    """显式把记录排入 dormant bridge 清单（非阻塞）。

    该能力只生成 manifest 证据并回写 pending；没有默认 outbound 消费方，
    不写宿主 `.md` / `MEMORY.md`，也不代替原生组件执行宿主写入。
    """
    try:
        from scripts.agent.qoder_memory_bridge import (
            write_sync_manifest,
            SYNC_DIR,
        )
        # 构建同步条目
        category = record.get("category", "")
        qoder_category = category if category in QODER_NATIVE_CATEGORIES else "expert_experience"

        item = {
            "_dimension": record.get("dimension", ""),
            "stable_id": record.get("stable_id", ""),
            "title": record.get("title", "")[:80],
            "content": record.get("content", "")[:1500],
            "category": qoder_category,
            "usage_scenario": record.get("usage_scenario", ""),
            "keywords": record.get("keywords", ""),
        }

        extracted = {
            "pending": [item],
            "deletion_candidates": [],
            "stats": {"total_items": 1, "total_tokens": _estimate_tokens(item["content"])},
        }

        manifest = write_sync_manifest(extracted)
        # 回写 sync 状态
        _store.update(record["id"], sync_status="pending")

        logger.debug("9D→Qoder 双写已排入: %s", manifest.get("manifest_id", ""))
    except Exception as e:
        logger.warning("Qoder 双写失败（9D 存储不受影响）: %s", e)


# ── KG 语义检索 ──

# 只采信 provider 显式声明的正文证据；label/name/path/module 只是标题与溯源。
_KG_TEXT_FIELDS = ("summary", "description", "content", "details", "text")
_KG_TITLE_FIELDS = ("label", "name", "path", "module")
_KG_TEXT_MAX = 500
_KG_REASON_MAX = 200
_URL_CREDENTIALS = re.compile(r"(?P<scheme>[A-Za-z][\w+.-]*://)[^/\s]+@")


def _redact_kg_reason(reason: str, query: str = "") -> str:
    """截断并抹掉 URL userinfo 与 query 原文，保证降级日志不泄露凭据/检索词。"""
    if isinstance(query, str) and query:
        reason = reason.replace(query, "<query>")
    return _URL_CREDENTIALS.sub(r"\g<scheme>***@", reason)[:_KG_REASON_MAX]


def _kg_evidence_text(match: dict) -> str:
    """取显式正文证据；label/name/path/module 不得被伪造为正文。"""
    for field in _KG_TEXT_FIELDS:
        value = match.get(field)
        if isinstance(value, str):
            text = value.strip()
            if text:
                return text
    return ""


def _kg_relevance(match: dict) -> Any:
    for field in ("score", "relevance"):
        value = match.get(field)
        if value is not None:
            return value
    return "medium"


def _kg_candidate_from_match(match: Any) -> Optional[dict]:
    """把单条 provider 匹配转成候选；无有效 id 或正文证据时返回 None。"""
    if not isinstance(match, dict):
        return None
    raw_id = match.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    content = _kg_evidence_text(match)
    if not content:
        return None

    candidate: dict = {
        "id": raw_id.strip(),
        "title": "",
        "content": content[:_KG_TEXT_MAX],
        "dimension": "D6",
        "category": "knowledge_retrieval",
        "source": "kg_wenpu",
        "relevance": _kg_relevance(match),
        # 候选只是发现线索，不是记忆证明；消费方必须回到真实产物核验。
        "memory_proof": False,
    }
    for field in _KG_TITLE_FIELDS:
        value = match.get(field)
        if isinstance(value, str) and value.strip():
            candidate["title"] = value.strip()[:100]
            break
    for field in ("path", "module", "source_ref"):
        value = match.get(field)
        if isinstance(value, str) and value.strip():
            candidate["source_ref"] = value.strip()
            break
    return candidate


def _kg_matches_from_payload(payload: Any) -> tuple[Optional[list], str]:
    """把 Wenpu.ask() 返回物解析成候选列表；返回 (matches, 不可用原因)。

    Wenpu.ask() 是意图路由器，返回 {query,tier,matches,total,...} 信封；信封本身
    不是候选。直接 list 仅作为 provider 兼容路径保留。
    """
    if isinstance(payload, list):
        return payload, ""
    if not isinstance(payload, dict):
        return None, f"Wenpu.ask() 返回类型异常: {type(payload).__name__}"
    if payload.get("error"):
        code = payload.get("code")
        reason = "Wenpu.ask() 返回 error 信封"
        if isinstance(code, str) and code.strip():
            reason = f"{reason} (code={_redact_kg_reason(code.strip(), '')[:40]})"
        return None, reason
    if "matches" not in payload:
        return None, "Wenpu.ask() 信封缺少 matches 列表"
    matches = payload.get("matches")
    if not isinstance(matches, list):
        return None, "Wenpu.ask() 信封的 matches 不是列表"
    return matches, ""


def _kg_semantic_search(query: str) -> Optional[list[dict]]:
    """通过洋葱 KG Wenpu 做语义级候选发现（三态返回，只发现不证明）。

    - ``list[dict]``：至少一条有效候选（非空字符串 id ＋ 显式正文证据）；
    - ``[]``：查询完成，但没有任何候选；
    - ``None``：KG 证据不可用（导入/运行失败、error 信封、候选全无正文证据）。

    真实 ``Wenpu.find()`` → ``builtin.navigation._node_info()`` 的匹配只有
    id/type/label/path/module，没有正文；这类匹配只能供标题/溯源，不得冒充记忆
    正文，也不得用 label/path 编造内容。适配器不重复调用 ``find()``：路由已由
    ``ask()`` 完成。
    """
    try:
        from scripts.search.kg_wenpu.wenpu_core import Wenpu
    except ImportError as e:
        logger.warning(
            "KG 语义检索不可用（Wenpu 导入失败: %s），本轮仅用 9D 存储结果",
            _redact_kg_reason(f"{type(e).__name__}: {e}", query),
        )
        return None

    try:
        payload = Wenpu().ask(query)
    except Exception as e:
        logger.warning(
            "KG 语义检索不可用（%s），本轮仅用 9D 存储结果",
            _redact_kg_reason(f"{type(e).__name__}: {e}", query),
        )
        return None

    matches, unavailable_reason = _kg_matches_from_payload(payload)
    if matches is None:
        is_error_envelope = isinstance(payload, dict) and bool(payload.get("error"))
        log = logger.warning if is_error_envelope else logger.debug
        log("KG 语义检索不可用（%s），本轮仅用 9D 存储结果", unavailable_reason)
        return None
    if not matches:
        return []

    candidates: list[dict] = []
    seen_ids: set[str] = set()
    for match in matches:
        candidate = _kg_candidate_from_match(match)
        if candidate is None or candidate["id"] in seen_ids:
            continue
        seen_ids.add(candidate["id"])
        candidates.append(candidate)

    if not candidates:
        logger.debug(
            "KG 语义检索不可用（%d 条候选均无可用正文证据），本轮仅用 9D 存储结果",
            len(matches),
        )
        return None
    return candidates


# ── 迁移 ──


def migrate_from_qoder_memories(memories: list[dict]) -> int:
    """从 Qoder SearchMemory 结果批量导入到 9D 存储。

    Args:
        memories: Qoder SearchMemory 返回的记忆列表

    Returns:
        导入数量
    """
    count = 0
    for mem in memories:
        if not isinstance(mem, dict):
            continue
        try:
            category = mem.get("category", "")
            create_memory(
                title=mem.get("title", ""),
                content=mem.get("content", ""),
                category=category,
                dimension=_category_to_dimension(category),
                keywords=mem.get("keywords", ""),
                usage_scenario=mem.get("usage_scenario", ""),
                scope=mem.get("scope", "workspace"),
                precedence=0,
                metadata={
                    "qoder_id": mem.get("id", ""),
                    "qoder_memory_id": mem.get("memory_id", ""),
                    "migrated_at": datetime.now(timezone.utc).isoformat(),
                },
                sync_to_qoder=False,  # 迁移时不双写
            )
            count += 1
        except Exception as e:
            logger.warning("Qoder 记忆迁移跳过: %s", e)

    logger.info("Qoder→9D 迁移完成: %d 条", count)
    return count
