"""
builtin/navigation.py — 内置导航查询 (lite-first)

问谱核心: 问什么答什么，初始上下文最小。
  - 默认走 lite（669 节点, 0.1s），谱不到返回 miss
  - 绝不自动加载 full graph（42K 节点, ~600MB）
  - 智能体需要更深数据时，走降级链或显式 Wenpu.upgrade()

API 约定 (GraphEngine):
  - engine.nodes: Dict[nid, node_data]  — 节点字典
  - engine.edges: List[dict]            — 边列表（source/target/relation）
  - engine.adj: Dict[nid, List[(tgt, rel)]]    — 正向邻接表
  - engine.reverse_adj: Dict[nid, List[(src, rel)]]  — 反向邻接表
  - engine.find_node(keyword) -> List[str]     — 模糊搜索返回 nid 列表
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

_PROJECT_ROOT = Path(__file__).resolve().parents[4]

# ADR-0248: Chinese-to-English synonym mapping for KG query expansion
_CN_SYNONYMS = {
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

# ── 引擎加载 ──

_lite_engine_cache: dict = {}
_skeleton_cache: dict = {}


def _load_skeleton() -> Optional[dict]:
    if "data" in _skeleton_cache:
        return _skeleton_cache["data"]
    skel_path = _PROJECT_ROOT / "data" / "kg_skeleton.json"
    if not skel_path.exists():
        return None
    try:
        with open(skel_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        _skeleton_cache["data"] = data
        return data
    except (OSError, json.JSONDecodeError):
        return None


def _load_lite_engine():
    """精简层 GraphEngine（kg_lite.json, ~500 节点, ~0.1s）。问谱默认数据源。"""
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


def _keyword_to_stem(keyword: str) -> str:
    """Extract file stem from keyword (e.g. 'scripts/search/kg_engine.py' -> 'kg_engine').
    ADR-0248: Expand Chinese synonyms for better KG matching."""
    p = Path(keyword)
    if p.suffix:
        return p.stem
    # Expand Chinese synonyms to English for KG label matching
    expanded = keyword.strip()
    for cn, en in _CN_SYNONYMS.items():
        if cn in expanded:
            expanded += " " + en
    return expanded.replace("/", "_").replace("\\", "_")


def _node_info(engine, nid: str) -> Dict[str, Any]:
    """从 engine.nodes 提取节点摘要（路径/类型/模块）。"""
    node = engine.nodes.get(nid, {}) if hasattr(engine, "nodes") else {}
    meta = node.get("meta", {}) if isinstance(node, dict) else {}
    return {
        "id": nid,
        "type": node.get("type", "") if isinstance(node, dict) else "",
        "label": node.get("label", "") if isinstance(node, dict) else "",
        "path": meta.get("path", "") if isinstance(meta, dict) else "",
        "module": node.get("module", "") if isinstance(node, dict) else "",
    }


def _record(method: str, keyword: str, status: str, elapsed: float):
    from scripts.search.kg_wenpu.feedback import record_query
    record_query(method, keyword, status, elapsed_s=elapsed)


# ---------------------------------------------------------------------------
# nav_find: 文件定位（skeleton → lite → miss）
# ---------------------------------------------------------------------------

def nav_find(keyword: str) -> Optional[Dict[str, Any]]:
    """Locate a file: path + module + metadata.

    Strategy:
      1. L0 skeleton (72 nodes, ~0.01s)
      2. L1 lite (500 nodes, ~0.1s)
      3. miss → 返回 miss，智能体走降级链
    """
    stem = _keyword_to_stem(keyword)
    t0 = time.monotonic()

    # L0: skeleton scan
    skel = _load_skeleton()
    if skel:
        nodes = skel.get("nodes", [])
        matches = []
        for node in nodes:
            nid = node.get("id", "") if isinstance(node, dict) else str(node)
            npath = node.get("path", "") if isinstance(node, dict) else ""
            nlabel = node.get("label", "") if isinstance(node, dict) else ""
            searchable = f"{nid} {npath} {nlabel}".lower()
            if stem.lower() in searchable:
                matches.append({
                    "id": nid,
                    "path": npath or nid,
                    "label": nlabel,
                    "module": node.get("module", "") if isinstance(node, dict) else "",
                })
        if matches:
            elapsed = time.monotonic() - t0
            _record("find", keyword, "hit", elapsed)
            return {
                "query": keyword,
                "tier": "skeleton",
                "matches": matches[:20],
                "total": len(matches),
                "_elapsed_s": round(elapsed, 3),
            }

    # L1: lite tier (500 nodes, ~0.1s)
    engine = _load_lite_engine()
    if engine:
        found = engine.find_node(stem)
        if found:
            details = [_node_info(engine, nid) for nid in found[:20]]
            elapsed = time.monotonic() - t0
            _record("find", keyword, "hit", elapsed)
            return {
                "query": keyword,
                "tier": "lite",
                "matches": details,
                "total": len(found),
                "_elapsed_s": round(elapsed, 3),
            }

    # miss
    elapsed = time.monotonic() - t0
    _record("find", keyword, "miss", elapsed)
    return {"query": keyword, "matches": [], "total": 0, "status": "miss", "_elapsed_s": round(elapsed, 3)}


# ---------------------------------------------------------------------------
# nav_who_calls: 调用关系（lite reverse_adj → miss）
# ---------------------------------------------------------------------------

_CALL_RELATIONS = frozenset({"calls", "imports", "invokes", "uses"})


def nav_who_calls(keyword: str) -> Optional[Dict[str, Any]]:
    """Find who calls this file/function. Uses lite reverse_adj (O(degree))."""
    stem = _keyword_to_stem(keyword)
    t0 = time.monotonic()

    engine = _load_lite_engine()
    if not engine:
        _record("who_calls", keyword, "miss", 0.0)
        return None

    found = engine.find_node(stem)
    if not found:
        elapsed = time.monotonic() - t0
        _record("who_calls", keyword, "miss", elapsed)
        return {"query": keyword, "callers": [], "total": 0, "status": "miss", "_elapsed_s": round(elapsed, 3)}

    target = found[0]
    callers = []
    # 用预构建的 reverse_adj（反向邻接表），O(degree) 而非 O(E)
    reverse_adj = engine.reverse_adj if hasattr(engine, "reverse_adj") else {}
    for src, rel in reverse_adj.get(target, []):
        if rel in _CALL_RELATIONS:
            callers.append({"id": src, "relation": rel})

    elapsed = time.monotonic() - t0
    status = "hit" if callers else "miss"
    _record("who_calls", keyword, status, elapsed)
    return {
        "query": keyword,
        "target": target,
        "callers": callers[:30],
        "total": len(callers),
        "_elapsed_s": round(elapsed, 3),
    }


# ---------------------------------------------------------------------------
# nav_who_depends: 依赖关系（lite reverse_adj → miss）
# ---------------------------------------------------------------------------

_DEP_RELATIONS = frozenset({
    "imports", "depends_on", "requires", "extends", "implements",
    # W1.3: 配置接线关系（settings→hook）也属依赖面
    "manifest_depends_on", "configured_by",
})


def nav_who_depends(keyword: str) -> Optional[Dict[str, Any]]:
    """Find who depends on this file. Uses lite reverse_adj (O(degree))."""
    stem = _keyword_to_stem(keyword)
    t0 = time.monotonic()

    engine = _load_lite_engine()
    if not engine:
        _record("who_depends", keyword, "miss", 0.0)
        return None

    found = engine.find_node(stem)
    if not found:
        elapsed = time.monotonic() - t0
        _record("who_depends", keyword, "miss", elapsed)
        return {"query": keyword, "dependents": [], "total": 0, "status": "miss", "_elapsed_s": round(elapsed, 3)}

    target = found[0]
    dependents = []
    reverse_adj = engine.reverse_adj if hasattr(engine, "reverse_adj") else {}
    for src, rel in reverse_adj.get(target, []):
        if rel in _DEP_RELATIONS:
            dependents.append({"id": src, "relation": rel})

    elapsed = time.monotonic() - t0
    status = "hit" if dependents else "miss"
    _record("who_depends", keyword, status, elapsed)
    return {
        "query": keyword,
        "target": target,
        "dependents": dependents[:30],
        "total": len(dependents),
        "_elapsed_s": round(elapsed, 3),
    }


# ---------------------------------------------------------------------------
# nav_where_is: 语义定位（lite → miss）
# ---------------------------------------------------------------------------

def nav_where_is(concept: str) -> Optional[Dict[str, Any]]:
    """Semantic location: find code and docs related to a concept. Uses lite graph only."""
    t0 = time.monotonic()

    engine = _load_lite_engine()
    if not engine:
        _record("where_is", concept, "miss", 0.0)
        return None

    found = engine.find_node(concept)
    if not found:
        elapsed = time.monotonic() - t0
        _record("where_is", concept, "miss", elapsed)
        return {"query": concept, "code": [], "docs": [], "total": 0, "status": "miss", "_elapsed_s": round(elapsed, 3)}

    code_results = []
    doc_results = []
    for nid in found[:30]:
        info = _node_info(engine, nid)
        ntype = info["type"]
        if ntype.startswith("doc") or ntype.startswith("mod"):
            doc_results.append(info)
        else:
            code_results.append(info)

    elapsed = time.monotonic() - t0
    status = "hit" if (code_results or doc_results) else "miss"
    _record("where_is", concept, status, elapsed)
    return {
        "query": concept,
        "code": code_results[:15],
        "docs": doc_results[:15],
        "total": len(found),
        "_elapsed_s": round(elapsed, 3),
    }


# ---------------------------------------------------------------------------
# nav_module_of: 归属模块（skeleton → lite adj → miss）
# ---------------------------------------------------------------------------

_BELONG_RELATIONS = frozenset({"belongs_to", "section_of", "part_of"})


def nav_module_of(keyword: str) -> Optional[Dict[str, Any]]:
    """Find which module a file/symbol belongs to. Uses skeleton → lite only."""
    stem = _keyword_to_stem(keyword)
    t0 = time.monotonic()

    # L0: skeleton
    skel = _load_skeleton()
    if skel:
        nodes = skel.get("nodes", [])
        for node in nodes:
            nid = node.get("id", "") if isinstance(node, dict) else str(node)
            if stem.lower() in nid.lower():
                mod = node.get("module", "") if isinstance(node, dict) else ""
                if mod:
                    elapsed = time.monotonic() - t0
                    _record("module_of", keyword, "hit", elapsed)
                    return {
                        "query": keyword,
                        "node_id": nid,
                        "module": mod,
                        "tier": "skeleton",
                        "_elapsed_s": round(elapsed, 3),
                    }

    # L1: lite (用 adj 正向遍历 belongs_to 边)
    lite_engine = _load_lite_engine()
    if lite_engine:
        found = lite_engine.find_node(stem)
        if found:
            target = found[0]
            node = lite_engine.nodes.get(target, {})
            mod = node.get("module", "") if isinstance(node, dict) else ""

            # 用正向邻接表找 belongs_to
            if not mod and hasattr(lite_engine, "adj"):
                for tgt, rel in lite_engine.adj.get(target, []):
                    if rel in _BELONG_RELATIONS:
                        mod = tgt
                        break

            elapsed = time.monotonic() - t0
            status = "hit" if mod else "miss"
            _record("module_of", keyword, status, elapsed)
            return {
                "query": keyword,
                "node_id": target,
                "module": mod or "unknown",
                "tier": "lite",
                "_elapsed_s": round(elapsed, 3),
            }

    elapsed = time.monotonic() - t0
    _record("module_of", keyword, "miss", elapsed)
    return {"query": keyword, "module": "not_found", "status": "miss", "_elapsed_s": round(elapsed, 3)}
