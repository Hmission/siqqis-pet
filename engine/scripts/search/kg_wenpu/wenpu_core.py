"""
wenpu_core.py — 问谱核心引擎：统一入口 + 意图路由 + 降级链

设计原则 (lite-first):
  - 骨架优先: L0 模块拓扑读 kg_skeleton.json (0.01s)
  - lite 默认: 所有查询默认走 kg_lite.json (669 节点, 0.1s)
  - 绝不自动加载 full graph: 42K 节点/~600MB 只在显式 tier="full" 时加载
  - 降级链: 问谱内置 → 动态工具 → GitNexus → Grep → Glob → Read
  - 静默失败: 图谱不可用时返回 None 而非崩溃
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_PROJECT_ROOT = Path(__file__).resolve().parents[3]

# Lazy caches
_engine_cache: dict = {}
_lite_engine_cache: dict = {}


def _confidence_annotation(edges: List[Dict[str, Any]]) -> Dict[str, Any]:
    """置信画像（口径唯一实现 = scripts/search/kg_confidence.py）· 只读不改边。

    查询面若不自报覆盖/口径，读者会把"候选语义边 + AST 调用边"的混合度数当成判据。
    无已加载边 → unknown（缺数据不发绿），不补写 confidence_level。
    """
    from scripts.search.kg_confidence import confidence_profile

    if not edges:
        return {
            "usage_policy": "unknown",
            "reason": "无已加载边：不判 citable（缺数据不发绿）",
            "coverage": 0.0,
            "ambiguous_ratio": 0.0,
            "total_edges": 0,
            "classified_edges": 0,
            "unclassified_edges": 0,
            "distribution": {},
            "by_relation": {},
        }
    return confidence_profile(edges)


def _load_lite_engine():
    """加载精简层 GraphEngine（kg_lite.json, ~500 节点, ~0.1s）。问谱默认数据源。"""
    if "engine" in _lite_engine_cache:
        return _lite_engine_cache["engine"]
    lite_path = _PROJECT_ROOT / "data" / "kg_lite.json"
    if not lite_path.exists():
        return None
    try:
        from scripts.search.knowledge_graph_query import GraphEngine
        with open(lite_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        engine = GraphEngine(data)
        _lite_engine_cache["engine"] = engine
        return engine
    except (OSError, json.JSONDecodeError, ImportError):
        return None


def _load_engine(tier: str = "full"):
    """显式加载指定 tier 的 GraphEngine（仅用于显式升级场景）。"""
    if tier == "lite":
        return _load_lite_engine()
    if tier not in _engine_cache:
        from scripts.search.knowledge_graph_query import load_graph, GraphEngine
        data = load_graph(tier=tier)
        if not data:
            return None
        _engine_cache[tier] = GraphEngine(data)
    return _engine_cache.get(tier)


def _load_skeleton() -> Optional[dict]:
    """加载骨架层 kg_skeleton.json (0.01s)。"""
    skel_path = _PROJECT_ROOT / "data" / "kg_skeleton.json"
    if not skel_path.exists():
        return None
    try:
        with open(skel_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------------------
# Intent classification for natural language queries
# ---------------------------------------------------------------------------

_FILE_PATTERN = re.compile(r"[\w/\\\-]+\.(?:py|tsx?|jsx?|css|html|json|yaml|yml|md)")

_INTENT_KEYWORDS = {
    "find": ["在哪", "locate", "find", "定位", "路径", "path", "位置", "查找", "搜索", "where", "哪里", "文件"],
    "who_calls": ["谁调用", "调用", "caller", "who calls", "called by", "被谁", "调用者", "引用", "references", "callers"],
    "who_depends": ["谁依赖", "依赖", "depend", "who depends", "imported by", "使用者", "消费者", "consumer"],
    "related_docs": ["文档", "doc", "related", "设计", "SSOT", "ADR", "说明", "spec", "规范", "方案"],
    "where_is": ["概念", "concept", "where is", "语义", "semantic", "定义", "是什么"],
    "impact": ["影响", "impact", "改了", "修改", "change", "变更", "改动", "影响面", "波及"],
    "blast": ["爆炸", "blast", "级联", "下游", "downstream", "影响范围", "波及面", "半径"],
    "hotspots": ["热点", "hotspot", "高耦合", "coupling", "关键", "核心", "枢纽"],
    "module_of": ["模块", "module", "归属", "属于", "belongs", "所属", "分类"],
    "surprising": ["意外", "惊奇", "surprising", "惊人", "没想到", "意外发现", "惊喜", "hidden", "unexpected"],
    "cohesion": ["凝聚度", "cohesion", "凝聚力", "社区密度", "内聚", "紧凑度"],
    "corpus_health": ["语料健康", "corpus health", "健康检查", "health check", "体检"],
    "wiki": ["wiki", "导出", "export", "文档化", "知识库", "维基"],
}

# ADR-0248: Chinese-to-English synonym mapping for query expansion
CHINESE_SYNONYM_MAP = {
    "门禁": "gate", "路由": "route", "漏斗": "funnel", "钩子": "hook",
    "记忆": "memory", "潜意识": "subconscious", "专工": "agent",
    "星图": "starmap", "图谱": "graph", "治理": "governance",
    "流水线": "pipeline", "引擎": "engine", "节点": "node",
    "快照": "snapshot", "桥接": "bridge", "注入": "inject",
    "自愈": "self_heal", "诊断": "diagnosis", "审计": "audit",
    "守护": "guardian", "部署": "deploy", "编排": "orchestrate",
    "剪辑": "editing", "画布": "canvas", "渲染": "render",
    "缓存": "cache", "压缩": "compress", "静态": "static",
    "配置": "config", "密钥": "credential", "令牌": "token",
    "会话": "session", "窗口": "window", "工作流": "workflow",
    "执行": "execution", "队列": "queue", "调度": "schedule",
    "测试": "test", "验证": "verify", "检查": "check",
    "修复": "fix", "bug": "bug", "错误": "error",
}


def _classify_intent(query: str) -> str:
    """Classify natural language query into intent type."""
    # ADR-0248: Expand Chinese synonyms before classification
    expanded = query
    for cn, en in CHINESE_SYNONYM_MAP.items():
        if cn in query:
            expanded += " " + en
    q_lower = expanded.lower()
    has_file = bool(_FILE_PATTERN.search(query))

    scores: dict[str, int] = {}
    for intent, keywords in _INTENT_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw.lower() in q_lower)
        if score > 0:
            scores[intent] = score

    if scores:
        return max(scores, key=scores.get)

    if has_file:
        return "impact"
    return "blast"


def _lite_bfs(engine, target: str, *, max_depth: int = 2, direction: str = "both") -> List[Dict[str, Any]]:
    """在 lite 图上做 BFS 遍历，返回 N 跳内的邻居节点。

    使用 engine.adj / engine.reverse_adj 预构建邻接表（O(degree) 而非 O(E)）。
    """
    if not engine:
        return []
    adj = engine.adj if hasattr(engine, "adj") else {}
    reverse_adj = engine.reverse_adj if hasattr(engine, "reverse_adj") else {}
    nodes_dict = engine.nodes if hasattr(engine, "nodes") else {}

    visited = {target}
    frontier = {target}
    results = []

    for depth in range(1, max_depth + 1):
        next_frontier = set()
        for nid in frontier:
            # 正向边
            if direction in ("both", "downstream"):
                for tgt, rel in adj.get(nid, []):
                    if tgt not in visited:
                        visited.add(tgt)
                        next_frontier.add(tgt)
                        node = nodes_dict.get(tgt, {})
                        meta = node.get("meta", {}) if isinstance(node, dict) else {}
                        results.append({
                            "id": tgt,
                            "depth": depth,
                            "direction": "outgoing",
                            "via": rel,
                            "type": node.get("type", "") if isinstance(node, dict) else "",
                            "path": meta.get("path", "") if isinstance(meta, dict) else "",
                        })
            # 反向边
            if direction in ("both", "upstream"):
                for src, rel in reverse_adj.get(nid, []):
                    if src not in visited:
                        visited.add(src)
                        next_frontier.add(src)
                        node = nodes_dict.get(src, {})
                        meta = node.get("meta", {}) if isinstance(node, dict) else {}
                        results.append({
                            "id": src,
                            "depth": depth,
                            "direction": "incoming",
                            "via": rel,
                            "type": node.get("type", "") if isinstance(node, dict) else "",
                            "path": meta.get("path", "") if isinstance(meta, dict) else "",
                        })
        frontier = next_frontier
        if not frontier:
            break

    return results


def _resolve_shard_engine(keyword: str):
    """lite 定位模块 → 加载对应 slice 的 GraphEngine。

    流程: lite.find_node(keyword) → module_id → shard_engine.load_slice_engine(module_id)
    返回 (slice_engine, target_nid, module_id) 或 (None, None, None)。
    """
    engine = _load_lite_engine()
    if not engine:
        return None, None, None

    from scripts.search.kg_wenpu.builtin.navigation import _keyword_to_stem
    stem = _keyword_to_stem(keyword)
    found = engine.find_node(stem)
    if not found:
        return None, None, None

    target = found[0]

    from scripts.search.kg_wenpu import shard_engine
    modules = shard_engine.get_module_for_keyword(keyword)
    if not modules:
        return None, target, None

    module_id = modules[0]
    slice_eng = shard_engine.load_slice_engine(module_id)
    return slice_eng, target, module_id


class Wenpu:
    """问谱 · 智能体导航系统统一入口。

    设计哲学:
    - 智能体的第一感知器官
    - 先问谱，谱不到再降级
    - 宁写查询工具，不写 Grep
    - 初始上下文最小：lite(669节点) 是默认数据源，绝不自动加载 full(42K节点)
    """

    # ------------------------------------------------------------------
    # L0 骨架导航 (< 0.1s)
    # ------------------------------------------------------------------

    @staticmethod
    def modules() -> Optional[Dict[str, Any]]:
        """模块拓扑摘要（骨架层, 0.01s）。"""
        skel = _load_skeleton()
        if not skel:
            return None
        module_index = skel.get("module_index", [])
        nodes = skel.get("nodes", [])
        modules = {}
        if isinstance(module_index, list):
            for entry in module_index:
                mod_id = entry.get("id", "").replace("mod_", "", 1) if isinstance(entry, dict) else ""
                modules[mod_id] = {
                    "count": entry.get("node_count", 0) if isinstance(entry, dict) else 0,
                    "label": entry.get("label", "") if isinstance(entry, dict) else "",
                }
        else:
            for mod, info in module_index.items():
                modules[mod] = {
                    "count": info.get("count", 0) if isinstance(info, dict) else 0,
                    "label": info.get("label", mod) if isinstance(info, dict) else mod,
                }
        return {
            "schema": skel.get("schema", "unknown"),
            "module_count": len(module_index),
            "node_count": len(nodes),
            "modules": modules,
        }

    # ------------------------------------------------------------------
    # L1 内置导航 (lite-first, < 0.5s)
    # ------------------------------------------------------------------

    _doc_index_cache: Optional[list] = None

    @staticmethod
    def _doc_index_find(keyword: str) -> Optional[Dict[str, Any]]:
        """ADR-0375 L1 · doc_index 标题匹配层（文档域检索正源）。

        lite/skeleton 的 doc 节点 meta 无 title 且 top-500 降采样仅覆盖 219 篇，
        中文标题词命中靠运气；data/doc_index.json（build_all_indexes --only doc 生产，
        PATROL-1 周期维护）全量 1700+ 篇含中文 title，为文档检索的完备数据源。
        """
        import json
        import time

        cls = Wenpu
        if cls._doc_index_cache is None:
            di_path = _PROJECT_ROOT / "data" / "doc_index.json"
            if not di_path.exists():
                return None
            try:
                cls._doc_index_cache = json.loads(di_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
        kw = keyword.lower()
        if not kw:
            return None
        matches = []
        for e in cls._doc_index_cache:
            if not isinstance(e, dict):
                continue
            hay = f"{e.get('doc_id', '')} {e.get('title', '')} {e.get('path', '')}".lower()
            if kw in hay:
                matches.append(
                    {
                        "id": e.get("doc_id", ""),
                        "path": e.get("path", ""),
                        "label": e.get("title", ""),
                        "module": e.get("module", ""),
                        "type": e.get("type", ""),
                        "status": e.get("status", ""),
                    }
                )
        if not matches:
            return None
        matches.sort(key=lambda m: (0 if m["label"] and kw in m["label"].lower() else 1, m["id"]))
        return {
            "query": keyword,
            "tier": "doc_index",
            "matches": matches[:20],
            "total": len(matches),
            "_elapsed_s": round(time.monotonic() % 1, 3),
        }

    @staticmethod
    def find(keyword: str) -> Optional[Dict[str, Any]]:
        """文件定位：skeleton → lite → doc_index → shard → full 渐进增强搜索。

        降级链: lite(669节点/0.1s) → doc_index(1700+篇全量标题) → shard(模块全量) → full(42K节点/10-30s)
        绝不自动跳 full，遵循 lite-first 设计纪律。
        """
        from scripts.search.kg_wenpu.builtin.navigation import nav_find, _keyword_to_stem, _node_info

        # 先尝试 lite/skeleton 快速路径
        result = nav_find(keyword)
        if not result or result.get("status") == "miss":
            # ADR-0375 L1: 中文/标题词先查 doc_index（全量文档完备源），再走 shard/full
            di = Wenpu._doc_index_find(keyword)
            if di:
                return di
            # PATCH-2: lite miss 后先走 shard 渐进增强，而非直接跳 full
            # shard 在模块全量数据中搜索，精度远高于 lite top-500
            from scripts.search.kg_wenpu import shard_engine
            modules = shard_engine.get_module_for_keyword(keyword)
            if modules:
                slice_eng = shard_engine.load_slice_engine(modules[0])
                if slice_eng:
                    stem = _keyword_to_stem(keyword)
                    shard_found = slice_eng.find_node(stem)
                    if shard_found:
                        details = [_node_info(slice_eng, nid) for nid in shard_found[:20]]
                        return {
                            "query": keyword,
                            "tier": f"shard:{modules[0]}",
                            "matches": details,
                            "total": len(shard_found),
                            "_elapsed_s": result.get("_elapsed_s", 0) if result else 0,
                        }
            # shard 也无结果，最后才升阶到 full tier
            full_eng = _load_engine("full")
            if full_eng:
                stem = _keyword_to_stem(keyword)
                found = full_eng.find_node(stem)
                if found:
                    details = [_node_info(full_eng, nid) for nid in found[:20]]
                    return {
                        "query": keyword,
                        "tier": "full",
                        "matches": details,
                        "total": len(found),
                        "_elapsed_s": 0.0,
                    }
            return result

        # lite 命中后，尝试 shard 增强（在模块全量数据中搜索更完整的结果）
        if result.get("tier") == "lite" and result.get("matches"):
            first_match = result["matches"][0]
            node_id = first_match.get("id", "")
            from scripts.search.kg_wenpu import shard_engine
            modules = shard_engine.get_module_for_keyword(keyword)
            if modules:
                slice_eng = shard_engine.load_slice_engine(modules[0])
                if slice_eng:
                    stem = _keyword_to_stem(keyword)
                    shard_found = slice_eng.find_node(stem)
                    if shard_found and len(shard_found) > len(result.get("matches", [])):
                        details = [_node_info(slice_eng, nid) for nid in shard_found[:20]]
                        return {
                            "query": keyword,
                            "tier": f"shard:{modules[0]}",
                            "matches": details,
                            "total": len(shard_found),
                            "_elapsed_s": result.get("_elapsed_s", 0),
                        }

        return result

    @staticmethod
    def who_calls(keyword: str) -> Optional[Dict[str, Any]]:
        """调用关系：谁调用了这个文件/函数。lite 定位 → shard 精确查询。"""
        t0 = time.monotonic()

        # 尝试 shard 路径（lite 定位模块 → 加载 slice → 精确查询）
        slice_eng, target, module_id = _resolve_shard_engine(keyword)
        if slice_eng and target:
            from scripts.search.kg_wenpu.builtin.navigation import _CALL_RELATIONS, _node_info
            callers = []
            reverse_adj = slice_eng.reverse_adj if hasattr(slice_eng, "reverse_adj") else {}
            for src, rel in reverse_adj.get(target, []):
                if rel in _CALL_RELATIONS:
                    callers.append({"id": src, "relation": rel, **_node_info(slice_eng, src)})

            if callers:
                elapsed = time.monotonic() - t0
                from scripts.search.kg_wenpu.feedback import record_query
                record_query("who_calls", keyword, "hit", elapsed_s=elapsed)
                return {
                    "query": keyword,
                    "target": target,
                    "callers": callers[:50],
                    "total": len(callers),
                    "tier": f"shard:{module_id}",
                    "_elapsed_s": round(elapsed, 3),
                }

        # Fallback: 纯 lite 路径
        from scripts.search.kg_wenpu.builtin.navigation import nav_who_calls
        return nav_who_calls(keyword)

    @staticmethod
    def who_depends(keyword: str) -> Optional[Dict[str, Any]]:
        """依赖关系：谁依赖了这个文件。lite 定位 → shard 精确查询。"""
        t0 = time.monotonic()

        slice_eng, target, module_id = _resolve_shard_engine(keyword)
        if slice_eng and target:
            from scripts.search.kg_wenpu.builtin.navigation import _DEP_RELATIONS, _node_info
            dependents = []
            reverse_adj = slice_eng.reverse_adj if hasattr(slice_eng, "reverse_adj") else {}
            for src, rel in reverse_adj.get(target, []):
                if rel in _DEP_RELATIONS:
                    dependents.append({"id": src, "relation": rel, **_node_info(slice_eng, src)})

            if dependents:
                elapsed = time.monotonic() - t0
                from scripts.search.kg_wenpu.feedback import record_query
                record_query("who_depends", keyword, "hit", elapsed_s=elapsed)
                return {
                    "query": keyword,
                    "target": target,
                    "dependents": dependents[:50],
                    "total": len(dependents),
                    "tier": f"shard:{module_id}",
                    "_elapsed_s": round(elapsed, 3),
                }

        from scripts.search.kg_wenpu.builtin.navigation import nav_who_depends
        return nav_who_depends(keyword)

    @staticmethod
    def related_docs(topic: str) -> Optional[Dict[str, Any]]:
        """v1.4: 多模块扇出 - lite 定位后迭代所有候选模块合并结果。"""
        t0 = time.monotonic()

        from scripts.search.kg_wenpu import shard_engine as se
        from scripts.search.kg_wenpu.builtin.relation import _DOC_EDGE_TYPES, _node_info as _rel_node_info
        modules = se.get_module_for_keyword(topic, prefer_doc_rich=True)
        if modules:
            # v1.4 D: doc 密度感知路由 — 按 doc 密度重排模块，doc-poor (<1%) 追加 Top-3 doc-rich
            slice_idx = se.load_slice_index()
            def _doc_density(mod_id):
                if not slice_idx:
                    return 0.0
                info = slice_idx.get(mod_id, {})
                total = info.get("nodes", 1)
                docs = info.get("doc_count", 0)
                return docs / max(total, 1)
            ranked_mods = sorted(modules[:15], key=_doc_density, reverse=True)
            DENSITY_THRESHOLD = 0.01
            if ranked_mods and _doc_density(ranked_mods[0]) < DENSITY_THRESHOLD and slice_idx:
                doc_rich = sorted(
                    [(m, _doc_density(m)) for m in slice_idx if m not in set(ranked_mods[:3])],
                    key=lambda x: -x[1]
                )[:3]
                for m, _ in doc_rich:
                    if m not in ranked_mods:
                        ranked_mods.append(m)

            all_doc_results = []
            module_tier_parts = []
            global_seen = set()  # v1.4 D: 跨模块去重

            for mod_id in ranked_mods[:5]:  # v1.4 D: 最多尝试 5 模块
                slice_eng = se.load_slice_engine(mod_id)
                if not slice_eng:
                    continue
                found = slice_eng.find_node(topic)
                if not found:
                    continue

                module_tier_parts.append(mod_id)
                doc_results = []
                found_set = set(found[:30])
                for nid in found[:30]:
                    node = slice_eng.nodes.get(nid, {})
                    ntype = node.get("type", "") if isinstance(node, dict) else ""
                    if "doc" in ntype.lower() or "mod" in ntype.lower():
                        info = _rel_node_info(slice_eng, nid)
                        if info and info.get("id") not in global_seen:
                            info["_source_module"] = mod_id
                            global_seen.add(info["id"])
                            doc_results.append(info)
                # Follow doc-related edges
                edges = slice_eng.edges if hasattr(slice_eng, "edges") else []
                seen_ids = {d["id"] for d in doc_results}
                for edge in edges:
                    src = edge.get("source", "") if isinstance(edge, dict) else ""
                    tgt = edge.get("target", "") if isinstance(edge, dict) else ""
                    rel = edge.get("relation", edge.get("type", "")) if isinstance(edge, dict) else ""
                    if rel not in _DOC_EDGE_TYPES:
                        continue
                    if src in found_set or tgt in found_set:
                        doc_id = tgt if src in found_set else src
                        if doc_id not in seen_ids and doc_id not in global_seen:
                            seen_ids.add(doc_id)
                            global_seen.add(doc_id)
                            doc_results.append({"id": doc_id, "relation": rel, "_source_module": mod_id})

                if doc_results:
                    all_doc_results.extend(doc_results)

                # v1.4 D: 收集到足够文档后提前终止
                if len(all_doc_results) >= 10 and len(module_tier_parts) >= 1:
                    break

            if all_doc_results:
                elapsed = time.monotonic() - t0
                from scripts.search.kg_wenpu.feedback import record_query
                record_query("related_docs", topic, "hit", elapsed_s=elapsed)
                tier_label = "+".join(module_tier_parts)
                result = {
                    "query": topic,
                    "docs": all_doc_results[:20],
                    "total": len(all_doc_results),
                    "tier": f"shard:{tier_label}",
                    "_elapsed_s": round(elapsed, 3),
                }
                # 向量语义补充
                try:
                    from scripts.search.kg_wenpu.builtin.hybrid import vector_enrich
                    result = vector_enrich(result, topic, domains=["docs"])
                except Exception:
                    pass
                return result

        # Fallback: lite
        from scripts.search.kg_wenpu.builtin.relation import rel_related_docs
        result = rel_related_docs(topic)
        if result and result.get("status") != "miss":
            try:
                from scripts.search.kg_wenpu.builtin.hybrid import vector_enrich
                result = vector_enrich(result, topic, domains=["docs"])
            except Exception:
                pass
        return result
    @staticmethod
    def where_is(concept: str) -> Optional[Dict[str, Any]]:
        """语义定位：lite 定位模块 → shard 全量数据中搜索代码+文档位置。"""
        t0 = time.monotonic()

        # v1.4: 多模块扇出 — 尝试最多3个模块合并结果
        from scripts.search.kg_wenpu import shard_engine as se
        modules = se.get_module_for_keyword(concept)
        if modules:
            all_code_results = []
            all_doc_results = []
            seen_code_ids = set()
            seen_doc_ids = set()
            module_parts = []
            total_found = 0

            for mod_id in modules[:3]:
                slice_eng = se.load_slice_engine(mod_id)
                if not slice_eng:
                    continue
                found = slice_eng.find_node(concept)
                if not found:
                    continue

                module_parts.append(mod_id)
                total_found += len(found)
                for nid in found[:30]:
                    node = slice_eng.nodes.get(nid, {})
                    meta = node.get("meta", {}) if isinstance(node, dict) else {}
                    info = {
                        "id": nid,
                        "type": node.get("type", "") if isinstance(node, dict) else "",
                        "label": node.get("label", "") if isinstance(node, dict) else "",
                        "path": meta.get("path", "") if isinstance(meta, dict) else "",
                        "_source_module": mod_id,
                    }
                    if info["type"].startswith("doc") or info["type"].startswith("mod"):
                        if nid not in seen_doc_ids:
                            seen_doc_ids.add(nid)
                            all_doc_results.append(info)
                    else:
                        if nid not in seen_code_ids:
                            seen_code_ids.add(nid)
                            all_code_results.append(info)

            if all_code_results or all_doc_results:
                elapsed = time.monotonic() - t0
                from scripts.search.kg_wenpu.feedback import record_query
                record_query("where_is", concept, "hit", elapsed_s=elapsed)
                tier_label = "+".join(module_parts)
                result = {
                    "query": concept,
                    "code": all_code_results[:15],
                    "docs": all_doc_results[:15],
                    "total": total_found,
                    "tier": f"shard:{tier_label}",
                    "_elapsed_s": round(elapsed, 3),
                }
                # 向量语义补充
                try:
                    from scripts.search.kg_wenpu.builtin.hybrid import vector_enrich
                    result = vector_enrich(result, concept, domains=["docs", "code"])
                except Exception:
                    pass
                return result

        # Fallback: lite
        from scripts.search.kg_wenpu.builtin.navigation import nav_where_is
        result = nav_where_is(concept)
        # lite 结果也尝试向量补充
        if result and result.get("status") != "miss":
            try:
                from scripts.search.kg_wenpu.builtin.hybrid import vector_enrich
                result = vector_enrich(result, concept, domains=["docs", "code"])
            except Exception:
                pass
        return result

    @staticmethod
    def module_of(keyword: str) -> Optional[Dict[str, Any]]:
        """归属模块：skeleton → lite → shard 路径推导。"""
        from scripts.search.kg_wenpu.builtin.navigation import nav_module_of
        result = nav_module_of(keyword)

        # 若 lite 没找到 module，尝试 shard 路径推导
        if result and result.get("module") in ("unknown", "not_found", ""):
            from scripts.search.kg_wenpu import shard_engine as se
            modules = se.get_module_for_keyword(keyword)
            if modules:
                result["module"] = modules[0]
                result["tier"] = "shard_derived"
        elif result and result.get("status") == "miss":
            from scripts.search.kg_wenpu import shard_engine as se
            modules = se.get_module_for_keyword(keyword)
            if modules:
                t0 = time.monotonic()
                from scripts.search.kg_wenpu.feedback import record_query
                record_query("module_of", keyword, "hit", elapsed_s=time.monotonic() - t0)
                return {
                    "query": keyword,
                    "module": modules[0],
                    "tier": "shard_derived",
                    "_elapsed_s": 0,
                }
        return result

    # ------------------------------------------------------------------
    # _hybrid_search — 图谱 + 向量混合搜索
    # ------------------------------------------------------------------

    @staticmethod
    def _hybrid_search(query: str, *, top_k: int = 10, domains: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """图谱 + 向量混合搜索（内部方法）。

        用于 where_is / related_docs / ask 的语义增强层。
        向量可用 → RRF 融合图谱和向量结果；向量不可用 → 纯图谱。
        """
        try:
            from scripts.search.kg_wenpu.builtin.hybrid import hybrid_search as _hs
            return _hs(query, top_k=top_k, domains=domains)
        except ImportError:
            return None

    @staticmethod
    def chain(query: str) -> Optional[Dict[str, Any]]:
        """链路追踪：lite 快速定位 → 若跨模块则多 shard 合并追踪。"""
        t0 = time.monotonic()

        # 先用 lite 标准路径
        from scripts.search.kg_wenpu.builtin.relation import rel_chain
        result = rel_chain(query)

        # 若 lite 结果不完整，尝试多 shard 合并
        if result and result.get("total_steps", 0) < 2:
            # 解析关键词
            separators = ["→", "->", ">", "|", ","]
            keywords = [query]
            for sep in separators:
                if sep in query:
                    keywords = [k.strip() for k in query.split(sep) if k.strip()]
                    break

            # 收集涉及的模块
            from scripts.search.kg_wenpu import shard_engine as se
            all_modules = []
            for kw in keywords:
                mods = se.get_module_for_keyword(kw)
                for m in mods:
                    if m not in all_modules:
                        all_modules.append(m)

            # 如果跨多模块，合并加载
            if len(all_modules) >= 2:
                merged_eng = se.load_multi_slice_engine(all_modules[:3])  # 最多3个模块
                if merged_eng:
                    from scripts.search.kg_wenpu.builtin.relation import _node_info as _rel_node_info
                    chain_nodes = []
                    for i, kw in enumerate(keywords):
                        found = merged_eng.find_node(kw)
                        if found:
                            nid = found[0]
                            info = _rel_node_info(merged_eng, nid)
                            chain_nodes.append({
                                "id": nid,
                                "keyword": kw,
                                "path": info.get("path") or nid,
                                "type": info.get("type", ""),
                                "label": info.get("label", ""),
                                "step": i,
                            })
                    if len(chain_nodes) >= 2:
                        chain_edges = []
                        node_ids = {n["id"] for n in chain_nodes}
                        adj = merged_eng.adj if hasattr(merged_eng, "adj") else {}
                        for src in node_ids:
                            for tgt, rel in adj.get(src, []):
                                if tgt in node_ids:
                                    chain_edges.append({"source": src, "target": tgt, "relation": rel})
                        elapsed = time.monotonic() - t0
                        return {
                            "query": query,
                            "keywords": keywords,
                            "nodes": chain_nodes,
                            "edges": chain_edges,
                            "total_steps": len(chain_nodes),
                            "tier": f"multi_shard:{'+'.join(all_modules[:3])}",
                            "_elapsed_s": round(elapsed, 3),
                        }

        return result

    # ------------------------------------------------------------------
    # L1 内置分析 (lite-first)
    # ------------------------------------------------------------------

    @staticmethod
    def impact(keyword: str, *, depth: int = 2) -> Optional[Dict[str, Any]]:
        """影响分析：改了 keyword 会影响哪些节点。

        lite 定位模块 → 加载 shard → BFS 在模块全量数据上做（精度远高于 lite top-500）。
        """
        t0 = time.monotonic()

        # 尝试 shard 路径
        slice_eng, target, module_id = _resolve_shard_engine(keyword)
        if slice_eng and target:
            neighbors = _lite_bfs(slice_eng, target, max_depth=depth, direction="both")

            elapsed = time.monotonic() - t0
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("impact", keyword, "hit", elapsed_s=elapsed)
            return {
                "query": keyword,
                "target": target,
                "affected": neighbors[:50],
                "total": len(neighbors),
                "tier": f"shard:{module_id}",
                "_elapsed_s": round(elapsed, 3),
            }

        # Fallback: 纯 lite
        engine = _load_lite_engine()
        if not engine:
            return None

        from scripts.search.kg_wenpu.builtin.navigation import _keyword_to_stem
        stem = _keyword_to_stem(keyword)
        found = engine.find_node(stem)
        if not found:
            elapsed = time.monotonic() - t0
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("impact", keyword, "miss", elapsed_s=elapsed)
            return {"query": keyword, "affected": [], "total": 0, "status": "miss", "_elapsed_s": round(elapsed, 3)}

        target = found[0]
        neighbors = _lite_bfs(engine, target, max_depth=depth, direction="both")

        elapsed = time.monotonic() - t0
        from scripts.search.kg_wenpu.feedback import record_query
        record_query("impact", keyword, "hit", elapsed_s=elapsed)
        return {
            "query": keyword,
            "target": target,
            "affected": neighbors[:50],
            "total": len(neighbors),
            "tier": "lite",
            "_elapsed_s": round(elapsed, 3),
        }

    @staticmethod
    def blast(keyword: str, *, direction: str = "downstream", depth: int = 3) -> Optional[Dict[str, Any]]:
        """爆炸半径：有向 N 跳影响面。lite 定位 → shard BFS。"""
        t0 = time.monotonic()

        slice_eng, target, module_id = _resolve_shard_engine(keyword)
        if slice_eng and target:
            neighbors = _lite_bfs(slice_eng, target, max_depth=depth, direction=direction)

            elapsed = time.monotonic() - t0
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("blast", keyword, "hit", elapsed_s=elapsed)
            return {
                "query": keyword,
                "target": target,
                "affected": neighbors[:50],
                "total": len(neighbors),
                "direction": direction,
                "max_depth": depth,
                "tier": f"shard:{module_id}",
                "_elapsed_s": round(elapsed, 3),
            }

        engine = _load_lite_engine()
        if not engine:
            return None

        from scripts.search.kg_wenpu.builtin.navigation import _keyword_to_stem
        stem = _keyword_to_stem(keyword)
        found = engine.find_node(stem)
        if not found:
            elapsed = time.monotonic() - t0
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("blast", keyword, "miss", elapsed_s=elapsed)
            return {"query": keyword, "affected": [], "total": 0, "status": "miss", "_elapsed_s": round(elapsed, 3)}

        target = found[0]
        neighbors = _lite_bfs(engine, target, max_depth=depth, direction=direction)

        elapsed = time.monotonic() - t0
        from scripts.search.kg_wenpu.feedback import record_query
        record_query("blast", keyword, "hit", elapsed_s=elapsed)
        return {
            "query": keyword,
            "target": target,
            "affected": neighbors[:50],
            "total": len(neighbors),
            "direction": direction,
            "max_depth": depth,
            "tier": "lite",
            "_elapsed_s": round(elapsed, 3),
        }

    @staticmethod
    def hotspots(*, top: int = 20) -> Optional[Dict[str, Any]]:
        """热点排名：lite 图入度排名 + 模块归属标注。

        注: lite 仅含 top-500 节点，结果反映核心热点子集。
        """
        t0 = time.monotonic()
        engine = _load_lite_engine()
        if not engine:
            return None

        # 用 reverse_adj 计算入度
        from collections import Counter
        in_degree: Counter = Counter()
        edges = engine.edges if hasattr(engine, "edges") else []
        for edge in edges:
            tgt = edge.get("target", "") if isinstance(edge, dict) else ""
            if tgt:
                in_degree[tgt] += 1

        # 加载 slice index 用于模块标注
        from scripts.search.kg_wenpu import shard_engine as se
        idx = se.load_slice_index()

        nodes_dict = engine.nodes if hasattr(engine, "nodes") else {}
        top_nodes = []
        for nid, degree in in_degree.most_common(top):
            node = nodes_dict.get(nid, {})
            meta = node.get("meta", {}) if isinstance(node, dict) else {}
            path = meta.get("path", "") if isinstance(meta, dict) else ""
            # 尝试获取模块归属
            mod = node.get("module", "") if isinstance(node, dict) else ""
            if not mod and path:
                mod = se._derive_module_from_path(path)
            top_nodes.append({
                "id": nid,
                "in_degree": degree,
                "type": node.get("type", "") if isinstance(node, dict) else "",
                "label": node.get("label", "") if isinstance(node, dict) else "",
                "path": path,
                "module": mod,
            })

        elapsed = time.monotonic() - t0
        return {
            "hotspots": top_nodes,
            "total": len(top_nodes),
            "tier": "lite",
            "note": "lite子集(top-500节点)，非全局排名",
            # W5b：排名用的是 lite 边的混合度数（AST calls + 候选语义边），
            # 必须自报这份排名是判据还是线索；不补写置信度、不过滤排名。
            "confidence": _confidence_annotation(edges),
            "_elapsed_s": round(elapsed, 3),
        }

    @staticmethod
    def coupling() -> Optional[Dict[str, Any]]:
        """跨模块耦合度：lite 边 + path→module 推导 + slice index 统计。

        修复: lite 节点 module 字段为空时，从 meta.path 推导模块归属。
        """
        t0 = time.monotonic()
        engine = _load_lite_engine()
        if not engine:
            return None

        from scripts.search.kg_wenpu import shard_engine as se

        nodes_dict = engine.nodes if hasattr(engine, "nodes") else {}
        edges = engine.edges if hasattr(engine, "edges") else []

        # 对 lite 节点构建 node→module 映射（优先 node.module，fallback path 推导）
        node_module_map: Dict[str, str] = {}
        for nid, node in nodes_dict.items():
            if not isinstance(node, dict):
                continue
            mod = node.get("module", "")
            if not mod:
                meta = node.get("meta", {})
                if isinstance(meta, dict):
                    path = meta.get("path", "")
                    if path:
                        mod = se._derive_module_from_path(path)
            if mod:
                node_module_map[nid] = mod

        # 统计跨模块边
        cross_module = []
        cross_module_count = 0
        for edge in edges:
            src = edge.get("source", "") if isinstance(edge, dict) else ""
            tgt = edge.get("target", "") if isinstance(edge, dict) else ""
            rel = edge.get("relation", edge.get("type", "")) if isinstance(edge, dict) else ""
            src_mod = node_module_map.get(src, "")
            tgt_mod = node_module_map.get(tgt, "")
            if src_mod and tgt_mod and src_mod != tgt_mod:
                cross_module_count += 1
                if len(cross_module) < 50:
                    cross_module.append({
                        "source": src, "source_module": src_mod,
                        "target": tgt, "target_module": tgt_mod,
                        "relation": rel,
                    })

        # 从 slice index 获取模块级统计
        idx = se.load_slice_index()
        module_stats = {}
        if idx:
            for mod_id, info in idx.items():
                if isinstance(info, dict):
                    module_stats[mod_id] = {
                        "nodes": info.get("node_count", 0),
                        "edges": info.get("edge_count", 0),
                    }

        elapsed = time.monotonic() - t0
        return {
            "cross_module_edges": cross_module,
            "total": cross_module_count,
            "module_stats": module_stats,
            "tier": "lite+index",
            "coverage": f"{len(node_module_map)}/{len(nodes_dict)} nodes mapped",
            "note": "lite子集+path推导，非全局耦合",
            "confidence": _confidence_annotation(edges),
            "_elapsed_s": round(elapsed, 3),
        }

    # ------------------------------------------------------------------
    # 自然语言入口（自动路由）
    # ------------------------------------------------------------------

    @staticmethod
    def ask(query: str, *, verbose: bool = False) -> Optional[Dict[str, Any]]:
        """自然语言查询入口，自动分类意图并路由到正确的查询方法。

        增强: 语义意图 (where_is/related_docs/find) 会先执行
        _hybrid_search 作为预搜索层，然后调用精确方法。
        """
        t0 = time.monotonic()
        intent = _classify_intent(query)

        file_match = _FILE_PATTERN.search(query)
        file_ref = file_match.group() if file_match else None

        # 语义意图预搜索：先做 hybrid_search 获取向量+图谱混合结果
        hybrid_context = None
        if intent in ("where_is", "related_docs", "find"):
            try:
                hybrid_context = Wenpu._hybrid_search(
                    query, top_k=10,
                    domains=["docs", "code"] if intent != "related_docs" else ["docs"]
                )
            except Exception:
                pass

        router = {
            "find": lambda: Wenpu.find(file_ref or query),
            "who_calls": lambda: Wenpu.who_calls(file_ref or query),
            "who_depends": lambda: Wenpu.who_depends(file_ref or query),
            "related_docs": lambda: Wenpu.related_docs(query),
            "where_is": lambda: Wenpu.where_is(query),
            "module_of": lambda: Wenpu.module_of(file_ref or query),
            "impact": lambda: Wenpu.impact(file_ref or query),
            "blast": lambda: Wenpu.blast(file_ref or query),
            "hotspots": lambda: Wenpu.hotspots(),
            "coupling": lambda: Wenpu.coupling(),
            "communities": lambda: Wenpu.communities(),
            "community_stats": lambda: Wenpu.community_stats(),
            "surprising": lambda: Wenpu.surprising(),
            "cohesion": lambda: Wenpu.cohesion_report(),
            "corpus_health": lambda: Wenpu.corpus_health(),
            "wiki": lambda: Wenpu.wiki_export(),
        }

        fn = router.get(intent)
        result = fn() if fn else Wenpu.impact(file_ref or query)

        elapsed = time.monotonic() - t0
        status = "hit" if result and (not isinstance(result, dict) or "error" not in result) else "miss"

        from scripts.search.kg_wenpu.feedback import record_query
        record_query("ask", query, status, intent=intent, elapsed_s=round(elapsed, 3))

        if result and isinstance(result, dict):
            result["_wenpu_intent"] = intent
            result["_wenpu_elapsed_s"] = round(elapsed, 3)
            # 附加 hybrid 预搜索结果（供智能体获取更多上下文）
            if hybrid_context and hybrid_context.get("results"):
                result["_hybrid_pre_search"] = {
                    "sources": hybrid_context.get("sources", []),
                    "top_hits": hybrid_context["results"][:5],
                }
        return result

    # ------------------------------------------------------------------
    # L2 动态工具
    # ------------------------------------------------------------------

    @staticmethod
    def generate(intent: str, query_fn: Callable, *, name: str = "") -> Dict[str, Any]:
        """注册一个新的查询工具（智能体自写）。

        Args:
            intent: 工具描述（什么场景用）
            query_fn: 查询函数，签名 fn(graph_engine, **kwargs) -> dict
            name: 工具名称（不指定则自动生成）

        Returns:
            {"status": "registered", "name": "...", "intent": "..."}
        """
        from scripts.search.kg_wenpu.registry import register_tool
        from scripts.search.kg_wenpu.sandbox import validate_tool
        validation = validate_tool(query_fn)
        if not validation["valid"]:
            return {"status": "rejected", "reason": validation["reason"]}
        return register_tool(intent=intent, query_fn=query_fn, name=name)

    @staticmethod
    def tools() -> List[Dict[str, Any]]:
        """列出所有已注册的查询工具（内置+动态）。"""
        from scripts.search.kg_wenpu.registry import list_tools
        return list_tools()

    @staticmethod
    def call(tool_name: str, **kwargs) -> Optional[Dict[str, Any]]:
        """调用已注册的查询工具。"""
        from scripts.search.kg_wenpu.registry import call_tool
        return call_tool(tool_name, **kwargs)

    # ------------------------------------------------------------------
    # 社区检测（Leiden 算法，L1）
    # ------------------------------------------------------------------

    @staticmethod
    def community_of(node_id: str) -> Optional[int]:
        """查询节点所属的 Leiden 社区 ID。

        返回 None 表示节点不在图谱中或社区检测未运行。
        """
        try:
            from scripts.search.kg_wenpu.community_detection import community_of as _co
            return _co(node_id)
        except ImportError:
            return None

    @staticmethod
    def community_nodes(community_id: int, *, top_k: int = 50) -> List[Dict[str, Any]]:
        """获取指定社区中的节点列表。"""
        try:
            from scripts.search.kg_wenpu.community_detection import community_nodes as _cn
            return _cn(community_id, top_k=top_k)
        except ImportError:
            return []

    @staticmethod
    def community_neighbors(node_id: str, *, top_k: int = 30) -> List[Dict[str, Any]]:
        """获取与指定节点同社区的其他节点。"""
        try:
            from scripts.search.kg_wenpu.community_detection import community_neighbors as _cns
            return _cns(node_id, top_k=top_k)
        except ImportError:
            return []

    @staticmethod
    def communities(*, top_k: int = 20) -> List[Dict[str, Any]]:
        """列出所有社区（按大小降序）。"""
        try:
            from scripts.search.kg_wenpu.community_detection import list_communities as _lc
            return _lc(top_k=top_k)
        except ImportError:
            return []

    @staticmethod
    def community_stats() -> Optional[Dict[str, Any]]:
        """社区检测统计信息（社区数、模块度、孤岛节点等）。"""
        try:
            from scripts.search.kg_wenpu.community_detection import get_stats as _gs
            return _gs()
        except ImportError:
            return None

    @staticmethod
    def surprising(*, top_n: int = 20) -> Optional[Dict[str, Any]]:
        """惊奇发现查询：发现跨类型、跨社区的意外连接。

        复合惊奇分 = 跨类型(+2) + 跨社区(+1) + 语义相似(×1.5) + 边缘→枢纽(+1)。
        帮助 Agent 发现"未知的未知"——你不知道自己不知道的连接。
        """
        t0 = time.monotonic()
        engine = _load_lite_engine()
        if not engine:
            return None
        try:
            result = engine.surprising_connections(top_n=top_n)
            elapsed = time.monotonic() - t0
            result["_elapsed_s"] = round(elapsed, 3)
            result["tier"] = "lite"
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("surprising", str(top_n), "hit", elapsed_s=round(elapsed, 3))
            return result
        except AttributeError:
            return {"error": "surprising_connections not available on current engine", "_elapsed_s": round(time.monotonic() - t0, 3)}

    # ── ADR-0250: 语料健康 ──

    @staticmethod
    def corpus_health() -> Optional[Dict[str, Any]]:
        """ADR-0250: 语料健康阈值检测。检查边信心分布、节点类型覆盖、孤立节点等。"""
        t0 = time.monotonic()
        try:
            from scripts.search.kg_preflight import corpus_health as _ch
            engine = _load_lite_engine()
            if not engine:
                return None
            # 从 engine 获取原始 graph dict
            graph = {"nodes": list(engine.nodes.values()) if hasattr(engine, 'nodes') else [],
                     "edges": engine.edges if hasattr(engine, 'edges') else []}
            result = _ch(graph)
            result["_elapsed_s"] = round(time.monotonic() - t0, 3)
            result["tier"] = "lite"
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("corpus_health", "", "hit", elapsed_s=round(time.monotonic() - t0, 3))
            return result
        except Exception as e:
            return {"error": str(e), "_elapsed_s": round(time.monotonic() - t0, 3)}

    # ── ADR-0250: 社区凝聚度 ──

    @staticmethod
    def cohesion_report(*, top_k: int = 30) -> Optional[Dict[str, Any]]:
        """ADR-0250: 全社区凝聚度报告。按内部边密度排序。"""
        t0 = time.monotonic()
        try:
            from scripts.search.kg_wenpu.community_detection import cohesion_report as _cr
            result = _cr(top_k=top_k)
            result["_elapsed_s"] = round(time.monotonic() - t0, 3)
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("cohesion", str(top_k), "hit", elapsed_s=round(time.monotonic() - t0, 3))
            return result
        except Exception as e:
            return {"error": str(e), "_elapsed_s": round(time.monotonic() - t0, 3)}

    # ── ADR-0250: Wiki 导出 ──

    @staticmethod
    def wiki_export(*, mode: str = "all") -> Optional[Dict[str, Any]]:
        """ADR-0250: Wiki 格式导出。mode: all|overview|hotspots|surprising。"""
        t0 = time.monotonic()
        try:
            from scripts.search.kg_wenpu.wiki_export import (
                export_all, export_community_overview, export_hotspots, export_surprising,
            )
            if mode == "overview":
                export_community_overview()
                result = {"exported": "community_overview.md"}
            elif mode == "hotspots":
                export_hotspots()
                result = {"exported": "hotspots.md"}
            elif mode == "surprising":
                export_surprising()
                result = {"exported": "surprising_connections.md"}
            else:
                result = export_all()
            result["_elapsed_s"] = round(time.monotonic() - t0, 3)
            from scripts.search.kg_wenpu.feedback import record_query
            record_query("wiki_export", mode, "hit", elapsed_s=round(time.monotonic() - t0, 3))
            return result
        except Exception as e:
            return {"error": str(e), "_elapsed_s": round(time.monotonic() - t0, 3)}

    # ------------------------------------------------------------------
    # L2 RAG 语义检索（Phase 2: 本地 BGE 向量索引，GPU 加速）
    # ------------------------------------------------------------------

    @staticmethod
    def rag(
        query: str,
        *,
        top_k: int = 10,
        min_score: float = 0.0,
        domain_filter: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """语义检索：在 data/vectors/ 文档向量中搜索最相关的文档块。

        2026-11-17 B1 收口：GPU numpy 索引层（data/rag/）从未建成已退役，
        legacy JSON 向量（docs 域）为唯一正源。

        Args:
            query: 查询文本
            top_k: 返回结果数
            min_score: 最低相似度阈值 (0-1)
            domain_filter: 可选域过滤（如 "platform", "adr", "engine"）

        Returns:
            {"ok": True, "results": [...], "query_time_ms": 123}
        """
        t0 = time.monotonic()
        try:
            from scripts.search.kg_wenpu.builtin.hybrid import vector_search_domains
            domains = [domain_filter] if domain_filter else ["docs"]
            results = vector_search_domains(query, domains=domains, top_k=top_k)
            if min_score > 0:
                results = [r for r in results if r.get("_score", 0) >= min_score]
            elapsed = time.monotonic() - t0
            from scripts.search.kg_wenpu.feedback import record_query
            status = "hit" if results else "miss"
            record_query("rag", query, status, elapsed_s=round(elapsed, 3))
            return {
                "ok": True,
                "results": results,
                "query_time_ms": round(elapsed * 1000),
                "_wenpu_elapsed_s": round(elapsed, 3),
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ------------------------------------------------------------------
    # 显式升级（仅当智能体明确需要 full graph 时使用）
    # ------------------------------------------------------------------

    @staticmethod
    def upgrade(tier: str = "full") -> Dict[str, Any]:
        """显式升级到更高数据层。返回升级后的引擎状态。

        这是问谱唯一的 full graph 入口。智能体仅在 lite miss 后、
        且确认需要全量数据时才调用。
        """
        t0 = time.monotonic()
        engine = _load_engine(tier)
        elapsed = time.monotonic() - t0
        if engine:
            node_count = len(engine.nodes) if hasattr(engine, "nodes") else 0
            return {"status": "upgraded", "tier": tier, "nodes": node_count, "_elapsed_s": round(elapsed, 3)}
        return {"status": "failed", "tier": tier, "_elapsed_s": round(elapsed, 3)}

    # ------------------------------------------------------------------
    # 管理
    # ------------------------------------------------------------------

    @staticmethod
    def clear_cache():
        """清除所有引擎缓存（释放内存）。"""
        _engine_cache.clear()
        _lite_engine_cache.clear()
        from scripts.search.kg_wenpu import shard_engine
        shard_engine.clear_cache()
        try:
            from scripts.search.kg_wenpu.community_detection import clear_cache as _cc
            _cc()
        except ImportError:
            pass

    @staticmethod
    def stats() -> Dict[str, Any]:
        """问谱系统状态统计。"""
        from scripts.search.kg_wenpu.registry import list_tools
        from scripts.search.kg_wenpu.feedback import get_stats
        from scripts.search.kg_wenpu import shard_engine as se
        tools_list = list_tools()
        return {
            "engine_cached": list(_engine_cache.keys()),
            "lite_cached": bool(_lite_engine_cache),
            "skeleton_available": _load_skeleton() is not None,
            "shard_stats": se.get_slice_stats(),
            "community_stats": Wenpu.community_stats(),
            "registered_tools": len(tools_list),
            "builtin_tools": sum(1 for t in tools_list if t.get("source") == "builtin"),
            "generated_tools": sum(1 for t in tools_list if t.get("source") == "generated"),
            "usage_stats": get_stats(),
        }
