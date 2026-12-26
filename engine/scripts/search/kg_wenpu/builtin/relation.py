"""
builtin/relation.py — 内置关系查询 (lite-first)

问谱核心: 问什么答什么，初始上下文最小。
  - 默认走 lite（500 节点, 0.1s），谱不到返回 miss
  - 绝不自动加载 full graph

提供:
  - rel_related_docs: 文档导航（lite → miss）
  - rel_chain: 链路追踪（lite → miss）
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

_PROJECT_ROOT = Path(__file__).resolve().parents[4]


def _load_lite_engine():
    """精简层 GraphEngine（共享 navigation.py 的缓存实例）。"""
    from scripts.search.kg_wenpu.builtin.navigation import _load_lite_engine as _shared
    return _shared()


def _node_info(engine, nid: str) -> Dict[str, Any]:
    """从 engine.nodes 提取节点摘要。"""
    node = engine.nodes.get(nid, {}) if hasattr(engine, "nodes") else {}
    meta = node.get("meta", {}) if isinstance(node, dict) else {}
    return {
        "id": nid,
        "type": node.get("type", "") if isinstance(node, dict) else "",
        "label": node.get("label", "") if isinstance(node, dict) else "",
        "path": meta.get("path", "") if isinstance(meta, dict) else "",
    }


def _record(method: str, keyword: str, status: str, elapsed: float):
    from scripts.search.kg_wenpu.feedback import record_query
    record_query(method, keyword, status, elapsed_s=elapsed)


_DOC_EDGE_TYPES = frozenset({"documents", "documented_by", "relates", "references_doc", "describes"})


# ---------------------------------------------------------------------------
# rel_related_docs: 文档导航（lite → miss）
# ---------------------------------------------------------------------------

def rel_related_docs(topic: str) -> Optional[Dict[str, Any]]:
    """Find documents related to a topic. Uses lite graph only.

    Strategy:
      1. find_node(topic) in lite → get matching nodes
      2. Filter for doc_* / mod_* nodes
      3. Follow doc-related edges within lite
    """
    t0 = time.monotonic()

    engine = _load_lite_engine()
    if not engine:
        _record("related_docs", topic, "miss", 0.0)
        return None

    found = engine.find_node(topic)
    doc_results = []

    if found:
        found_set = set(found[:30])
        for nid in found[:30]:
            info = _node_info(engine, nid)
            ntype = info["type"]
            if "doc" in ntype.lower() or "mod" in ntype.lower():
                doc_results.append(info)

        # Follow doc-related edges within lite (用 engine.edges)
        edges = engine.edges if hasattr(engine, "edges") else []
        seen_ids = {d["id"] for d in doc_results}
        for edge in edges:
            src = edge.get("source", "") if isinstance(edge, dict) else ""
            tgt = edge.get("target", "") if isinstance(edge, dict) else ""
            rel = edge.get("relation", edge.get("type", "")) if isinstance(edge, dict) else ""
            if rel not in _DOC_EDGE_TYPES:
                continue
            if src in found_set or tgt in found_set:
                doc_id = tgt if src in found_set else src
                if doc_id not in seen_ids:
                    seen_ids.add(doc_id)
                    doc_results.append({"id": doc_id, "relation": rel})

    # ── 路径推断降级: doc 边为零时，通过路径目录名推断关联文档 ──
    if not doc_results:
        all_nodes = engine.nodes if hasattr(engine, "nodes") else {}
        doc_nodes = {nid: nd for nid, nd in all_nodes.items()
                     if isinstance(nd, dict) and nd.get("type") == "doc"}
        if doc_nodes and found:
            # 收集查询命中的代码节点路径目录部分
            code_dirs = set()
            for nid in found[:30]:
                info = _node_info(engine, nid)
                fpath = info.get("path", "")
                if fpath:
                    parts = fpath.replace("\\", "/").split("/")
                    for p in parts[:-1]:  # 排除文件名
                        if p and p not in ("src", "web_ui", "static"):
                            code_dirs.add(p.lower())

            # 对每个 doc 节点做路径/标签/模块匹配
            topic_lower = topic.lower()
            for doc_id, doc_data in doc_nodes.items():
                doc_meta = doc_data.get("meta", {}) if isinstance(doc_data, dict) else {}
                doc_path = doc_meta.get("path", "")
                doc_label = doc_data.get("label", "") if isinstance(doc_data, dict) else ""
                doc_module = doc_meta.get("module", "")

                doc_keywords = set()
                for text in [doc_path, doc_label, doc_module, doc_id]:
                    for part in text.replace("\\", "/").replace("-", "_").split("/"):
                        cleaned = part.strip("_").lower()
                        if cleaned and len(cleaned) > 2:
                            doc_keywords.add(cleaned)

                # 打分: 路径目录交集 + topic 关键词匹配
                score = len(code_dirs & doc_keywords)
                if topic_lower in doc_label.lower() or topic_lower in doc_module.lower():
                    score += 5
                for kw in doc_keywords:
                    if kw in topic_lower:
                        score += 2

                if score > 0:
                    doc_results.append({
                        "id": doc_id,
                        "type": "doc",
                        "label": doc_label,
                        "path": doc_path,
                        "inference": "path_match",
                        "score": score,
                    })

            doc_results.sort(key=lambda d: d.get("score", 0), reverse=True)

    # ── 最终兜底: 有代码命中但无文档匹配 → 返回通用入口文档 ──
    if not doc_results and found:
        all_nodes = engine.nodes if hasattr(engine, "nodes") else {}
        for nid, nd in all_nodes.items():
            if not isinstance(nd, dict) or nd.get("type") != "doc":
                continue
            meta = nd.get("meta", {})
            label = nd.get("label", "")
            # README / overview 类文档作为通用入口
            if any(kw in label.lower() for kw in ("overview", "readme", "index", "索引")):
                doc_results.append({
                    "id": nid,
                    "type": "doc",
                    "label": label,
                    "path": meta.get("path", ""),
                    "inference": "generic_entry",
                    "score": 0,
                })
        # 最多返回 3 个入口文档
        doc_results = doc_results[:3]

    elapsed = time.monotonic() - t0
    status = "hit" if doc_results else "miss"
    _record("related_docs", topic, status, elapsed)
    return {
        "query": topic,
        "docs": doc_results[:20],
        "total": len(doc_results),
        "_elapsed_s": round(elapsed, 3),
    }


# ---------------------------------------------------------------------------
# rel_chain: 链路追踪（lite → miss）
# ---------------------------------------------------------------------------

def rel_chain(query: str) -> Optional[Dict[str, Any]]:
    """Trace an execution path from natural language description. Uses lite graph only.

    Input: "gate → route → execute" or similar chain description
    Output: ordered list of nodes in the chain with edge relations
    """
    t0 = time.monotonic()

    # Parse chain keywords
    separators = ["→", "->", ">", "|", ","]
    keywords = [query]
    for sep in separators:
        if sep in query:
            keywords = [k.strip() for k in query.split(sep) if k.strip()]
            break

    engine = _load_lite_engine()
    if not engine:
        _record("chain", query, "miss", 0.0)
        return None

    chain_nodes = []
    for i, kw in enumerate(keywords):
        found = engine.find_node(kw)
        if found:
            nid = found[0]
            info = _node_info(engine, nid)
            chain_nodes.append({
                "id": nid,
                "keyword": kw,
                "path": info.get("path") or nid,
                "type": info.get("type", ""),
                "label": info.get("label", ""),
                "step": i,
            })

    # Find edges between chain nodes (用 adj 正向遍历)
    chain_edges = []
    if len(chain_nodes) >= 2:
        node_ids = {n["id"] for n in chain_nodes}
        adj = engine.adj if hasattr(engine, "adj") else {}
        for src in node_ids:
            for tgt, rel in adj.get(src, []):
                if tgt in node_ids:
                    chain_edges.append({"source": src, "target": tgt, "relation": rel})

    elapsed = time.monotonic() - t0
    status = "hit" if chain_nodes else "miss"
    _record("chain", query, status, elapsed)
    return {
        "query": query,
        "keywords": keywords,
        "nodes": chain_nodes,
        "edges": chain_edges,
        "total_steps": len(chain_nodes),
        "_elapsed_s": round(elapsed, 3),
    }
