"""
community_detection.py — Leiden 社区检测 for 洋葱知识图谱

Leiden algorithm (leidenalg + igraph) 对比 Louvain:
  - 保证连通社区（Louvain 可能产生断连社区）
  - 更快的收敛速度
  - 支持 CPM/Modularity 等多种质量函数

数据流:
  1. 从 data/kg_slices/ 加载所有分片 → 构建 igraph Graph
  2. 运行 leidenalg.find_partition() → 社区分配
  3. 保存到 data/kg_communities/community_map.json
  4. 问谱通过 Wenpu.community_of() / Wenpu.communities() 查询
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import igraph as ig
import leidenalg
import numpy as np

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_SLICES_DIR = _PROJECT_ROOT / "data" / "kg_slices"
_COMM_DIR = _PROJECT_ROOT / "data" / "kg_communities"
_COMM_MAP_FILE = _COMM_DIR / "community_map.json"

# 缓存
_community_cache: Optional[Dict[str, Any]] = None
_igraph_cache: Optional[ig.Graph] = None
_node_id_to_idx: Dict[str, int] = {}


def build_igraph_from_slices(
    modules: Optional[List[str]] = None,
    *,
    edge_families: Optional[List[str]] = None,
) -> Tuple[ig.Graph, Dict[int, str]]:
    """从切片数据构建 igraph Graph。

    Args:
        modules: 要包含的模块列表，None 表示全部（126 模块）
        edge_families: 要包含的边关系家族，None 表示全部
            - "imports": 代码导入关系
            - "calls": 函数调用关系
            - "structural": 文档结构关系（section_of, doc_refs 等）
            - "semantic": 语义关系

    Returns:
        (igraph.Graph, idx_to_node_id) — 图对象和索引→节点ID映射
    """
    global _igraph_cache, _node_id_to_idx

    idx_data = _load_slice_index()
    if not idx_data:
        raise FileNotFoundError(f"切片索引不存在: {_SLICES_DIR / '_index.json'}")

    target_modules = modules if modules else [k for k in idx_data if not k.startswith("_")]
    target_modules = [m for m in target_modules if m in idx_data]

    # 收集所有节点和边
    all_nodes: Dict[str, Dict[str, Any]] = {}
    all_edges: List[Dict[str, Any]] = []
    node_count = 0

    for module_id in target_modules:
        info = idx_data[module_id]
        fname = info.get("file", f"{module_id}.json")
        slice_path = _SLICES_DIR / fname
        if not slice_path.exists():
            continue

        try:
            with open(slice_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue

        for node in data.get("nodes", []) + data.get("symbol_nodes", []):
            nid = node.get("id", "")
            if nid and nid not in all_nodes:
                all_nodes[nid] = node
                node_count += 1

        for edge in data.get("edges", []) + data.get("symbol_edges", []):
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            if not src or not tgt:
                continue

            if edge_families:
                ann = edge.get("annotation", {})
                if isinstance(ann, dict):
                    family = ann.get("family", "unknown")
                    if family not in edge_families:
                        continue

            all_edges.append(edge)

    # 构建节点ID→索引映射
    idx_to_nid: Dict[int, str] = {}
    nid_to_idx: Dict[str, int] = {}
    for i, nid in enumerate(all_nodes):
        idx_to_nid[i] = nid
        nid_to_idx[nid] = i

    # 构建 igraph
    g = ig.Graph(n=len(all_nodes), directed=False)

    # 添加边（使用索引）
    edge_list = []
    for edge in all_edges:
        src_idx = nid_to_idx.get(edge["source"])
        tgt_idx = nid_to_idx.get(edge["target"])
        if src_idx is not None and tgt_idx is not None and src_idx != tgt_idx:
            edge_list.append((src_idx, tgt_idx))

    g.add_edges(edge_list)
    g.simplify(multiple=True, loops=True)  # 去重+去自环

    # 添加节点属性
    g.vs["node_id"] = [idx_to_nid.get(i, "") for i in range(g.vcount())]
    node_types = [all_nodes.get(idx_to_nid.get(i, ""), {}).get("type", "unknown") for i in range(g.vcount())]
    g.vs["type"] = node_types

    _igraph_cache = g
    _node_id_to_idx = nid_to_idx
    return g, idx_to_nid


def run_leiden(
    graph: ig.Graph,
    *,
    resolution: float = 1.0,
    n_iterations: int = 2,
    seed: int = 42,
) -> ig.VertexClustering:
    """在 igraph 上运行 Leiden 算法。

    Args:
        graph: igraph Graph
        resolution: 分辨率参数（越大社区越多越小）
        n_iterations: Leiden 迭代次数（-1 表示直到收敛）
        seed: 随机种子（保证可复现）

    Returns:
        ig.VertexClustering 对象（.membership 可得每个节点的社区ID）
    """
    partition = leidenalg.find_partition(
        graph,
        leidenalg.RBConfigurationVertexPartition,
        resolution_parameter=resolution,
        n_iterations=n_iterations,
        seed=seed,
    )
    return partition


def _load_slice_index() -> Optional[Dict[str, Any]]:
    """加载切片索引。"""
    idx_path = _SLICES_DIR / "_index.json"
    if not idx_path.exists():
        return None
    try:
        with open(idx_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def detect_and_save(
    *,
    modules: Optional[List[str]] = None,
    resolution: float = 1.0,
    n_iterations: int = 2,
    force: bool = False,
) -> Dict[str, Any]:
    """检测社区并保存结果。如果已有缓存且 force=False，直接返回缓存。"""
    global _community_cache, _igraph_cache, _node_id_to_idx
    if not force and _community_cache:
        return _community_cache

    # 尝试从文件加载
    if not force and _COMM_MAP_FILE.exists():
        try:
            with open(_COMM_MAP_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            _community_cache = data
            return data
        except (OSError, json.JSONDecodeError):
            pass

    # 构建图
    t0 = time.time()
    g, idx_to_nid = build_igraph_from_slices(modules=modules)
    build_time = time.time() - t0
    print(f"[community] Graph built: {g.vcount()} nodes, {g.ecount()} edges in {build_time:.1f}s")

    # 运行 Leiden
    t1 = time.time()
    partition = run_leiden(g, resolution=resolution, n_iterations=n_iterations)
    leiden_time = time.time() - t1
    print(f"[community] Leiden done: {len(partition)} communities in {leiden_time:.1f}s")

    # 构建结果
    num_comms = len(partition)
    membership = partition.membership
    modularity = partition.quality() if hasattr(partition, "quality") else partition.q

    # 社区大小统计
    comm_sizes = np.bincount(membership)
    orphan_count = int(np.sum(comm_sizes == 1))

    # Top 社区详情
    top_indices = np.argsort(comm_sizes)[::-1][:20]
    top_communities = []
    for rank, ci in enumerate(top_indices):
        size = int(comm_sizes[ci])
        # 统计节点类型分布
        node_ids_in_comm = [idx_to_nid[i] for i, m in enumerate(membership) if m == ci]
        type_counts: Dict[str, int] = {}
        for nid in node_ids_in_comm[:100]:  # 采样前100个做类型统计
            ntype = g.vs[g.vs["node_id"].index(nid)]["type"] if nid else "unknown"
            type_counts[ntype] = type_counts.get(ntype, 0) + 1
        top_types = sorted(type_counts.items(), key=lambda x: -x[1])[:5]

        top_communities.append({
            "community_id": int(ci),
            "rank": rank + 1,
            "size": size,
            "top_types": [{"type": t, "sample_count": c} for t, c in top_types],
        })

    # 保存节点→社区映射
    node_community_map = {idx_to_nid.get(i, ""): int(m) for i, m in enumerate(membership)}

    result = {
        "version": "1.0",
        "num_communities": num_comms,
        "modularity": round(modularity, 6) if isinstance(modularity, (int, float)) else modularity,
        "avg_community_size": round(float(np.mean(comm_sizes)), 2),
        "median_community_size": float(np.median(comm_sizes)),
        "top_communities": top_communities,
        "nodes_in_community": int(np.sum(comm_sizes > 1)),
        "orphan_nodes": orphan_count,
        "total_nodes": g.vcount(),
        "total_edges": g.ecount(),
        "build_time_s": round(build_time, 2),
        "leiden_time_s": round(leiden_time, 2),
        "resolution": resolution,
        "n_iterations": n_iterations,
        "node_community_map": node_community_map,
    }

    # 持久化（node_community_map 可独立加载）
    _COMM_DIR.mkdir(parents=True, exist_ok=True)

    # 保存完整结果
    with open(_COMM_MAP_FILE, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # 保存轻量级映射（快速查询用）
    lite_path = _COMM_DIR / "node_community_lite.json"
    with open(lite_path, "w", encoding="utf-8") as f:
        json.dump({
            "version": "1.0",
            "num_communities": num_comms,
            "modularity": result["modularity"],
            "node_community_map": node_community_map,
        }, f, ensure_ascii=False)

    _community_cache = result
    print(f"[community] Saved to {_COMM_MAP_FILE} ({os.path.getsize(_COMM_MAP_FILE)/1e6:.1f}MB)")
    return result


def load_communities() -> Optional[Dict[str, Any]]:
    """加载已保存的社区检测结果。"""
    global _community_cache
    if _community_cache:
        return _community_cache

    if not _COMM_MAP_FILE.exists():
        return None

    try:
        with open(_COMM_MAP_FILE, "r", encoding="utf-8") as f:
            _community_cache = json.load(f)
        return _community_cache
    except (OSError, json.JSONDecodeError):
        return None


def community_of(node_id: str) -> Optional[int]:
    """查询节点所属的社区ID。

    Returns:
        community_id (int)，若节点不在图谱中返回 None
    """
    data = load_communities()
    if not data:
        return None
    node_map = data.get("node_community_map", {})
    return node_map.get(node_id)


def community_nodes(community_id: int, *, top_k: int = 50) -> List[Dict[str, Any]]:
    """获取指定社区中的节点列表。

    Returns:
        [{"node_id": str, "type": str, "label": str}, ...]
    """
    data = load_communities()
    if not data:
        return []
    node_map = data.get("node_community_map", {})
    members = [nid for nid, cid in node_map.items() if cid == community_id]
    return [{"node_id": nid} for nid in members[:top_k]]


def community_neighbors(node_id: str, *, top_k: int = 30) -> List[Dict[str, Any]]:
    """获取与指定节点同社区的其他节点。

    Returns:
        同社区节点列表（按度排序）
    """
    cid = community_of(node_id)
    if cid is None:
        return []

    data = load_communities()
    if not data:
        return []
    node_map = data.get("node_community_map", {})

    # 收集同社区节点
    peers = [nid for nid, c in node_map.items() if c == cid and nid != node_id]
    return [{"node_id": nid} for nid in peers[:top_k]]


def list_communities(*, top_k: int = 20) -> List[Dict[str, Any]]:
    """列出社区（按大小降序）。"""
    data = load_communities()
    if not data:
        return []
    return data.get("top_communities", [])[:top_k]


def get_stats() -> Optional[Dict[str, Any]]:
    """获取社区检测统计信息。"""
    data = load_communities()
    if not data:
        return None
    return {
        "num_communities": data.get("num_communities", 0),
        "modularity": data.get("modularity", 0),
        "orphan_nodes": data.get("orphan_nodes", 0),
        "total_nodes": data.get("total_nodes", 0),
        "build_time_s": data.get("build_time_s", 0),
        "leiden_time_s": data.get("leiden_time_s", 0),
    }


# ═══════════════════════════════════════════════════════════════════
#  ADR-0250: 社区凝聚度评分 (cohesion scoring)
# ═══════════════════════════════════════════════════════════════════


def community_cohesion(community_id: int) -> Optional[Dict[str, Any]]:
    """ADR-0250: 计算指定社区的内部凝聚度。

    凝聚度 = 社区内部边数 / 社区内节点可能的最大边数
    - 高凝聚度 (> 0.5): 社区内部紧密，信息流通良好
    - 中等凝聚度 (0.2-0.5): 存在结构孔洞，可考虑桥接
    - 低凝聚度 (< 0.2): 社区松散，可能需要拆分或补充边

    Returns:
        {
            "community_id": int,
            "size": int,
            "internal_edges": int,
            "max_possible_edges": int,
            "cohesion": float (0-1),
            "level": "high|medium|low",
            "node_type_diversity": float,
        }
    """
    data = load_communities()
    if not data:
        return None

    node_map = data.get("node_community_map", {})
    members = [nid for nid, cid in node_map.items() if cid == community_id]
    member_set = set(members)
    n = len(members)

    if n <= 1:
        return {
            "community_id": community_id,
            "size": n,
            "internal_edges": 0,
            "max_possible_edges": 0,
            "cohesion": 0.0,
            "level": "orphan",
            "node_type_diversity": 0.0,
        }

    # 统计内部边 — 从已缓存的 igraph 或社区数据中获取
    internal_edges = 0
    if _igraph_cache is not None:
        # 使用 igraph 子图计算内部边
        member_indices = [_node_id_to_idx.get(nid) for nid in members if nid in _node_id_to_idx]
        member_indices = [i for i in member_indices if i is not None]
        if len(member_indices) >= 2:
            sub = _igraph_cache.subgraph(member_indices)
            internal_edges = sub.ecount()
        else:
            internal_edges = 0
    else:
        # igraph 未缓存，尝试重建（从切片加载）
        try:
            g, _ = build_igraph_from_slices()
            member_indices = [_node_id_to_idx.get(nid) for nid in members if nid in _node_id_to_idx]
            member_indices = [i for i in member_indices if i is not None]
            if len(member_indices) >= 2:
                sub = g.subgraph(member_indices)
                internal_edges = sub.ecount()
        except Exception:
            internal_edges = 0

    max_possible = n * (n - 1) // 2
    cohesion = internal_edges / max_possible if max_possible > 0 else 0.0

    # 凝聚度等级
    if cohesion >= 0.5:
        level = "high"
    elif cohesion >= 0.2:
        level = "medium"
    else:
        level = "low"

    # 节点类型多样性 (从 top_communities 中获取类型分布)
    top_comms = data.get("top_communities", [])
    type_diversity = 0.0
    for tc in top_comms:
        if tc.get("community_id") == community_id:
            types_in_comm = tc.get("top_types", [])
            if types_in_comm:
                type_diversity = len(types_in_comm) / max(n, 1)
            break

    return {
        "community_id": community_id,
        "size": n,
        "internal_edges": internal_edges,
        "max_possible_edges": max_possible,
        "cohesion": round(cohesion, 4),
        "level": level,
        "node_type_diversity": round(type_diversity, 4),
    }


def cohesion_report(*, top_k: int = 30) -> Dict[str, Any]:
    """ADR-0250: 全社区凝聚度报告，按凝聚度排序。

    Returns:
        {
            "total_communities": int,
            "avg_cohesion": float,
            "median_cohesion": float,
            "high_cohesion_count": int,
            "medium_cohesion_count": int,
            "low_cohesion_count": int,
            "top_by_cohesion": [...],
            "bottom_by_cohesion": [...],
        }
    """
    data = load_communities()
    if not data:
        return {"error": "社区数据未加载"}

    num_comms = data.get("num_communities", 0)
    top_comms = data.get("top_communities", [])

    scores: List[Dict[str, Any]] = []
    high = medium = low = 0

    for tc in top_comms[:top_k]:
        cid = tc.get("community_id", -1)
        if cid < 0:
            continue
        cohesion = community_cohesion(cid)
        if cohesion:
            scores.append(cohesion)
            if cohesion["level"] == "high":
                high += 1
            elif cohesion["level"] == "medium":
                medium += 1
            else:
                low += 1

    if not scores:
        return {"error": "无有效社区"}

    cohesion_values = [s["cohesion"] for s in scores]
    avg_cohesion = sum(cohesion_values) / len(cohesion_values)
    sorted_vals = sorted(cohesion_values)
    mid = len(sorted_vals) // 2
    median_cohesion = sorted_vals[mid] if len(sorted_vals) % 2 == 1 else (sorted_vals[mid - 1] + sorted_vals[mid]) / 2

    scores.sort(key=lambda x: x["cohesion"], reverse=True)

    return {
        "total_communities": num_comms,
        "scored_communities": len(scores),
        "avg_cohesion": round(avg_cohesion, 4),
        "median_cohesion": round(median_cohesion, 4),
        "high_cohesion_count": high,
        "medium_cohesion_count": medium,
        "low_cohesion_count": low,
        "top_by_cohesion": scores[:10],
        "bottom_by_cohesion": scores[-10:] if len(scores) >= 10 else scores,
    }


def clear_cache() -> None:
    """清除缓存。"""
    global _community_cache, _igraph_cache, _node_id_to_idx
    _community_cache = None
    _igraph_cache = None
    _node_id_to_idx = {}


if __name__ == "__main__":
    """CLI 入口：运行社区检测。

    Usage:
        python scripts/search/kg_wenpu/community_detection.py [--force] [--modules m1,m2]
    """
    import argparse
    parser = argparse.ArgumentParser(description="Leiden 社区检测")
    parser.add_argument("--force", action="store_true", help="强制重建（忽略缓存）")
    parser.add_argument("--modules", type=str, default=None, help="限定模块列表，逗号分隔")
    args = parser.parse_args()

    modules = args.modules.split(",") if args.modules else None
    result = detect_and_save(modules=modules, force=args.force)
    print(f"[community] 完成: {result.get('num_communities', '?')} 个社区, "
          f"modularity={result.get('modularity', '?'):.4f}")
