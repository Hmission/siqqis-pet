# <!-- D-FORMAT:v1 -->
"""
hybrid.py — 问谱混合搜索：图谱结构 + 向量语义 → RRF 融合排序。

设计原则:
  - 向量服务可用 → 混合排序（图谱 + 向量）
  - 向量服务不可用 → 纯图谱查询（零退化）
  - 向量文件不存在 → 跳过向量层，日志 warning
  - RRF k=60，公平融合不同来源的排序

用法 (内部):
  from scripts.search.kg_wenpu.builtin.hybrid import hybrid_search, vector_search_domains

集成点:
  - Wenpu.where_is()  → 图谱结果 + 向量补充
  - Wenpu.related_docs() → 图谱BFS + 向量语义召回
  - Wenpu.ask() → 语义意图时先做 hybrid_search
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[4]
_VECTORS_DIR = _PROJECT_ROOT / "data" / "vectors"

# 域 → 向量文件映射
_DOMAIN_VECTOR_FILES = {
    "code": "code_vectors.json",
    "docs": "doc_vectors.json",
    "logs": "log_vectors.json",
    "rules": "rule_vectors.json",
}


def _load_domain_vectors(domain: str) -> Optional[Dict[str, Any]]:
    """加载单个域的向量索引。"""
    fname = _DOMAIN_VECTOR_FILES.get(domain)
    if not fname:
        return None
    vf = _VECTORS_DIR / fname
    if not vf.exists():
        return None
    try:
        return json.loads(vf.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("加载向量文件失败 %s: %s", vf, e)
        return None


def _infer_type(file_path: str) -> str:
    """从文件路径推断类型标签。"""
    if not file_path:
        return "file"
    if file_path.startswith("docs/platform"):
        return "platform_doc"
    if file_path.startswith("docs/adr"):
        return "adr"
    if file_path.startswith("docs/engine"):
        return "engine_doc"
    if file_path.startswith("docs/pipeline"):
        return "pipeline_doc"
    if file_path.startswith("docs/governance") or file_path.startswith("docs/_governance"):
        return "governance_doc"
    if file_path.startswith("docs/sop"):
        return "sop"
    if file_path.endswith(".py"):
        return "code"
    return "doc"


def _search_legacy_json(
    query: str,
    *,
    domains: Optional[List[str]] = None,
    top_k: int = 20,
) -> List[Dict[str, Any]]:
    """向量语义搜索正源：data/vectors/ JSON 向量逐余弦计算（2026-11-17 B1 转正）。"""
    try:
        import numpy as np
        from scripts.model.model_gateway import ModelGateway
    except ImportError:
        logger.warning("numpy 不可用，跳过向量搜索")
        return []

    gw = ModelGateway()
    result = gw.embed([query])
    if not result.get("ok") or not result.get("embeddings"):
        logger.debug("向量服务不可用: %s", result.get("error", "unknown"))
        return []

    q_vec = np.array(result["embeddings"][0], dtype=np.float32)
    q_norm = np.linalg.norm(q_vec) + 1e-9

    all_candidates: List[Tuple[float, Dict[str, Any]]] = []

    for domain in domains:
        data = _load_domain_vectors(domain)
        if not data:
            continue
        blocks = data.get("blocks", [])
        for block in blocks:
            emb = block.get("embedding") or block.get("vector")
            if not emb:
                continue
            b_vec = np.array(emb, dtype=np.float32)
            cos = float(np.dot(q_vec, b_vec) / (q_norm * (np.linalg.norm(b_vec) + 1e-9)))
            block_copy = dict(block)
            block_copy["_score"] = round(cos, 4)
            block_copy["_domain"] = domain
            block_copy["_source"] = "legacy_vector"
            all_candidates.append((cos, block_copy))

    all_candidates.sort(key=lambda x: x[0], reverse=True)
    return [b for _, b in all_candidates[:top_k]]


def vector_search_domains(
    query: str,
    *,
    domains: Optional[List[str]] = None,
    top_k: int = 20,
) -> List[Dict[str, Any]]:
    """跨域向量语义搜索（Phase A1 升级版）。

    数据源: data/vectors/ JSON 向量（legacy 正源；2026-11-17 B1 收口）

    Args:
        query: 查询文本
        domains: 域列表，默认 ["docs", "code"]
        top_k: 每域返回数量（合并后可能超过此值）

    Returns:
        按余弦相似度排序的向量搜索结果列表。
        每条结果含: id, file, type, summary, _score, _domain
    """
    if domains is None:
        domains = ["docs", "code"]

    # 2026-11-17 B1：data/vectors/ legacy JSON 向量为唯一正源
    # （GPU numpy 索引层 data/rag/ 从未建成，已随本次退役删除）
    return _search_legacy_json(query, domains=domains, top_k=top_k)


def _graph_keyword_search(query: str, top_k: int = 20) -> List[Dict[str, Any]]:
    """图谱关键词搜索 — 用 lite 引擎的 find_node。

    Args:
        query: 查询文本
        top_k: 返回数量

    Returns:
        图谱匹配结果列表，每条含 _source="graph"
    """
    try:
        from scripts.search.kg_wenpu.wenpu_core import _load_lite_engine
        from scripts.search.kg_wenpu.builtin.navigation import _keyword_to_stem, _node_info

        engine = _load_lite_engine()
        if not engine:
            return []

        stem = _keyword_to_stem(query)
        found = engine.find_node(stem)
        if not found:
            return []

        results = []
        for nid in found[:top_k]:
            info = _node_info(engine, nid) if callable(_node_info) else {}
            results.append({
                "id": nid,
                "type": info.get("type", ""),
                "path": info.get("path", ""),
                "label": info.get("label", ""),
                "_source": "graph",
                "_score": 1.0,  # 图谱精确匹配默认高分
            })
        return results
    except Exception as e:
        logger.warning("图谱关键词搜索失败: %s", e)
        return []


def _rrf_merge(
    graph_results: List[Dict[str, Any]],
    vec_results: List[Dict[str, Any]],
    k: int = 60,
    graph_weight: float = 1.0,
    vec_weight: float = 0.8,
) -> List[Dict[str, Any]]:
    """Reciprocal Rank Fusion — 公平融合不同排序源的搜索结果。

    RRF 公式: score(d) = Σ weight_i / (k + rank_i(d))

    Args:
        graph_results: 图谱精确匹配结果
        vec_results: 向量语义搜索结果
        k: RRF 平滑常数（默认 60）
        graph_weight: 图谱结果权重
        vec_weight: 向量结果权重

    Returns:
        按 RRF 得分降序排列的合并结果
    """
    merged: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    for rank, item in enumerate(graph_results):
        nid = item.get("id", str(rank))
        rrf_score = graph_weight / (k + rank + 1)
        if nid in merged:
            merged[nid] = (merged[nid][0] + rrf_score, merged[nid][1])
        else:
            merged[nid] = (rrf_score, item)

    for rank, item in enumerate(vec_results):
        nid = item.get("id", str(rank + 10000))
        rrf_score = vec_weight / (k + rank + 1)
        if nid in merged:
            merged[nid] = (merged[nid][0] + rrf_score, merged[nid][1])
        else:
            merged[nid] = (rrf_score, item)

    ranked = sorted(merged.values(), key=lambda x: x[0], reverse=True)
    for score, item in ranked:
        item["_rrf_score"] = round(score, 4)
    return [item for _, item in ranked]


def hybrid_search(
    query: str,
    *,
    top_k: int = 10,
    domains: Optional[List[str]] = None,
    include_vector: bool = True,
) -> Dict[str, Any]:
    """问谱混合搜索：图谱 + 向量 → RRF 融合。

    这是问谱的增强语义层。当向量服务可用时，结合图谱精确匹配和向量语义召回，
    使用 RRF 公平融合两种结果。向量不可用时退化为纯图谱查询。

    Args:
        query: 查询文本
        top_k: 返回数量
        domains: 向量搜索域 (默认 ["docs", "code"])
        include_vector: 是否包含向量搜索（设为 False 可强制纯图谱）

    Returns:
        {
            "ok": True,
            "results": [...],
            "sources": ["graph", "vector"],  # 实际使用的数据源
            "query": query,
            "_elapsed_s": 0.0,
        }
    """
    t0 = time.monotonic()
    sources_used: List[str] = ["graph"]

    # 图谱精确匹配
    graph_results = _graph_keyword_search(query, top_k=top_k * 2)

    # 向量语义搜索（legacy JSON 正源）
    vec_results: List[Dict[str, Any]] = []
    if include_vector:
        try:
            vec_results = vector_search_domains(query, domains=domains, top_k=top_k * 2)
            if vec_results:
                # 报告实际使用的向量源
                src = vec_results[0].get("_source", "vector") if vec_results else "vector"
                sources_used.append(src)
        except Exception as e:
            logger.warning("向量搜索失败，仅使用图谱结果: %s", e)

    # RRF 混合排序
    if vec_results:
        results = _rrf_merge(graph_results, vec_results, k=60)
    else:
        results = graph_results

    elapsed = time.monotonic() - t0
    return {
        "ok": True,
        "results": results[:top_k],
        "total": len(results),
        "sources": sources_used,
        "query": query,
        "_elapsed_s": round(elapsed, 3),
    }


def vector_enrich(
    graph_results: Dict[str, Any],
    query: str,
    *,
    domains: Optional[List[str]] = None,
    enrich_key: str = "docs",
) -> Dict[str, Any]:
    """用向量搜索结果补充图谱查询结果。

    用于 where_is / related_docs 的增强：保留原有图谱结果结构，
    额外附加向量语义召回的补充项。

    Args:
        graph_results: 现有的图谱查询结果
        query: 原始查询文本
        domains: 向量搜索域
        enrich_key: 在结果中附加的键名 (默认 "vector_enriched")

    Returns:
        增强后的结果字典
    """
    try:
        vec_results = vector_search_domains(query, domains=domains, top_k=10)
    except Exception as e:
        logger.warning("向量增强失败: %s", e)
        vec_results = []

    if not vec_results:
        graph_results["_vector_available"] = False
        return graph_results

    # 去重：向量结果中尚未在图谱结果里的
    existing_ids = set()
    for section in ["code", "docs", "affected", "matches"]:
        for item in graph_results.get(section, []):
            existing_ids.add(item.get("id", ""))

    enriched = []
    for v in vec_results:
        if v.get("id") not in existing_ids:
            enriched.append({
                "id": v.get("id", ""),
                "file": v.get("file", ""),
                "type": v.get("type", ""),
                "summary": v.get("summary", ""),
                "_score": v.get("_score", 0),
                "_domain": v.get("_domain", ""),
                "_source": "vector",
            })

    # v1.4 fix: extend not overwrite
    if enrich_key in graph_results and isinstance(graph_results[enrich_key], list):
        graph_results[enrich_key].extend(enriched)
    else:
        graph_results[enrich_key] = enriched
    graph_results["_vector_available"] = True

    return graph_results
