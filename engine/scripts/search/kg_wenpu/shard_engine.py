"""
shard_engine.py — 分片引擎：lite 路由 + 按需加载模块级全量数据

架构定位（大王对齐）：
  - lite (669 节点, ~12MB): 路由索引，常驻内存，快速定位模块
  - slices (per-module, 按需): 模块级全量数据（节点+边+meta），查询时按需加载
  - full (42051 节点, ~600MB): 仅 Wenpu.upgrade() 显式入口

分片数据源: data/kg_slices/{module}.json (以 _index.json 的 file 字段为权威清单)
构建逻辑: build_all_indexes._compute_kg_slices()

查询流程:
  1. lite 快速定位 → 得到 module_id
  2. 加载对应 slice → 构建 GraphEngine（内存大方）
  3. 在 slice 的全量数据上精确查询
  4. 返回给智能体的结果 < 1KB（上下文最小）

切片缓存策略:
  - 首次加载后缓存在内存（dict），后续查询直接命中
  - 内存充足时可长期驻留
  - clear_cache() 释放
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
# shard_engine.py is at scripts/search/kg_wenpu/ → parents[3] = project root
_SLICES_DIR = _PROJECT_ROOT / "data" / "kg_slices"

# Caches
_slice_index_cache: Optional[Dict[str, Any]] = None
_slice_engine_cache: Dict[str, Any] = {}  # module_id → GraphEngine


def load_slice_index() -> Optional[Dict[str, Any]]:
    """加载切片索引（_index.json, ~12KB, < 0.01s）。"""
    global _slice_index_cache
    if _slice_index_cache is not None:
        return _slice_index_cache
    idx_path = _SLICES_DIR / "_index.json"
    if not idx_path.exists():
        return None
    try:
        with open(idx_path, "r", encoding="utf-8") as f:
            _slice_index_cache = json.load(f)
        return _slice_index_cache
    except (OSError, json.JSONDecodeError):
        return None


def get_module_for_keyword(keyword: str, prefer_doc_rich: bool = False) -> List[str]:
    """v1.4: lite 定位 keyword 所属 module_id 列表（多模块扇出）。

    策略：
      1. lite find_node(keyword)，采样扩展到 found[:15]
      2. 取匹配节点的 module 字段
      3. 若 module 为空，走 filepath -> module 推导
      4. 若 prefer_doc_rich=True，按 doc 边密度重排序模块
    """
    from scripts.search.kg_wenpu.wenpu_core import _load_lite_engine
    engine = _load_lite_engine()
    if not engine:
        return []

    from scripts.search.kg_wenpu.builtin.navigation import _keyword_to_stem
    stem = _keyword_to_stem(keyword)
    found = engine.find_node(stem)
    if not found:
        return []

    modules = []
    for nid in found[:15]:  # v1.4: 采样扩展到 15
        node = engine.nodes.get(nid, {})
        if not isinstance(node, dict):
            continue
        mod = node.get("module", "")

        if not mod:
            meta = node.get("meta", {})
            if isinstance(meta, dict):
                path = meta.get("path", "")
                if path:
                    mod = _derive_module_from_path(path)

        if mod and mod not in modules:
            modules.append(mod)

    # v1.4: doc 感知路由 — 按 doc 边密度排序
    if prefer_doc_rich and len(modules) > 1:
        idx = load_slice_index()
        if idx:
            def _doc_weight(mod_id):
                info = idx.get(mod_id, {})
                return -(info.get('doc_count', 0) + info.get('doc_nodes', 0))
            modules.sort(key=_doc_weight)
    return modules

def _derive_module_from_path(path: str) -> str:
    """v1.4: path -> module 推导（三级: 顶层 -> 二级 -> 深层前缀）。"""
    idx = load_slice_index()
    if not idx:
        return ""

    parts = path.replace("\\", "/").split("/")
    if not parts:
        return ""

    # Level 1: 精确匹配顶层目录
    top_dir = parts[0]
    if top_dir in idx:
        return top_dir

    # Level 2: 二级目录 + parts[1] 独立匹配
    if len(parts) >= 2:
        two_level = f"{parts[0]}_{parts[1]}"
        if two_level in idx:
            return two_level
        if parts[1] in idx:
            return parts[1]

    # Level 3: 深层前缀匹配 (e.g. "docs/platform/governance" -> "governance")
    path_lower = path.replace("\\", "/").lower()
    best_match = ""
    best_len = 0
    for key in idx:
        key_lower = key.lower()
        if path_lower.startswith(key_lower + "/") or key_lower in path_lower.split("/"):
            if len(key) > best_len:
                best_match = key
                best_len = len(key)
    if best_match:
        return best_match

    return ""


def load_slice_engine(module_id: str):
    """按需加载指定模块的切片数据，构建 GraphEngine。

    首次加载后缓存在 _slice_engine_cache。
    返回 GraphEngine 实例（拥有该模块的全量节点+边）。
    """
    if module_id in _slice_engine_cache:
        return _slice_engine_cache[module_id]

    idx = load_slice_index()
    if not idx or module_id not in idx:
        return None

    info = idx[module_id]
    fname = info.get("file", f"{module_id}.json")
    slice_path = _SLICES_DIR / fname
    if not slice_path.exists():
        return None

    try:
        with open(slice_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # 构建 GraphEngine 兼容的 data dict
        # slice 格式: {nodes, edges, symbol_nodes, symbol_edges}
        all_nodes = data.get("nodes", []) + data.get("symbol_nodes", [])
        all_edges = data.get("edges", []) + data.get("symbol_edges", [])

        engine_data = {"nodes": all_nodes, "edges": all_edges}

        from scripts.search.knowledge_graph_query import GraphEngine
        engine = GraphEngine(engine_data)

        _slice_engine_cache[module_id] = engine
        return engine
    except (OSError, json.JSONDecodeError, ImportError):
        return None


def load_multi_slice_engine(module_ids: List[str]):
    """加载多个模块的切片，合并为一个 GraphEngine。

    适用于跨模块查询场景。
    """
    # 先确保所有单独切片已加载
    all_nodes = []
    all_edges = []
    seen_node_ids: Set[str] = set()

    for mod_id in module_ids:
        engine = load_slice_engine(mod_id)
        if engine:
            for nid, node in engine.nodes.items():
                if nid not in seen_node_ids:
                    seen_node_ids.add(nid)
                    all_nodes.append(node)
            all_edges.extend(engine.edges)

    if not all_nodes:
        return None

    engine_data = {"nodes": all_nodes, "edges": all_edges}
    from scripts.search.knowledge_graph_query import GraphEngine
    return GraphEngine(engine_data)


def get_slice_stats() -> Dict[str, Any]:
    """分片系统统计。"""
    idx = load_slice_index()
    return {
        "slice_index_loaded": idx is not None,
        "total_modules": len(idx) if idx else 0,
        "cached_slices": list(_slice_engine_cache.keys()),
        "cached_count": len(_slice_engine_cache),
        "slices_dir": str(_SLICES_DIR),
        "slices_dir_exists": _SLICES_DIR.exists(),
    }


def clear_cache():
    """清除所有切片缓存（释放内存）。"""
    global _slice_index_cache
    _slice_index_cache = None
    _slice_engine_cache.clear()
