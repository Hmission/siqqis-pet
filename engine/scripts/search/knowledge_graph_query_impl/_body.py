import sys, os  # noqa: E401  Windows中文编码修复

if sys.platform == "win32":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

"""
P1-3: Knowledge Graph Query Tool（知识图谱增强查询）

在 project_search.py --graph 基础上，提供更强大的图谱查询能力：
- 影响分析：改了某个文件/函数，影响哪些文档和代码
- 爆炸半径：有向 + 语义过滤的 N 跳影响面（blast_radius）
- 依赖链：从 A 到 B 的所有路径
- 孤岛检测：没有任何关联的文档或代码
- 热度排名：被引用最多的文档/代码
- 跨模块边界：哪些模块之间有耦合

用法：
  python scripts/search/knowledge_graph_query.py --node <id>          # 节点详情 + 1跳邻域
  python scripts/search/knowledge_graph_query.py --impact <file_or_doc>    # 影响分析（2跳无向）
  python scripts/search/knowledge_graph_query.py --blast <file_or_keyword>  # 下游爆炸半径（3跳有向）
  python scripts/search/knowledge_graph_query.py --blast-up <file_or_kw>    # 上游依赖链（3跳有向）
  python scripts/search/knowledge_graph_query.py --orphans                  # 孤岛检测
  python scripts/search/knowledge_graph_query.py --hotspots                 # 热度排名
  python scripts/search/knowledge_graph_query.py --coupling                 # 跨模块耦合
  python scripts/search/knowledge_graph_query.py --path <from> <to>         # 依赖路径
  python scripts/search/knowledge_graph_query.py --stats                    # 图谱统计
  python scripts/search/knowledge_graph_query.py --mode status              # 711 状态分层
  python scripts/search/knowledge_graph_query.py --mode impact --query q    # 四类治理查询
  python scripts/search/knowledge_graph_query.py --mode semantic --lens hei-xiong-jing --query q  # 语义透镜查询
  python scripts/search/knowledge_graph_query.py --search-nodes <keyword> [--page N] [--limit M]  # 冷节点流式分页查询 (Phase 5)
  python scripts/search/knowledge_graph_query.py --search-nodes --filter-lifecycle active --page 1 --limit 20  # 按生命周期过滤
  python scripts/search/knowledge_graph_query.py --journey <code_symbol或关键词> [--depth N] [--symbol-level]  # BFS 路径可视化
  python scripts/search/knowledge_graph_query.py --timeline <code_symbol或关键词>  # 时间线查询
  python scripts/search/knowledge_graph_query.py --orphan-cleanup [--safe] [--node-type <type>]  # 孤立节点清理
  python scripts/search/knowledge_graph_query.py --quality <code_symbol或关键词> [--min-quality N]  # 质量聚合评分
  python scripts/search/knowledge_graph_query.py --json                     # JSON 输出
  python scripts/search/knowledge_graph_query.py --tier auto|skeleton|lite|full  # 分阶加载（L2）
  python scripts/search/knowledge_graph_query.py --verbose                  # 详细输出（默认compact L1）
"""

import json
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from utils.env_bootstrap import bootstrap

bootstrap(verbose=False)

from database.storage_bridge import storage
from scripts.search.agent_lens_map import get_lens, get_effective_families
from scripts.search.kg_usage_tracker import get_tracked_engine


def load_graph(tier: str = "auto") -> Optional[Dict]:
    """分阶加载知识图谱（洋葱引擎五层升级 L2）。

    tier:
      - "full":     完整 knowledge_graph.json (~600MB/10-30s)
      - "lite":     kg_lite.json 精简图（~12MB/0.2-2s）
      - "skeleton": kg_skeleton.json 骨架图 (0.3MB/0.01s)
      - "auto":     骨架直返（0.01s）；miss 由查询层阶梯升阶（L5 auto tier escalation）

    环境变量: SIQQIS_KG_TIER=full|lite|skeleton|auto 可覆盖默认 tier。
    """
    # ── 环境变量兜底 (§4 向后兼容) ──
    env_tier = os.environ.get("SIQQIS_KG_TIER", "").strip().lower()
    if env_tier in ("full", "lite", "skeleton", "auto") and tier == "auto":
        tier = env_tier

    # ── 骨架层 (tier=skeleton) ──
    if tier == "skeleton":
        skel_path = PROJECT_ROOT / "data" / "kg_skeleton.json"
        if skel_path.exists():
            try:
                with open(skel_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except OSError:
                pass
        print("[KG WARN] kg_skeleton.json 不存在，降级到 full")
        tier = "full"

    # ── 精简层 (tier=lite) ──
    if tier == "lite":
        lite_path = PROJECT_ROOT / "data" / "kg_lite.json"
        if lite_path.exists():
            try:
                with open(lite_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except OSError:
                pass
        print("[KG WARN] kg_lite.json 不存在，降级到 full")
        tier = "full"

    # ── 自适应层 (tier=auto) ──
    if tier == "auto":
        skel_path = PROJECT_ROOT / "data" / "kg_skeleton.json"
        if skel_path.exists():
            try:
                with open(skel_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except OSError:
                pass
        print("[KG WARN] kg_skeleton.json 不存在，降级到 full")
        tier = "full"

    # ── 完整层 (tier=full, 原逻辑) ──
    data = storage.load_knowledge_graph()
    if not data.get("nodes") and not data.get("edges"):
        _local = PROJECT_ROOT / "data" / "knowledge_graph.json"
        if _local.exists():
            try:
                with open(_local, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except OSError:
                pass
    if not data.get("nodes") and not data.get("edges"):
        print("[ERROR] 知识图谱不存在或为空")
        print("请先运行: python scripts/search/build_all_indexes.py --only graph")
        return None
    return data


# =====================================================================
#  图谱操作
# =====================================================================


# ── ADR-0211: 惰性邻接表（PG 模式下按需加载邻域边） ──

class _LazyAdjacency:
    """惰性邻接表：在 PG 模式下，首次访问节点邻域时从数据库加载并缓存。

    对外暴露与 defaultdict(list) 兼容的完整接口：
      - __getitem__ / get(): 按需加载边列表
      - __contains__: 轻量级 SQL EXISTS 检查
      - __len__: 有邻接边的唯一节点数
      - __iter__: 遍历有邻接边的所有节点 ID
    """
    __slots__ = ("_bridge", "_direction", "_cache", "_keys_loaded", "_cache_keys_list")

    def __init__(self, bridge, direction: str = "out"):
        self._bridge = bridge
        self._direction = direction  # "out" = 出边, "in" = 入边
        self._cache: Dict[str, List[Tuple[str, str]]] = {}
        self._keys_loaded: bool = False  # 是否已加载全量 key 列表（供 __iter__）

    def __getitem__(self, key: str) -> List[Tuple[str, str]]:
        if key not in self._cache:
            try:
                if self._direction == "out":
                    self._cache[key] = self._bridge.get_outgoing_edges(key)
                else:
                    self._cache[key] = self._bridge.get_incoming_edges(key)
            except Exception:
                self._cache[key] = []
        return self._cache[key]

    def get(self, key: str, default=None) -> List[Tuple[str, str]]:
        try:
            result = self[key]
            return result if result else (default if default is not None else [])
        except Exception:
            return default if default is not None else []

    def __contains__(self, key: str) -> bool:
        """轻量级边存在性检查。

        优先查缓存；未命中时用 SQL EXISTS（SELECT 1 ... LIMIT 1）检查，
        避免拉取全部边列表。空结果缓存以防止重复查询。
        """
        if key in self._cache:
            return bool(self._cache[key])
        try:
            has = self._bridge.has_edges(key, self._direction)
            if not has:
                self._cache[key] = []  # 缓存空结果，避免重复 EXISTS
            return has
        except Exception:
            return True  # 降级：出错时保守返回 True

    def __len__(self) -> int:
        """有邻接边（出边/入边）的唯一节点数。

        使用 COUNT(DISTINCT) 聚合查询，O(1) 内存。
        """
        try:
            return self._bridge.adjacent_key_count(self._direction)
        except Exception:
            return 0

    def __iter__(self):
        """遍历所有有邻接边的节点 ID。

        首次调用时从 DB 拉取全量 key 列表并混入已缓存 key（去重）。
        后续直接从内存提供。注意：可能返回大量元素（42K+）。
        """
        if not self._keys_loaded:
            try:
                db_keys = set(self._bridge.adjacent_keys(self._direction))
                db_keys.update(self._cache.keys())
                self._cache_keys_list = list(db_keys)
            except Exception:
                self._cache_keys_list = list(self._cache.keys())
            self._keys_loaded = True
        return iter(self._cache_keys_list)


class GraphEngine:
    """知识图谱查询引擎。

    ADR-0211 双模式：
      - mode="memory": 全量 JSON 加载到内存（现有行为）
      - mode="pg": 从 PostgreSQL 按需加载，邻接表惰性获取
    """

    RELATION_LABELS = {
        "belongs_to": "归属",
        "relates": "关联",
        "imports": "导入",
        "calls": "调用",
        "documents": "文档说明",
        "implements": "实现",
        "documented_by": "被文档说明",
        "configured_by": "由配置驱动",
        "supersedes": "替代",
        "feeds_into": "流入",
        "references_doc": "引用文档",
        "manifest_depends_on": "能力依赖",
        "facade_delegates_to": "门面委托",
        "defines_contract_for": "定义契约",
        "evidence_for": "作为证据",
        "blocks_action_until": "阻断直到",
        "same_as_candidate": "同一实体候选",
        "alias_of_candidate": "别名候选",
        "awakens": "唤醒",
        "feeds_subconscious": "喂入潜意识",
        "routes_action": "路由行动",
        "heals": "自愈",
        "evolves_from": "演化自",
        "rewards": "奖励反馈",
        "guards_identity": "守护身份",
        "projects_body_signal": "投影体感",
        "tests": "测试覆盖",
        "changed_by": "变更影响",
        "verifies": "验证通过",
    }

    CORE_SEMANTIC_CHAIN_RELATIONS = frozenset({"documents", "implements", "tests", "changed_by", "verifies"})

    @staticmethod
    def _edge_relation(e: Dict) -> str:
        """统一读取边的关系字段（兼容 'relation' 和旧版 'type' 字段）。"""
        return e.get("relation") or e.get("type", "unknown")

    def __init__(self, data: Dict, *, tier: str = "auto", mode: str = "memory"):
        """初始化图谱引擎。

        Args:
            data: JSON 图谱 dict (mode="memory" 必需; mode="pg" 为可选骨架数据)
            tier: 加载层阶 (skeleton/lite/full/auto)
            mode: "memory" (全量JSON) | "pg" (PostgreSQL 按需加载)
        """
        self._tier = tier
        self._mode = mode

        if mode == "pg":
            self._init_pg_mode(data)
        else:
            self._init_memory_mode(data)

    def _init_memory_mode(self, data: Dict) -> None:
        """全量 JSON 加载模式（现有行为）。"""
        self.nodes = {n["id"]: n for n in data.get("nodes", [])}
        self.edges = data.get("edges", [])
        self._bridge = None

        self.adj: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        self.reverse_adj: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        for e in self.edges:
            rel = self._edge_relation(e)
            self.adj[e["source"]].append((e["target"], rel))
            self.reverse_adj[e["target"]].append((e["source"], rel))

    def _init_pg_mode(self, data: Dict) -> None:
        """PostgreSQL 按需加载模式 (ADR-0211)。"""
        from database.bridges.kg_bridge import get_kg_bridge

        self._bridge = get_kg_bridge()
        self.edges = []  # 不预载全量边

        # 仅加载节点（不预载边），边由 _LazyAdjacency 按需查询
        if self._bridge.has_data():
            nodes_data = self._bridge.load_nodes_only()
            pg_nodes = nodes_data.get("nodes", [])
            if pg_nodes:
                self.nodes = {n["id"]: n for n in pg_nodes}
            else:
                # PG 有表但无数据，回退到 JSON
                self.nodes = {n["id"]: n for n in data.get("nodes", [])}
        else:
            # PG 不可用，回退到 JSON 数据
            self.nodes = {n["id"]: n for n in data.get("nodes", [])}

        # 惰性邻接表（首次访问时从 PG 加载）
        self.adj = _LazyAdjacency(self._bridge, "out")       # type: ignore[assignment]
        self.reverse_adj = _LazyAdjacency(self._bridge, "in")  # type: ignore[assignment]

    @property
    def is_skeleton_tier(self) -> bool:
        """骨架层阶判定：节点数 ≤200 且非全量加载。governance 模式据此判断覆盖度。"""
        return len(self.nodes) <= 200 and self._tier in ("skeleton", "auto")

    @property
    def is_pg_mode(self) -> bool:
        """当前是否运行在 PG 按需加载模式。"""
        return self._mode == "pg" and self._bridge is not None and self._bridge.has_data()

    def find_node(self, keyword: str, *, prefer_symbols: bool = False) -> List[str]:
        """模糊查找节点。
        
        prefer_symbols: True 时优先返回 sym_ 前缀的符号节点（函数/类/方法）
        """
        # PG 模式：直接用 bridge SQL 搜索
        if self.is_pg_mode:
            return self._bridge.search_nodes(keyword, prefer_symbols=prefer_symbols)

        kw = keyword.lower()
        exact = []
        fuzzy = []
        for nid, node in self.nodes.items():
            nid_lower = nid.lower()
            meta = node.get("meta", {})
            searchable = f"{nid} {meta.get('doc_id', '')} {meta.get('path', '')} {meta.get('title', '')} {meta.get('qname', '')}".lower()
            if kw == nid_lower or kw == meta.get("doc_id", "").lower():
                exact.append(nid)
            elif kw in searchable:
                fuzzy.append(nid)
        
        if prefer_symbols:
            # 符号节点优先：sym_ 前缀排在同匹配度的前面
            def sort_key(nid):
                is_sym = 0 if nid.startswith("sym_") else 1
                return (is_sym, nid)
            exact.sort(key=sort_key)
            fuzzy.sort(key=sort_key)
        
        return exact + fuzzy

    # ── 影响分析 ──

    def impact_analysis(self, keyword: str, *, symbol_level: bool = False) -> Dict:
        """找到一个节点的所有关联节点（BFS 2 层）。"""
        start_nodes = self.find_node(keyword, prefer_symbols=symbol_level)
        if not start_nodes:
            return {"error": f"未找到匹配 '{keyword}' 的节点"}

        root = start_nodes[0]
        visited = {root}
        layers = {0: [root], 1: [], 2: []}

        # BFS 2 层
        queue = deque([(root, 0)])
        while queue:
            node_id, depth = queue.popleft()
            if depth >= 2:
                continue
            # 正向边
            for tgt, rel in self.adj.get(node_id, []):
                if tgt not in visited:
                    visited.add(tgt)
                    layers[depth + 1].append(tgt)
                    queue.append((tgt, depth + 1))
            # 反向边
            for src, rel in self.reverse_adj.get(node_id, []):
                if src not in visited:
                    visited.add(src)
                    layers[depth + 1].append(src)
                    queue.append((src, depth + 1))

        return {
            "root": root,
            "root_meta": self.nodes.get(root, {}).get("meta", {}),
            "direct_impact": [self._node_summary(n) for n in layers[1]],
            "indirect_impact": [self._node_summary(n) for n in layers[2]],
            "total_affected": len(visited) - 1,
        }

    # ── 爆炸半径（有向 + 语义过滤） ──

    CAUSAL_RELATIONS = frozenset(
        {
            "imports",
            "calls",
            "facade_delegates_to",
            "manifest_depends_on",
            "references_doc",
            "implements",
            "feeds_into",
        }
    )

    SYMBOL_LEVEL_RELATIONS = frozenset(
        {
            "imports",
            "calls",
            "facade_delegates_to",
            "manifest_depends_on",
            "references_doc",
            "implements",
            "feeds_into",
            # 符号级扩展
            "contains",
            "references",
            "extends",
        }
    )

    def blast_radius(
        self,
        keyword: str,
        *,
        direction: str = "downstream",
        max_depth: int = 3,
        relations: Optional[Set[str]] = None,
        symbol_level: bool = False,
    ) -> Dict:
        """有向 BFS 爆炸半径：按方向 + 语义过滤 + 分层返回。

        direction: downstream（正向：改了谁会受影响）/ upstream（反向）/ both
        relations: 白名单；默认 CAUSAL_RELATIONS（代码因果边）
        symbol_level: True 时扩展关系白名单到符号级（含 contains/references/extends）
        """
        start_nodes = self.find_node(keyword, prefer_symbols=symbol_level)
        if not start_nodes:
            return {"error": f"未找到匹配 '{keyword}' 的节点"}

        rel_filter = relations if relations is not None else (
            self.SYMBOL_LEVEL_RELATIONS if symbol_level else self.CAUSAL_RELATIONS
        )
        root = start_nodes[0]
        visited: Set[str] = {root}
        layers: Dict[int, List[str]] = defaultdict(list)
        layers[0] = [root]

        queue: deque[Tuple[str, int]] = deque([(root, 0)])
        while queue:
            node_id, depth = queue.popleft()
            if depth >= max_depth:
                continue

            neighbors: List[Tuple[str, str]] = []
            if direction in ("downstream", "both"):
                neighbors.extend(self.adj.get(node_id, []))
            if direction in ("upstream", "both"):
                neighbors.extend(self.reverse_adj.get(node_id, []))

            for nid, rel in neighbors:
                if nid in visited:
                    continue
                if rel_filter and rel not in rel_filter:
                    continue
                visited.add(nid)
                layers[depth + 1].append(nid)
                queue.append((nid, depth + 1))

        by_depth: List[Dict] = []
        for d in range(1, max_depth + 1):
            if d not in layers:
                continue
            by_depth.append(
                {
                    "depth": d,
                    "count": len(layers[d]),
                    "nodes": [self._blast_node_summary(n) for n in layers[d]],
                }
            )

        dim_summary: Dict[str, int] = defaultdict(int)
        mod_summary: Dict[str, int] = defaultdict(int)
        for d in range(1, max_depth + 1):
            for nid in layers.get(d, []):
                meta = self.nodes.get(nid, {}).get("meta", {})
                dim = meta.get("dimension") or meta.get("dimension_inferred") or ""
                mod = meta.get("module") or ""
                if dim:
                    dim_summary[dim] += 1
                if mod:
                    mod_summary[mod] += 1

        return {
            "root": root,
            "root_meta": self.nodes.get(root, {}).get("meta", {}),
            "direction": direction,
            "max_depth": max_depth,
            "relations_filter": sorted(rel_filter) if rel_filter else "all",
            "total_affected": len(visited) - 1,
            "by_depth": by_depth,
            "dimension_summary": dict(dim_summary),
            "module_summary": dict(mod_summary),
        }

    def _blast_node_summary(self, nid: str) -> Dict:
        node = self.nodes.get(nid, {})
        meta = node.get("meta", {})
        out: Dict[str, Any] = {
            "id": nid,
            "type": node.get("type", "unknown"),
            "path": meta.get("path", ""),
            "module": meta.get("module", ""),
        }
        dim = meta.get("dimension") or meta.get("dimension_inferred")
        if dim:
            out["dimension"] = dim
        doc_id = meta.get("doc_id")
        if doc_id:
            out["doc_id"] = doc_id
        return out

    # ── 孤岛检测 ──

    def find_orphans(self) -> Dict:
        """找到没有任何边的节点。"""
        # PG 模式：用 SQL NOT EXISTS 避免全量边加载
        if self.is_pg_mode:
            return self._find_orphans_pg()

        connected = set()
        for e in self.edges:
            connected.add(e["source"])
            connected.add(e["target"])

        orphans = []
        for nid, node in self.nodes.items():
            if nid not in connected:
                orphans.append(self._node_summary(nid))

        return {
            "total_nodes": len(self.nodes),
            "orphan_count": len(orphans),
            "orphans": orphans,
        }

    def _find_orphans_pg(self) -> Dict:
        """PG 模式孤岛检测：委托 bridge 层。"""
        if not self._bridge:
            return {"total_nodes": 0, "orphan_count": 0, "orphans": []}
        try:
            rows = self._bridge.find_orphans()
            orphans = [
                {
                    "id": r["id"],
                    "type": r["type"],
                    "path": (r.get("meta") or {}).get("path", "") if isinstance(r.get("meta"), dict) else "",
                }
                for r in rows
            ]
            total = self._bridge.node_count()
            return {"total_nodes": total, "orphan_count": len(rows), "orphans": orphans}
        except Exception:
            return {"total_nodes": 0, "orphan_count": 0, "orphans": []}

    # ── 置信口径（W5b · 与 kg_preflight.corpus_health 同一实现）──

    def confidence_annotation(self) -> Dict:
        """本引擎已加载边的置信画像（只读 · 不改边）。

        为什么排名面必须带它：hotspots / 跨模块耦合把"AST 抽出的 calls 边"与
        "候选语义边（same_as_candidate / references_doc）"放在同一个度数里数，
        不标注就等于把线索当证据。覆盖不足时 `usage_policy=candidate_only`，
        提醒消费方"这是发现候选，不是判据"。

        只标注不改事实：本方法不补写 confidence_level、不提升 AMBIGUOUS、
        不影响度数排名；PG 按需模式未加载边时给 unknown（缺数据不发绿）。
        """
        from scripts.search.kg_confidence import confidence_profile

        if not self.edges:
            return {
                "usage_policy": "unknown",
                "reason": "无已加载边（PG 按需模式或空图）：不判 citable（缺数据不发绿）",
                "coverage": 0.0,
                "ambiguous_ratio": 0.0,
                "total_edges": 0,
                "classified_edges": 0,
                "unclassified_edges": 0,
                "distribution": {},
                "by_relation": {},
            }
        return confidence_profile(self.edges)

    # ── 热度排名 ──

    def hotspots(self, top_n: int = 20) -> Dict:
        """按被引用次数排序。"""
        # PG 模式：SQL 聚合度统计
        if self.is_pg_mode:
            stats_list = self._bridge.degree_stats(top_n=top_n)
            return {
                "top_nodes": [
                    {
                        **self._node_summary(s["id"]),
                        "degree": s["total_degree"],
                        "in": s["in_degree"],
                        "out": s["out_degree"],
                    }
                    for s in stats_list
                ],
                "confidence": self.confidence_annotation(),
            }

        in_degree = defaultdict(int)
        out_degree = defaultdict(int)
        for e in self.edges:
            in_degree[e["target"]] += 1
            out_degree[e["source"]] += 1

        combined = defaultdict(int)
        for nid in self.nodes:
            combined[nid] = in_degree.get(nid, 0) + out_degree.get(nid, 0)

        ranked = sorted(combined.items(), key=lambda x: x[1], reverse=True)[:top_n]
        return {
            "top_nodes": [
                {**self._node_summary(nid), "degree": deg, "in": in_degree.get(nid, 0), "out": out_degree.get(nid, 0)}
                for nid, deg in ranked
            ],
            "confidence": self.confidence_annotation(),
        }

    # ── 跨模块耦合 ──

    def cross_module_coupling(self) -> Dict:
        """找到跨模块的边。"""
        # PG 模式：SQL 聚合跨模块耦合
        if self.is_pg_mode:
            result = self._bridge.cross_module_edges()
            return {
                "cross_module_edges": result.get("cross_module_count", 0),
                "total_edges": result.get("total_edges", 0),
                "coupling_pairs": result.get("coupling_pairs", []),
                "confidence": self.confidence_annotation(),
            }

        coupling: Dict[str, int] = defaultdict(int)
        cross_edges = []

        for e in self.edges:
            src_node = self.nodes.get(e["source"], {})
            tgt_node = self.nodes.get(e["target"], {})
            src_mod = src_node.get("meta", {}).get("module", "unknown")
            tgt_mod = tgt_node.get("meta", {}).get("module", "unknown")

            if src_mod and tgt_mod and src_mod != tgt_mod:
                pair = tuple(sorted([src_mod, tgt_mod]))
                coupling[f"{pair[0]} <-> {pair[1]}"] += 1

        ranked = sorted(coupling.items(), key=lambda x: x[1], reverse=True)
        return {
            "cross_module_edges": sum(coupling.values()),
            "total_edges": len(self.edges),
            "coupling_pairs": [{"pair": p, "edge_count": c} for p, c in ranked[:20]],
            "confidence": self.confidence_annotation(),
        }

    # ── 惊奇发现（ADR-0250） ──

    def surprising_connections(self, top_n: int = 20) -> Dict:
        """发现跨类型、跨社区的意外连接。

        复合惊奇分算法：
          - 跨类型边 +2 (imports vs documents vs tests etc.)
          - 跨社区边 +1
          - 边缘节点→枢纽节点 +1
          - 低信心度边 (confidence_level=AMBIGUOUS) +1

        在 lite 层 (669节点) 运行以保证性能。
        """
        try:
            from scripts.search.kg_wenpu.community_detection import community_of
        except ImportError:
            community_of = None

        scores: List[Dict[str, Any]] = []

        for e in self.edges:
            src = e.get("source", "")
            tgt = e.get("target", "")
            rel = self._edge_relation(e)
            if not src or not tgt:
                continue

            surprise = 0.0
            reasons: List[str] = []

            # 1. 跨类型边 +2
            src_node = self.nodes.get(src, {})
            tgt_node = self.nodes.get(tgt, {})
            src_type = src_node.get("type", "unknown") if isinstance(src_node, dict) else "unknown"
            tgt_type = tgt_node.get("type", "unknown") if isinstance(tgt_node, dict) else "unknown"
            if src_type != tgt_type:
                surprise += 2.0
                reasons.append(f"cross-type({src_type}→{tgt_type})")

            # 2. 跨社区边 +1
            if community_of:
                src_comm = community_of(src)
                tgt_comm = community_of(tgt)
                if src_comm is not None and tgt_comm is not None and src_comm != tgt_comm:
                    surprise += 1.0
                    reasons.append(f"cross-community({src_comm}→{tgt_comm})")

            # 3. 边缘→枢纽连接 +1 (枢纽: degree > 10)
            src_degree = len(self.adj.get(src, [])) + len(self.reverse_adj.get(src, []))
            tgt_degree = len(self.adj.get(tgt, [])) + len(self.reverse_adj.get(tgt, []))
            if (src_degree <= 3 and tgt_degree > 10) or (tgt_degree <= 3 and src_degree > 10):
                surprise += 1.0
                reasons.append("edge-to-hub")

            # 4. 低信心边 +1
            meta = e.get("meta", {})
            if isinstance(meta, dict) and meta.get("confidence_level") == "AMBIGUOUS":
                surprise += 1.0
                reasons.append("ambiguous-confidence")

            if surprise > 0:
                scores.append({
                    "source": src,
                    "target": tgt,
                    "relation": rel,
                    "surprise_score": round(surprise, 1),
                    "reasons": reasons,
                    "src_type": src_type,
                    "tgt_type": tgt_type,
                    "confidence_level": meta.get("confidence_level", "EXTRACTED") if isinstance(meta, dict) else "EXTRACTED",
                })

        scores.sort(key=lambda x: x["surprise_score"], reverse=True)
        top = scores[:top_n]

        return {
            "surprising_connections": top,
            "total_scored": len(scores),
            "query": f"top_{top_n}",
        }

    # ── 依赖路径 ──

    def find_path(self, from_kw: str, to_kw: str) -> Dict:
        """BFS 找最短路径。"""
        from_nodes = self.find_node(from_kw)
        to_nodes = self.find_node(to_kw)
        if not from_nodes:
            return {"error": f"未找到 '{from_kw}'"}
        if not to_nodes:
            return {"error": f"未找到 '{to_kw}'"}

        start = from_nodes[0]
        targets = set(to_nodes)

        # BFS
        visited = {start}
        parent = {}
        queue = deque([start])
        found = None

        while queue:
            node = queue.popleft()
            if node in targets:
                found = node
                break
            for tgt, rel in self.adj.get(node, []):
                if tgt not in visited:
                    visited.add(tgt)
                    parent[tgt] = (node, rel)
                    queue.append(tgt)
            for src, rel in self.reverse_adj.get(node, []):
                if src not in visited:
                    visited.add(src)
                    parent[src] = (node, rel)
                    queue.append(src)

        if not found:
            return {"path": None, "message": f"从 '{from_kw}' 到 '{to_kw}' 不可达"}

        # 回溯路径
        path = [found]
        cur = found
        while cur in parent:
            prev, rel = parent[cur]
            path.append(prev)
            cur = prev
        path.reverse()

        return {
            "from": start,
            "to": found,
            "hops": len(path) - 1,
            "path": [self._node_summary(n) for n in path],
        }

    # ── 图谱统计 ──

    def stats(self) -> Dict:
        """图谱总体统计。"""
        # PG 模式：节点类型从内存算，边关系从 PG 聚合
        if self.is_pg_mode:
            return self._stats_pg()

        type_counts = defaultdict(int)
        for n in self.nodes.values():
            type_counts[n.get("type", "unknown")] += 1

        relation_counts = defaultdict(int)
        for e in self.edges:
            relation_counts[self._edge_relation(e)] += 1

        # 成本叙事：估算图谱查询 vs 直接扫描的 token 节省（学自 codegraph）
        avg_code_tokens = 800  # 平均每个 code_unit 的 token 数
        avg_doc_tokens = 500   # 平均每个 doc 的 token 数
        code_count = type_counts.get("code_unit", 0)
        doc_count = type_counts.get("doc", 0) + type_counts.get("doc_section", 0)
        est_scan_tokens = code_count * avg_code_tokens + doc_count * avg_doc_tokens
        avg_query_tokens = 2000  # 单次图谱查询平均消耗
        saving_pct = min(99.99, round((1 - avg_query_tokens / max(est_scan_tokens, 1)) * 100, 2)) if est_scan_tokens > 0 else 0

        return {
            "total_nodes": len(self.nodes),
            "total_edges": len(self.edges),
            "node_types": dict(type_counts),
            "edge_relations": dict(relation_counts),
            "cost_estimate": {
                "est_full_scan_tokens": est_scan_tokens,
                "avg_query_tokens": avg_query_tokens,
                "saving_pct": saving_pct,
                "code_units": code_count,
                "doc_units": doc_count,
            },
        }

    def _stats_pg(self) -> Dict:
        """PG 模式统计：节点类型从内存，边关系从 SQL 聚合。"""
        type_counts: Dict[str, int] = defaultdict(int)
        for n in self.nodes.values():
            type_counts[n.get("type", "unknown")] += 1

        total_edges = self._bridge.edge_count()
        # 边关系聚合从 PG（委托 bridge 层）
        relation_counts: Dict[str, int] = {}
        try:
            relation_counts = self._bridge.edge_relation_counts()
        except Exception:
            pass

        avg_code_tokens = 800
        avg_doc_tokens = 500
        code_count = type_counts.get("code_unit", 0)
        doc_count = type_counts.get("doc", 0) + type_counts.get("doc_section", 0)
        est_scan_tokens = code_count * avg_code_tokens + doc_count * avg_doc_tokens
        avg_query_tokens = 2000
        saving_pct = min(99.99, round((1 - avg_query_tokens / max(est_scan_tokens, 1)) * 100, 2)) if est_scan_tokens > 0 else 0

        return {
            "total_nodes": len(self.nodes),
            "total_edges": total_edges,
            "node_types": dict(type_counts),
            "edge_relations": relation_counts,
            "cost_estimate": {
                "est_full_scan_tokens": est_scan_tokens,
                "avg_query_tokens": avg_query_tokens,
                "saving_pct": saving_pct,
                "code_units": code_count,
                "doc_units": doc_count,
            },
        }

    # ── 辅助 ──

    def _node_summary(self, nid: str, compact: bool = True) -> Dict:
        """节点摘要。

        compact=True (L1默认): 仅 id/type/path (3字段, ~60B/节点)
        compact=False (--verbose): id/type/path/doc_id/module (5字段, ~120B/节点)
        """
        node = self.nodes.get(nid, {})
        meta = node.get("meta", {})
        result = {
            "id": nid,
            "type": node.get("type", "unknown"),
            "path": meta.get("path", ""),
        }
        if not compact:
            result["doc_id"] = meta.get("doc_id", "")
            result["module"] = meta.get("module", "")
        return result

    def _node_label(self, nid: str) -> str:
        node = self.nodes.get(nid, {})
        meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
        return str(meta.get("title") or meta.get("path") or meta.get("doc_id") or meta.get("module") or nid)

    def _public_node(self, nid: str) -> Dict[str, Any]:
        node = self.nodes.get(nid, {})
        meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
        return {
            "id": nid,
            "label": self._node_label(nid),
            "type": node.get("type", "unknown"),
            "path": meta.get("path") or meta.get("doc_id") or "",
            "module": meta.get("module") or "",
            "owner": meta.get("owner") or "",
            "lifecycle": meta.get("lifecycle") or "",
            "activation_state": meta.get("activation_state") or meta.get("publication_state") or "",
            "approval_status": meta.get("approval_status") or "",
            "meta": {
                "dimension": meta.get("dimension") or meta.get("dimension_inferred") or "",
                "source": meta.get("source") or meta.get("source_path") or "",
                "updated_at": meta.get("updated_at") or meta.get("mtime_utc") or "",
            },
        }

    def _public_edge(self, edge: Dict[str, Any]) -> Dict[str, Any]:
        relation = self._edge_relation(edge)
        annotation = edge.get("annotation") if isinstance(edge.get("annotation"), dict) else {}
        return {
            "source": edge.get("source", ""),
            "target": edge.get("target", ""),
            "relation": relation,
            "label": annotation.get("label") or self.RELATION_LABELS.get(relation, relation),
            "kind": (
                "causal"
                if relation in self.CAUSAL_RELATIONS
                else ("approval" if "approval" in relation else "reference")
            ),
            "annotation": annotation,
        }

    def _edge_evidence(self, edge: Dict[str, Any]) -> List[str]:
        annotation = edge.get("annotation") if isinstance(edge.get("annotation"), dict) else {}
        evidence = annotation.get("evidence") if isinstance(annotation.get("evidence"), list) else []
        if evidence:
            return [str(item) for item in evidence[:6]]
        refs = []
        for key in ("source", "target"):
            node = self.nodes.get(str(edge.get(key) or ""), {})
            meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
            ref = meta.get("path") or meta.get("doc_id") or meta.get("source_path") or meta.get("module")
            if ref:
                refs.append(str(ref))
        return refs[:6]

    def semantic_chain_view(self, keyword: str = "", *, limit: int = 8) -> Dict[str, Any]:
        """Return explainable core-chain paths without promoting candidates."""
        # PG 模式：从数据库按关系类型查询，避免加载全量 844K 边
        if self.is_pg_mode:
            return self._semantic_chain_view_pg(keyword, limit=limit)

        matches = self.find_node(keyword) if keyword else []
        focus_ids: Set[str] = set(matches[:10])
        keyword_l = str(keyword or "").lower()

        def edge_matches(edge: Dict[str, Any]) -> bool:
            if not focus_ids and not keyword_l:
                return True
            endpoints = {str(edge.get("source") or ""), str(edge.get("target") or "")}
            if endpoints & focus_ids:
                return True
            text = " ".join(
                [
                    str(edge.get("source") or ""),
                    str(edge.get("target") or ""),
                    self._node_label(str(edge.get("source") or "")),
                    self._node_label(str(edge.get("target") or "")),
                ]
            ).lower()
            return bool(keyword_l and keyword_l in text)

        relation_counts: Dict[str, int] = defaultdict(int)
        chain_paths: Dict[str, List[Dict[str, Any]]] = {relation: [] for relation in self.CORE_SEMANTIC_CHAIN_RELATIONS}
        fallback_paths: Dict[str, List[Dict[str, Any]]] = {
            relation: [] for relation in self.CORE_SEMANTIC_CHAIN_RELATIONS
        }
        for edge in self.edges:
            relation = self._edge_relation(edge)
            if relation not in self.CORE_SEMANTIC_CHAIN_RELATIONS:
                continue
            relation_counts[relation] += 1
            annotation = edge.get("annotation") if isinstance(edge.get("annotation"), dict) else {}
            path = {
                "source": self._public_node(str(edge.get("source") or "")),
                "target": self._public_node(str(edge.get("target") or "")),
                "relation": relation,
                "relation_label": self.RELATION_LABELS.get(relation, relation),
                "state": str((annotation.get("governance") or {}).get("state") or edge.get("state") or "candidate"),
                "execution": str((annotation.get("governance") or {}).get("execution") or "dry_run"),
                "writes": False,
                "confidence": annotation.get("confidence", edge.get("confidence", "")),
                "evidence": self._edge_evidence(edge),
            }
            if len(fallback_paths[relation]) < limit:
                fallback_paths[relation].append(path)
            if edge_matches(edge) and len(chain_paths[relation]) < limit:
                chain_paths[relation].append(path)

        for relation in self.CORE_SEMANTIC_CHAIN_RELATIONS:
            if not chain_paths[relation]:
                chain_paths[relation] = fallback_paths[relation][: max(1, min(3, limit))]

        touched_ids: List[str] = []
        for paths in chain_paths.values():
            for path in paths:
                for side in ("source", "target"):
                    node_id = str((path.get(side) or {}).get("id") or "")
                    if node_id:
                        touched_ids.append(node_id)
        if not touched_ids:
            touched_ids = (matches or self._ranked_nodes(limit))[:limit]
        focus_id = matches[0] if matches else (touched_ids[0] if touched_ids else "")
        chains = {
            relation: {
                "count": int(relation_counts.get(relation, 0)),
                "status": "present" if relation_counts.get(relation, 0) else "missing",
                "sample_paths": chain_paths[relation],
                "candidate_sources": sorted(
                    {item for path in chain_paths[relation] for item in (path.get("evidence") or [])}
                )[:8],
                "state_policy": {"state": "candidate", "execution": "dry_run", "writes": False},
            }
            for relation in sorted(self.CORE_SEMANTIC_CHAIN_RELATIONS)
        }
        return {
            "schema": "kg_core_semantic_chain_answer.v1",
            "query": keyword,
            "focus": self._focus_payload(focus_id),
            "core_chain": chains,
            "answer_intents": {
                "implementation": ["documents", "implements"],
                "tests": ["tests"],
                "changes": ["changed_by"],
                "verification": ["verifies"],
            },
            "candidate_action_package": {
                "state": "candidate",
                "execution": "dry_run",
                "writes": False,
                "human_review_required": True,
                "relations": sorted(self.CORE_SEMANTIC_CHAIN_RELATIONS),
            },
            "touched_node_ids": touched_ids[:80],
            "writes": False,
        }

    def _semantic_chain_view_pg(self, keyword: str = "", *, limit: int = 8) -> Dict[str, Any]:
        """PG 模式核心语义链视图：按关系类型 SQL 查询，避免全量边加载。"""
        matches = self.find_node(keyword) if keyword else []
        focus_ids: Set[str] = set(matches[:10])
        keyword_l = str(keyword or "").lower()

        relation_counts: Dict[str, int] = {}
        chain_paths: Dict[str, List[Dict[str, Any]]] = {r: [] for r in self.CORE_SEMANTIC_CHAIN_RELATIONS}
        fallback_paths: Dict[str, List[Dict[str, Any]]] = {r: [] for r in self.CORE_SEMANTIC_CHAIN_RELATIONS}

        try:
            relation_list = sorted(self.CORE_SEMANTIC_CHAIN_RELATIONS)

            # 获取每种核心关系的边计数（委托 bridge 层）
            all_counts = self._bridge.edge_relation_counts()
            for rel in relation_list:
                if rel in all_counts:
                    relation_counts[rel] = all_counts[rel]

            # 获取每种关系的样本边（委托 bridge 层）
            sample_edges = self._bridge.semantic_chain_edges(
                relation_list, per_relation_limit=limit * 3
            )
            for relation in relation_list:
                rows = sample_edges.get(relation, [])
                for row in rows:
                    edge = {
                        "source": row["source"],
                        "target": row["target"],
                        "relation": row["relation"],
                        "weight": row["weight"],
                    }
                    # 读取 annotation（如 PG 有 annotation 列）
                    ann = row.get("annotation") if isinstance(row.get("annotation"), dict) else {}
                    gov = ann.get("governance") if isinstance(ann.get("governance"), dict) else {}
                    path = {
                        "source": self._public_node(str(edge.get("source") or "")),
                        "target": self._public_node(str(edge.get("target") or "")),
                        "relation": relation,
                        "relation_label": self.RELATION_LABELS.get(relation, relation),
                        "state": str(gov.get("state") or "candidate"),
                        "execution": str(gov.get("execution") or "dry_run"),
                        "writes": bool(gov.get("writes", False)),
                        "confidence": str(ann.get("confidence", "")),
                        "evidence": self._edge_evidence({**edge, "annotation": ann}),
                    }
                    if len(fallback_paths[relation]) < limit:
                        fallback_paths[relation].append(path)

                    # 关键词匹配
                    if keyword_l:
                        src_label = (path["source"].get("label") or "").lower()
                        tgt_label = (path["target"].get("label") or "").lower()
                        if (keyword_l in src_label or keyword_l in tgt_label or
                                keyword_l in str(row["source"]).lower() or
                                keyword_l in str(row["target"]).lower()):
                            if len(chain_paths[relation]) < limit:
                                chain_paths[relation].append(path)
                    elif focus_ids:
                        if row["source"] in focus_ids or row["target"] in focus_ids:
                            if len(chain_paths[relation]) < limit:
                                chain_paths[relation].append(path)
        except Exception:
            pass

        for relation in self.CORE_SEMANTIC_CHAIN_RELATIONS:
            if not chain_paths[relation]:
                chain_paths[relation] = fallback_paths[relation][: max(1, min(3, limit))]

        touched_ids: List[str] = []
        for paths in chain_paths.values():
            for path in paths:
                for side in ("source", "target"):
                    node_id = str((path.get(side) or {}).get("id") or "")
                    if node_id:
                        touched_ids.append(node_id)
        if not touched_ids:
            touched_ids = (matches or self._ranked_nodes(limit))[:limit]
        focus_id = matches[0] if matches else (touched_ids[0] if touched_ids else "")
        chains = {
            relation: {
                "count": int(relation_counts.get(relation, 0)),
                "status": "present" if relation_counts.get(relation, 0) else "missing",
                "sample_paths": chain_paths[relation],
                "candidate_sources": sorted(
                    {item for path in chain_paths[relation] for item in (path.get("evidence") or [])}
                )[:8],
                "state_policy": {"state": "candidate", "execution": "dry_run", "writes": False},
            }
            for relation in sorted(self.CORE_SEMANTIC_CHAIN_RELATIONS)
        }
        return {
            "schema": "kg_core_semantic_chain_answer.v1",
            "query": keyword,
            "focus": self._focus_payload(focus_id),
            "core_chain": chains,
            "answer_intents": {
                "implementation": ["documents", "implements"],
                "tests": ["tests"],
                "changes": ["changed_by"],
                "verification": ["verifies"],
            },
            "candidate_action_package": {
                "state": "candidate",
                "execution": "dry_run",
                "writes": False,
                "human_review_required": True,
                "relations": sorted(self.CORE_SEMANTIC_CHAIN_RELATIONS),
            },
            "touched_node_ids": touched_ids[:80],
            "writes": False,
        }

    def _subgraph_payload(self, ids: List[str], *, focus: str = "", layout: str = "status") -> Dict[str, Any]:
        keep: List[str] = []
        seen: Set[str] = set()
        for nid in ids:
            if nid in self.nodes and nid not in seen:
                keep.append(nid)
                seen.add(nid)
            if len(keep) >= 80:
                break
        keep_set = set(keep)

        # PG 模式：从数据库批量获取边
        if self.is_pg_mode:
            edges = self._subgraph_edges_pg(keep_set)
        else:
            edges = [
                self._public_edge(e) for e in self.edges
                if e.get("source") in keep_set and e.get("target") in keep_set
            ][:160]
        return {
            "layout": layout,
            "focus_node_id": focus if focus in keep_set else (keep[0] if keep else ""),
            "nodes": [self._public_node(nid) for nid in keep],
            "edges": edges,
        }

    def _subgraph_edges_pg(self, keep_set: Set[str]) -> List[Dict[str, Any]]:
        """PG 模式：获取 keep_set 内节点之间的边（委托 bridge 层）。"""
        id_list = list(keep_set)[:200]
        if not id_list:
            return []
        try:
            rows = self._bridge.subgraph_edges(id_list, limit=160)
            return [
                self._public_edge({
                    "source": row["source"],
                    "target": row["target"],
                    "relation": row["relation"],
                    "weight": row["weight"],
                })
                for row in rows
            ]
        except Exception:
            return []

    def _focus_payload(self, nid: str) -> Dict[str, Any]:
        if not nid or nid not in self.nodes:
            return {"id": "", "label": "", "meta": {}, "incoming": [], "outgoing": []}
        incoming = [
            {
                "source": src,
                "source_label": self._node_label(src),
                "relation": rel,
                "relation_label": self.RELATION_LABELS.get(rel, rel),
            }
            for src, rel in self.reverse_adj.get(nid, [])[:20]
        ]
        outgoing = [
            {
                "target": tgt,
                "target_label": self._node_label(tgt),
                "relation": rel,
                "relation_label": self.RELATION_LABELS.get(rel, rel),
            }
            for tgt, rel in self.adj.get(nid, [])[:20]
        ]
        node = self._public_node(nid)
        return {
            "id": nid,
            "label": node.get("label", nid),
            "type": node.get("type", "unknown"),
            "path": node.get("path", ""),
            "meta": node,
            "incoming": incoming,
            "outgoing": outgoing,
        }

    def _ranked_nodes(self, limit: int = 64) -> List[str]:
        # PG 模式：用度统计排名
        if self.is_pg_mode:
            stats_list = self._bridge.degree_stats(top_n=limit)
            return [s["id"] for s in stats_list if s["id"] in self.nodes]

        scores: Dict[str, int] = defaultdict(int)
        for e in self.edges:
            scores[e.get("source", "")] += 1
            scores[e.get("target", "")] += 1
        return [nid for nid, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0])) if nid in self.nodes][
            :limit
        ]

    def _mode_extensions(
        self,
        mode: str,
        result: Dict[str, Any],
        *,
        node_ids: List[str],
        focus_id: str = "",
        layout: str = "",
        mode_summary: str = "",
        evidence_basis: Optional[List[str]] = None,
        action_label: str = "生成 dry-run 治理建议",
    ) -> Dict[str, Any]:
        focus = focus_id or (node_ids[0] if node_ids else "")
        subgraph = self._subgraph_payload(node_ids, focus=focus, layout=layout or mode)
        return {
            "graph": subgraph,
            "focus": self._focus_payload(focus),
            "freshness": {
                "status": "unknown",
                "built_at": "",
                "age_minutes": None,
                "source": "knowledge_graph",
            },
            "source": {
                "kind": "knowledge_graph",
                "node_count": len(self.nodes),
                "edge_count": self._bridge.edge_count() if self.is_pg_mode else len(self.edges),
            },
            "explain": {
                "relation_labels": self.RELATION_LABELS,
                "mode_summary": mode_summary,
                "evidence_basis": evidence_basis or ["data/knowledge_graph.json", "GraphEngine.query_mode"],
            },
            "reasoning_paths": {
                "schema": "kg_reasoning_paths.v1",
                "evidence_paths": [
                    edge
                    for edge in subgraph.get("edges", [])
                    if edge.get("relation") in {"references_doc", "evidence_for", "documented_by", "documents"}
                ][:12],
                "impact_paths": [
                    edge
                    for edge in subgraph.get("edges", [])
                    if edge.get("relation") in self.CAUSAL_RELATIONS
                    or edge.get("relation") in {"impacts", "triggers", "causes"}
                ][:12],
                "temporal_or_alternative_paths": [
                    edge
                    for edge in subgraph.get("edges", [])
                    if edge.get("relation") in {"supersedes", "version_of", "same_as_candidate", "alias_of_candidate"}
                ][:12],
                "embodiment_wakeup_paths": [
                    edge
                    for edge in subgraph.get("edges", [])
                    if edge.get("relation")
                    in {"awakens", "feeds_subconscious", "projects_body_signal", "routes_action", "guards_identity"}
                ][:12],
                "writes": False,
            },
            "recommended_next_actions": [
                {
                    "id": f"kg.{mode}.dry_run",
                    "label": action_label,
                    "kind": "dry_run",
                    "audit_hint": "只生成建议，不直接修改知识图谱或审批态。",
                    "payload": {
                        "mode": mode,
                        "result_keys": sorted(result.keys()),
                        "requires_human_review": mode in {"approval", "governance"},
                    },
                }
            ],
        }

    def query_mode(self, mode: str, keyword: str = "", depth: int = 2, lens_id: str = "") -> Dict:
        mode_key = str(mode or "").strip().lower()
        if mode_key == "impact":
            if not keyword:
                return {"error": "mode=impact 需要 --query <关键词/路径>"}
            result = self.blast_radius(keyword, direction="both", max_depth=max(1, int(depth or 2)))
            if result.get("error"):
                return result
            impact_ids = [result.get("root", "")]
            for layer in result.get("by_depth", []):
                impact_ids.extend([n.get("id", "") for n in layer.get("nodes", [])])
            return {
                "mode": "impact",
                "why": "按 2-hop 有向/反向爆炸半径评估影响面。",
                "confidence": "medium",
                "limits": ["依赖当前 knowledge_graph 覆盖范围", "未建模的运行时动态调用不会出现"],
                "711_dim": ["self_description", "verification", "diagnosis"],
                "result": result,
                **self._mode_extensions(
                    "impact",
                    result,
                    node_ids=impact_ids,
                    focus_id=result.get("root", ""),
                    layout="impact",
                    mode_summary="中心为查询命中的知识节点，外圈按影响深度分层。",
                    action_label="生成影响面复核 dry-run",
                ),
            }

        if mode_key == "status":
            activation_counts: Dict[str, int] = defaultdict(int)
            lifecycle_counts: Dict[str, int] = defaultdict(int)
            for node in self.nodes.values():
                meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
                act = str(meta.get("activation_state") or meta.get("publication_state") or "unset")
                activation_counts[act] += 1
                lifecycle = str(meta.get("lifecycle") or "unknown")
                lifecycle_counts[lifecycle] += 1
            result = {
                "node_count": len(self.nodes),
                "edge_count": self._bridge.edge_count() if self.is_pg_mode else len(self.edges),
                "activation_state_counts": dict(activation_counts),
                "lifecycle_counts": dict(lifecycle_counts),
            }
            return {
                "mode": "status",
                "why": "按 activation_state/lifecycle 查看知识当前态与成熟度分层。",
                "confidence": "high",
                "limits": ["依赖节点 meta 字段完整度", "旧节点可能缺 lifecycle 字段"],
                "711_dim": ["verification", "healing", "evolution"],
                "result": result,
                **self._mode_extensions(
                    "status",
                    result,
                    node_ids=self._ranked_nodes(72),
                    layout="status",
                    mode_summary="按节点度数抽取主干图，辅助判断知识图谱是否成网。",
                    action_label="生成态势刷新 dry-run",
                ),
            }

        if mode_key == "governance":
            gaps: List[Dict[str, Any]] = []
            for nid, node in self.nodes.items():
                meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
                missing = []
                if not meta.get("owner"):
                    missing.append("owner")
                if not meta.get("lifecycle"):
                    missing.append("lifecycle")
                checks = meta.get("711_checks")
                if not isinstance(checks, dict):
                    missing.append("711_checks")
                if missing:
                    gaps.append(
                        {
                            "id": nid,
                            "type": node.get("type", "unknown"),
                            "path": meta.get("path") or meta.get("doc_id") or "",
                            "missing": missing,
                        }
                    )
            gaps = sorted(gaps, key=lambda x: (-len(x.get("missing", [])), x.get("path", "")))
            result = {
                "gap_count": len(gaps),
                "gaps": gaps[:120],
            }
            return {
                "mode": "governance",
                "why": "扫描 owner/lifecycle/711_checks 缺口，形成治理任务入口。",
                "confidence": "high",
                "limits": ["当前只检查字段存在性，不判断字段值正确性"],
                "711_dim": ["organization", "programming", "one_person", "one_party"],
                "result": result,
                **self._mode_extensions(
                    "governance",
                    result,
                    node_ids=[g.get("id", "") for g in gaps[:80]],
                    layout="governance",
                    mode_summary="缺 owner、lifecycle、711_checks 的节点形成守界热区。",
                    evidence_basis=["node.meta.owner", "node.meta.lifecycle", "node.meta.711_checks"],
                    action_label="生成守界补字段 dry-run",
                ),
            }

        if mode_key == "approval":
            approval_buckets: Dict[str, int] = defaultdict(int)
            samples: List[Dict[str, Any]] = []
            for nid, node in self.nodes.items():
                meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
                approval = str(meta.get("approval_status") or meta.get("activation_state") or "unset")
                approval_buckets[approval] += 1
                if len(samples) < 120:
                    samples.append(
                        {
                            "id": nid,
                            "type": node.get("type", "unknown"),
                            "path": meta.get("path") or meta.get("doc_id") or "",
                            "approval_status": approval,
                            "owner": meta.get("owner") or "",
                        }
                    )
            result = {
                "approval_counts": dict(approval_buckets),
                "items": samples,
            }
            return {
                "mode": "approval",
                "why": "按审批/激活状态查看是否存在候选态误报为确认态的风险。",
                "confidence": "medium",
                "limits": ["approval_status 缺失时退化为 activation_state", "不替代人工审批流"],
                "711_dim": ["verification", "healing", "one_person"],
                "result": result,
                **self._mode_extensions(
                    "approval",
                    result,
                    node_ids=[item.get("id", "") for item in samples[:80]],
                    layout="approval",
                    mode_summary="按审批状态抽样展示，避免把机器建议态误读为人工确认态。",
                    evidence_basis=["node.meta.approval_status", "node.meta.activation_state"],
                    action_label="生成审批复核 dry-run",
                ),
            }

        if mode_key == "semantic":
            result = self.semantic_chain_view(keyword, limit=8)
            lens_meta = {}
            if lens_id:
                lens = get_lens(lens_id)
                if lens:
                    lens_meta = {
                        "lens_id": lens_id,
                        "effective_families": get_effective_families(lens),
                        "weight_bias": lens.get("weight_bias", {}),
                    }
                    result["lens"] = lens_meta
            return {
                "mode": "semantic",
                "why": "沿 documents / implements / tests / changed_by / verifies 五条核心链回答实现、测试、变更和验证问题。",
                "confidence": "medium",
                "limits": ["候选边仍需人审晋级", "只返回当前 KG 已构建的 typed edges 与证据"],
                "711_dim": ["self_description", "verification", "diagnosis", "one_person"],
                "result": result,
                **self._mode_extensions(
                    "semantic",
                    result,
                    node_ids=result.get("touched_node_ids") or [],
                    focus_id=(result.get("focus") or {}).get("id") or "",
                    layout="semantic_chain",
                    mode_summary="五条核心链先形成可解释路径，再投影为问谱回答和洋葱 L2/L3 子图。",
                    evidence_basis=["edge.relation", "edge.annotation.evidence", "node.meta.path"],
                    action_label="生成核心语义链人审包 dry-run",
                ),
            }

        # ── 三模式共享辛势计算（P0 perf fix）─────────────────
        # potential/closure/coherence 共用一次势计算，避免 3x 重复
        _symplectic_pot = None
        _symplectic_from_index = False
        _sg = None
        _scfg = None
        if mode_key in ("potential", "closure", "coherence"):
            from services.symplectic_potential.contracts import SymplecticConfig

            # PG 模式：按需加载全量边用于辛势计算
            _edges = self.edges
            if self.is_pg_mode and not _edges:
                full_data = self._bridge.load_full_graph()
                _edges = full_data.get("edges", [])
            _sg = {"nodes": list(self.nodes.values()), "edges": _edges}
            _scfg = SymplecticConfig(embedding_dim=64, max_depth=int(depth or 2))
            # 快速路径：优先读预计算势索引（零 LLM 计算）
            try:
                _idx = storage.load_potential_index()
                if _idx and isinstance(_idx.get("states"), dict) and len(_idx["states"]) > 0:
                    from services.symplectic_potential.contracts import (
                        PotentialResult as _PR,
                        PotentialState as _PS,
                    )
                    _ss = {}
                    for _nid, _sd in _idx["states"].items():
                        _ss[_nid] = _PS(
                            node_id=_nid,
                            coherence=float(_sd.get("coherence", 1.0)),
                            tension=float(_sd.get("tension", 0.0)),
                        )
                    _symplectic_pot = _PR(states=_ss, config=_scfg, node_count=len(_ss))
                    _symplectic_from_index = True
            except Exception:
                pass
            if _symplectic_pot is None:
                from services.symplectic_potential.potential import compute_potential

                _symplectic_pot = compute_potential(_sg, config=_scfg)

        if mode_key == "potential":
            if not keyword:
                return {"error": "mode=potential 需要 --query <关键词/节点ID>"}
            pot = _symplectic_pot

            # 按关键词过滤
            keyword_lower = keyword.lower()
            filtered = {}
            for nid, state in pot.states.items():
                node = self.nodes.get(nid, {})
                label = str(node.get("label") or node.get("name") or "").lower()
                path = str(node.get("meta", {}).get("path", "") if isinstance(node.get("meta"), dict) else "").lower()
                if keyword_lower in nid.lower() or keyword_lower in label or keyword_lower in path:
                    filtered[nid] = state
            if filtered:
                result = {
                    "matched_count": len(filtered),
                    "total_count": pot.node_count,
                    "states": {k: v.to_dict() for k, v in filtered.items()},
                    "top_tension": [s.to_dict() for s in pot.top_n(10, by="tension")],
                    "bottom_coherence": [s.to_dict() for s in pot.top_n(10, by="coherence")],
                }
            else:
                result = {
                    "matched_count": 0,
                    "total_count": pot.node_count,
                    "hint": f"关键词「{keyword}」未匹配任何节点，展示全图 top 10 势差",
                    "top_tension": [s.to_dict() for s in pot.top_n(10, by="tension")],
                    "bottom_coherence": [s.to_dict() for s in pot.top_n(10, by="coherence")],
                }
            pot_ids = list(filtered.keys()) if filtered else [s["node_id"] for s in result["top_tension"]]
            return {
                "mode": "potential",
                "why": "基于辛流形(辛势引擎)计算每个知识节点的相位一致度(coherence)与势差(tension)。高势差=高冲突/高依赖。",
                "confidence": "medium",
                "limits": ["嵌入使用确定性hash而非语义模型", "势值只在当前KG快照内可比"],
                "result": result,
                **self._mode_extensions(
                    "potential",
                    result,
                    node_ids=pot_ids,
                    layout="potential",
                    mode_summary="辛势引擎全图输出：coherence(和谐度) / tension(冲突度)",
                ),
            }

        if mode_key == "closure":
            if not keyword:
                return {"error": "mode=closure 需要 --query <关键词>"}
            from services.symplectic_potential.closure import detect_closure_candidates

            pot = _symplectic_pot
            graph = _sg
            keyword_lower = keyword.lower()
            closure = detect_closure_candidates(
                graph, pot, config=_scfg, min_shared_neighbors=2, min_score=0.3, max_candidates=50
            )
            # 过滤
            relevant = [
                c for c in closure.get("candidates", [])
                if keyword_lower in c.get("source", "").lower() or keyword_lower in c.get("target", "").lower()
                or keyword_lower in c.get("source_label", "").lower() or keyword_lower in c.get("target_label", "").lower()
            ]
            result = {
                "total_candidates": closure["count"],
                "relevant_count": len(relevant),
                "candidates": relevant[:20] if relevant else closure.get("candidates", [])[:10],
            }
            return {
                "mode": "closure",
                "why": "三角闭包推理：利用辛势发现存在共同邻居但缺少直接语义边的高置信度候选边。",
                "confidence": "medium",
                "limits": ["候选边需要人审确认才能写入KG", "闭包推理不保证业务语义正确"],
                "result": result,
                **self._mode_extensions(
                    "closure",
                    result,
                    node_ids=list(set(
                        c.get("source", "") for c in (result.get("candidates") or [])
                    )),
                    layout="closure",
                    mode_summary="三角闭包候选推荐：高共享邻居 + 高辛势一致性 → 潜在缺失边",
                ),
            }

        if mode_key == "coherence":
            from services.symplectic_potential.coherence import analyze_subgraph_coherence

            pot = _symplectic_pot
            graph = _sg
            report = analyze_subgraph_coherence(graph, pot, config=_scfg)
            result = {
                "total_subgraphs": report["total_subgraphs"],
                "conflict_subgraphs": report["conflict_subgraphs"],
                "summary": report["summary"],
                "profiles": report.get("subgraph_profiles", [])[:40],
            }
            return {
                "mode": "coherence",
                "why": "按模块/领域分组检测子图层面的相位一致性。低 coherence + 高 tension → 矛盾信号。",
                "confidence": "medium",
                "limits": ["子图划分依赖 node.meta.module", "矛盾标记仅表示辛势信号，非业务确认"],
                "result": result,
                **self._mode_extensions(
                    "coherence",
                    result,
                    node_ids=[],
                    layout="coherence",
                    mode_summary="子图相位一致性报告：标记矛盾子图供治理优先处理",
                ),
            }

        modes = "impact|status|governance|approval|semantic|potential|closure|coherence"
        return {"error": f"不支持的 mode: {mode_key}（支持 {modes}）"}

    # =====================================================================
    #  四项吸收能力（shiji-kb 6D 对标 SSOT: KG_4_MODES_SHIJIAK_ABSORPTION_SSOT）
    # =====================================================================

    def journey(self, keyword: str, *, max_depth: int = 3, max_per_level: int = 5,
                symbol_level: bool = False) -> Dict:
        """BFS 路径可视化（SURFACE-1: 地铁图理念）。

        从目标节点出发，沿 calls/feeds_into 边链做 BFS，
        输出可视化路径树。

        Args:
            keyword: 起点节点关键词
            max_depth: 最大 BFS 深度（默认 3，最大 6）
            max_per_level: 每层最多展开节点数（默认 5）
            symbol_level: 仅展开 code_symbol 类型节点
        """
        max_depth = max(1, min(6, max_depth))

        # F-05: PG 模式守卫 — BFS 在 PG 下会产生 N+1 查询
        if getattr(self, '_mode', 'memory') == 'pg' and getattr(self, '_bridge', None):
            return {"error": "--journey 在 PG 模式下会产生大量 DB 查询，建议加 --tier full 走内存模式"}

        matches = self.find_node(keyword)
        if not matches:
            return {"error": f"未找到匹配 '{keyword}' 的节点"}

        root_id = matches[0]
        root_node = self.nodes.get(root_id, {})
        root_label = root_node.get("meta", {}).get("path", root_id) if isinstance(root_node.get("meta"), dict) else root_id

        PRIORITY_RELS = frozenset({"calls", "feeds_into"})
        journey_rels = PRIORITY_RELS if not symbol_level else PRIORITY_RELS

        tree_lines: List[str] = []
        tree_lines.append(f"路径起点: {root_label}")

        visited: Set[str] = {root_id}
        queue: deque = deque()

        # 初始化第一层
        neighbors = self.adj.get(root_id, [])
        priority_neighbors = [(tgt, rel) for tgt, rel in neighbors if rel in journey_rels]
        other_neighbors = [(tgt, rel) for tgt, rel in neighbors if rel not in journey_rels]
        first_level = (priority_neighbors + other_neighbors)[:max_per_level]

        for i, (tgt, rel) in enumerate(first_level):
            if tgt in visited:
                continue
            visited.add(tgt)
            tgt_node = self.nodes.get(tgt, {})
            tgt_label = tgt_node.get("meta", {}).get("path", tgt) if isinstance(tgt_node.get("meta"), dict) else tgt
            tgt_type = tgt_node.get("type", "?")

            is_last = (i == len(first_level) - 1)
            prefix = "└─" if is_last else "├─"
            rel_label = self.RELATION_LABELS.get(rel, rel)
            tree_lines.append(f"{prefix}[{rel}]→ [{tgt_type}] {tgt_label}")

            if max_depth > 1:
                queue.append((tgt, rel_label, 1, is_last, tgt_label))

        omitted_total = 0

        while queue:
            node_id, parent_rel, depth, parent_is_last, parent_label = queue.popleft()
            if depth >= max_depth:
                continue

            indent_prefix = "    " if parent_is_last else "│   "
            neighbors = self.adj.get(node_id, [])
            priority_neighbors = [(tgt, rel) for tgt, rel in neighbors if rel in journey_rels]
            other_neighbors = [(tgt, rel) for tgt, rel in neighbors if rel not in journey_rels]
            level_nodes = (priority_neighbors + other_neighbors)[:max_per_level]

            if symbol_level:
                level_nodes = [
                    (tgt, rel) for tgt, rel in level_nodes
                    if self.nodes.get(tgt, {}).get("type") == "code_symbol"
                ]

            expanded = 0
            for j, (tgt, rel) in enumerate(level_nodes):
                if tgt in visited:
                    continue
                visited.add(tgt)
                expanded += 1

                tgt_node = self.nodes.get(tgt, {})
                tgt_label = tgt_node.get("meta", {}).get("path", tgt) if isinstance(tgt_node.get("meta"), dict) else tgt
                tgt_type = tgt_node.get("type", "?")

                is_last_child = (j == len(level_nodes) - 1)
                child_prefix = "└─" if is_last_child else "├─"
                rel_label = self.RELATION_LABELS.get(rel, rel)
                tree_lines.append(f"{indent_prefix}{child_prefix}[{rel}]→ [{tgt_type}] {tgt_label}")

                queue.append((tgt, rel, depth + 1, is_last_child, tgt_label))

            omitted = len(neighbors) - len(level_nodes)
            if omitted > 0:
                omitted_total += omitted
                tree_lines.append(f"{indent_prefix}... 另有 {omitted} 条路径省略")

        return {
            "root": root_label,
            "root_id": root_id,
            "depth": max_depth,
            "max_per_level": max_per_level,
            "tree": tree_lines,
            "total_visited": len(visited),
            "omitted_edges": omitted_total,
        }

    def timeline(self, keyword: str) -> Dict:
        """时间线查询（CLUSTER-1: code_symbol 演化追踪）。

        收集目标节点相关的时间性边：changed_by、deprecated_by、
        activated_by、supersedes、evolves_from，按出现顺序展示。
        """
        matches = self.find_node(keyword)
        if not matches:
            return {"error": f"未找到匹配 '{keyword}' 的节点"}

        node_id = matches[0]
        node = self.nodes.get(node_id, {})
        node_label = node.get("meta", {}).get("path", node_id) if isinstance(node.get("meta"), dict) else node_id

        TIME_RELS = frozenset({
            "changed_by", "deprecated_by", "activated_by",
            "supersedes", "evolves_from", "created_by",
        })

        events: List[Dict] = []

        # 出边：node → target (如 node deprecated_by target)
        for tgt, rel in self.adj.get(node_id, []):
            if rel in TIME_RELS:
                tgt_node = self.nodes.get(tgt, {})
                tgt_label = tgt_node.get("meta", {}).get("path", tgt) if isinstance(tgt_node.get("meta"), dict) else tgt
                ts = tgt_node.get("meta", {}).get("timestamp", "") if isinstance(tgt_node.get("meta"), dict) else ""
                events.append({
                    "direction": "out",
                    "relation": rel,
                    "target_id": tgt,
                    "target_label": tgt_label,
                    "timestamp": ts,
                })

        # 入边：source → node (如 source changed_by node)
        for src, rel in self.reverse_adj.get(node_id, []):
            if rel in TIME_RELS:
                src_node = self.nodes.get(src, {})
                src_label = src_node.get("meta", {}).get("path", src) if isinstance(src_node.get("meta"), dict) else src
                ts = src_node.get("meta", {}).get("timestamp", "") if isinstance(src_node.get("meta"), dict) else ""
                events.append({
                    "direction": "in",
                    "relation": rel,
                    "source_id": src,
                    "source_label": src_label,
                    "timestamp": ts,
                })

        # 按时间戳排序（有时间戳的在前，无时间戳的保持原顺序）
        events.sort(key=lambda e: e.get("timestamp", "") or "9999")

        return {
            "node": node_label,
            "node_id": node_id,
            "event_count": len(events),
            "events": events,
        }

    def orphan_cleanup(self, *, safe: bool = True, node_type_filter: str = "") -> Dict:
        """孤立节点安全清理（STATE-1: Butler Agent 理念轻量化）。

        Args:
            safe: True=仅报告不修改（默认），False=执行删除（仅骨架层）
            node_type_filter: 限制清理特定节点类型（如 "code_symbol"）
        """
        orphan_result = self.find_orphans()
        orphans = orphan_result.get("orphans", [])

        if node_type_filter:
            orphans = [o for o in orphans if o.get("type") == node_type_filter]

        # 分类统计
        type_counts: Dict[str, int] = defaultdict(int)
        for o in orphans:
            type_counts[o.get("type", "unknown")] += 1

        # 过滤有治理边的节点
        GOVERNANCE_RELS = frozenset({"penalizes_drift", "guards_identity", "routes_action"})
        safe_to_clean = []
        protected = []
        for o in orphans:
            nid = o.get("id", "")
            has_gov_edge = False
            for tgt, rel in self.adj.get(nid, []):
                if rel in GOVERNANCE_RELS:
                    has_gov_edge = True
                    break
            if not has_gov_edge:
                for src, rel in self.reverse_adj.get(nid, []):
                    if rel in GOVERNANCE_RELS:
                        has_gov_edge = True
                        break
            if has_gov_edge:
                protected.append(o)
            else:
                safe_to_clean.append(o)

        result = {
            "mode": "safe" if safe else "execute",
            "total_nodes": orphan_result.get("total_nodes", 0),
            "orphan_count": len(orphans),
            "type_counts": dict(type_counts),
            "safe_to_clean_count": len(safe_to_clean),
            "protected_count": len(protected),
            "safe_to_clean": safe_to_clean[:20],
            "protected": protected[:10],
        }

        if not safe and safe_to_clean:
            # 执行清理（仅骨架层 JSON 文件）
            # F-02: 写入前自动备份 + 原子操作
            skel_path = PROJECT_ROOT / "data" / "kg_skeleton.json"
            if skel_path.exists():
                try:
                    with open(skel_path, "r", encoding="utf-8") as f:
                        skel_data = json.load(f)

                    # F-02: 自动备份
                    bak_path = skel_path.with_suffix(".json.bak")
                    with open(bak_path, "w", encoding="utf-8") as f:
                        json.dump(skel_data, f, ensure_ascii=False, indent=2)

                    clean_ids = {o["id"] for o in safe_to_clean}
                    skeleton_ids = {n.get("id") for n in skel_data.get("nodes", [])}
                    actually_removed = clean_ids & skeleton_ids  # F-01: 实际交集
                    original_count = len(skel_data.get("nodes", []))

                    # 原子操作：先计算新 nodes 和 edges，再一次性写回
                    new_nodes = [
                        n for n in skel_data.get("nodes", [])
                        if n.get("id") not in clean_ids
                    ]
                    new_edges = [
                        e for e in skel_data.get("edges", [])
                        if e.get("source") not in clean_ids and e.get("target") not in clean_ids
                    ]
                    skel_data["nodes"] = new_nodes
                    skel_data["edges"] = new_edges
                    with open(skel_path, "w", encoding="utf-8") as f:
                        json.dump(skel_data, f, ensure_ascii=False, indent=2)
                    result["cleaned_count"] = len(actually_removed)
                    result["skeleton_nodes_before"] = original_count
                    result["skeleton_nodes_after"] = len(new_nodes)
                    result["backup_path"] = str(bak_path)
                    # F-02: 审计日志
                    audit_path = PROJECT_ROOT / "data" / "kg_cleanup_audit.jsonl"
                    try:
                        import datetime
                        with open(audit_path, "a", encoding="utf-8") as af:
                            af.write(json.dumps({
                                "timestamp": datetime.datetime.now().isoformat(),
                                "removed_count": len(actually_removed),
                                "removed_ids": sorted(actually_removed),
                                "skeleton_before": original_count,
                                "skeleton_after": len(new_nodes),
                            }, ensure_ascii=False) + "\n")
                    except OSError:
                        pass  # 审计日志写入失败不阻断主流程
                except OSError as exc:
                    result["error"] = f"骨架层写入失败: {exc}"
            else:
                result["error"] = "kg_skeleton.json 不存在，无法执行清理"

        return result

    def quality_score(self, keyword: str = "", *, min_tier: int = 0) -> Dict:
        """质量聚合评分（ANCHOR-1: shiji-kb 5-tier 轻量化）。

        基于图谱信号计算节点质量评分（1-5 分），不引入外部评估流程。

        评分维度：
          - 证据密度 (30%): documents 边数 / 5
          - 漂移惩罚 (25%): 1 - penalizes_drift 边数 / 3
          - 连通度 (20%): 总度数 / 10
          - 文档覆盖 (15%): 是否有 documents/documented_by 边
          - 测试覆盖 (10%): 是否有 tests/verifies 边
        """
        if keyword:
            matches = self.find_node(keyword)
            if not matches:
                return {"error": f"未找到匹配 '{keyword}' 的节点"}
            target_ids = [matches[0]]
        else:
            # F-05: PG 模式守卫 — 全图扫描在 PG 下会产生 170K+ 次 SQL
            if getattr(self, '_mode', 'memory') == 'pg' and getattr(self, '_bridge', None):
                return {"error": "--quality 全图扫描在 PG 模式下性能不可控，请指定关键词或加 --tier full 走内存模式"}
            target_ids = list(self.nodes.keys())

        scored_nodes: List[Dict] = []

        for nid in target_ids:
            node = self.nodes.get(nid, {})
            node_label = node.get("meta", {}).get("path", nid) if isinstance(node.get("meta"), dict) else nid
            node_type = node.get("type", "?")

            # 收集边信号
            out_rels = [rel for _, rel in self.adj.get(nid, [])]
            in_rels = [rel for _, rel in self.reverse_adj.get(nid, [])]
            all_rels = out_rels + in_rels

            doc_edges = sum(1 for r in all_rels if r in ("documents", "documented_by", "references_doc"))
            drift_edges = sum(1 for r in all_rels if r == "penalizes_drift")
            total_degree = len(all_rels)
            has_doc = 1.0 if doc_edges > 0 else 0.0
            has_test = 1.0 if any(r in ("tests", "verifies") for r in all_rels) else 0.0

            # 评分公式
            raw = (
                0.30 * min(doc_edges / 5.0, 1.0)
                + 0.25 * (1.0 - min(drift_edges / 3.0, 1.0))
                + 0.20 * min(total_degree / 10.0, 1.0)
                + 0.15 * has_doc
                + 0.10 * has_test
            )
            tier = max(1, min(5, round(raw * 5)))

            scored_nodes.append({
                "id": nid,
                "label": node_label,
                "type": node_type,
                "quality_tier": tier,
                "raw_score": round(raw, 3),
                "signals": {
                    "evidence_density": round(min(doc_edges / 5.0, 1.0), 2),
                    "drift_penalty": round(1.0 - min(drift_edges / 3.0, 1.0), 2),
                    "connectivity": round(min(total_degree / 10.0, 1.0), 2),
                    "doc_coverage": has_doc,
                    "test_coverage": has_test,
                    "doc_edges": doc_edges,
                    "drift_edges": drift_edges,
                    "total_degree": total_degree,
                },
            })

        # 按 tier 降序排列
        scored_nodes.sort(key=lambda n: n["quality_tier"], reverse=True)

        # 过滤 min_tier
        if min_tier > 0:
            scored_nodes = [n for n in scored_nodes if n["quality_tier"] >= min_tier]

        # 统计分布
        tier_dist: Dict[int, int] = defaultdict(int)
        for n in scored_nodes:
            tier_dist[n["quality_tier"]] += 1

        result = {
            "keyword": keyword or "(全图)",
            "total_scored": len(scored_nodes),
            "tier_distribution": {str(k): v for k, v in sorted(tier_dist.items(), reverse=True)},
            "nodes": scored_nodes if keyword else scored_nodes[:30],
        }

        if not keyword:
            result["note"] = f"全图扫描仅展示 Top 30，使用 --quality <keyword> 查看单节点详情"

        return result


# =====================================================================
#  格式化输出
# =====================================================================


def format_impact(result: Dict) -> str:
    if "error" in result:
        return result["error"]
    lines = [f"影响分析: {result['root']}"]
    lines.append(f"  直接影响: {len(result['direct_impact'])} 项")
    for n in result["direct_impact"][:15]:
        lines.append(f"    [{n['type']:10s}] {n.get('doc_id') or n.get('path', n['id'])}")
    lines.append(f"  间接影响: {len(result['indirect_impact'])} 项")
    for n in result["indirect_impact"][:10]:
        lines.append(f"    [{n['type']:10s}] {n.get('doc_id') or n.get('path', n['id'])}")
    lines.append(f"  总影响范围: {result['total_affected']} 个节点")
    return "\n".join(lines)


def format_orphans(result: Dict) -> str:
    lines = [f"孤岛检测: {result['orphan_count']}/{result['total_nodes']} 个孤立节点"]
    for n in result["orphans"][:20]:
        lines.append(f"  [{n['type']:10s}] {n.get('doc_id') or n.get('path', n['id'])}")
    if result["orphan_count"] > 20:
        lines.append(f"  ... 还有 {result['orphan_count'] - 20} 个")
    return "\n".join(lines)


def format_hotspots(result: Dict) -> str:
    lines = ["热度排名（被引用最多的节点）:"]
    for i, n in enumerate(result["top_nodes"], 1):
        lines.append(
            f"  {i:2d}. [{n['type']:10s}] {n.get('doc_id') or n.get('path', n['id']):45s} | degree={n['degree']} (in={n['in']}, out={n['out']})"
        )
    return "\n".join(lines)


def format_coupling(result: Dict) -> str:
    lines = [f"跨模块耦合: {result['cross_module_edges']}/{result['total_edges']} 条边跨模块"]
    for c in result["coupling_pairs"]:
        lines.append(f"  {c['pair']:40s} | {c['edge_count']} 条边")
    return "\n".join(lines)


def format_path(result: Dict) -> str:
    if result.get("path") is None:
        return result.get("message", "路径不可达")
    lines = [f"路径: {result['from']} -> {result['to']} ({result['hops']} 跳)"]
    for i, n in enumerate(result["path"]):
        arrow = "  " if i == 0 else "  -> "
        lines.append(f"{arrow}[{n['type']:10s}] {n.get('doc_id') or n.get('path', n['id'])}")
    return "\n".join(lines)


def format_blast(result: Dict) -> str:
    if "error" in result:
        return result["error"]
    arrow = "↓" if result["direction"] == "downstream" else ("↑" if result["direction"] == "upstream" else "↕")
    lines = [
        f"爆炸半径 {arrow}  root={result['root']}",
        f"  方向: {result['direction']}  |  深度: {result['max_depth']}  |  总影响: {result['total_affected']}",
    ]
    for layer in result["by_depth"]:
        lines.append(f"\n  ── depth {layer['depth']} ({layer['count']} 节点) ──")
        for n in layer["nodes"][:20]:
            dim_tag = f"  [{n['dimension']}]" if n.get("dimension") else ""
            label = n.get("doc_id") or n.get("path") or n["id"]
            lines.append(f"    {n['type']:10s} {label}{dim_tag}")
        if layer["count"] > 20:
            lines.append(f"    ... 还有 {layer['count'] - 20} 个")

    if result.get("dimension_summary"):
        lines.append("\n  维度汇总:")
        for dim, cnt in sorted(result["dimension_summary"].items(), key=lambda x: -x[1]):
            lines.append(f"    {dim}: {cnt}")
    return "\n".join(lines)


def format_node(result: Dict) -> str:
    """格式化节点详情输出。"""
    node = result.get("node", {})
    lines = [
        f"节点详情: {node.get('id', '?')}",
        f"  类型: {node.get('type', 'unknown')}",
        f"  路径: {node.get('path', '')}",
        f"  文档ID: {node.get('doc_id', '')}",
        f"  模块: {node.get('module', '')}",
    ]
    incoming = result.get("incoming", [])
    if incoming:
        lines.append(f"\n  入边 ({len(incoming)} 条):")
        for i, e in enumerate(incoming[:15], 1):
            src = e.get("source", "?")
            rel = e.get("relation", "?")
            lines.append(f"    {i:2d}. [{rel}] <- {src}")
        if len(incoming) > 15:
            lines.append(f"    ... 还有 {len(incoming) - 15} 条")
    outgoing = result.get("outgoing", [])
    if outgoing:
        lines.append(f"\n  出边 ({len(outgoing)} 条):")
        for i, e in enumerate(outgoing[:15], 1):
            tgt = e.get("target", "?")
            rel = e.get("relation", "?")
            lines.append(f"    {i:2d}. [{rel}] -> {tgt}")
        if len(outgoing) > 15:
            lines.append(f"    ... 还有 {len(outgoing) - 15} 条")
    return "\n".join(lines)


def format_stats(result: Dict) -> str:
    lines = [
        f"图谱统计:",
        f"  节点: {result['total_nodes']}  |  边: {result['total_edges']}",
        f"  节点类型: {json.dumps(result['node_types'], ensure_ascii=False)}",
        f"  边关系:   {json.dumps(result['edge_relations'], ensure_ascii=False)}",
    ]
    cost = result.get("cost_estimate")
    if cost:
        lines.append(f"  成本叙事: 全量扫描≈{cost['est_full_scan_tokens']:,} tok | 单次图谱查询≈{cost['avg_query_tokens']:,} tok | 节省≈{cost['saving_pct']}%")
    return "\n".join(lines)


def format_mode(result: Dict) -> str:
    if result.get("error"):
        return str(result.get("error"))
    lines = [
        f"mode={result.get('mode')}",
        f"why={result.get('why')}",
        f"confidence={result.get('confidence')}",
        f"711_dim={','.join(result.get('711_dim') or [])}",
    ]
    limits = result.get("limits") or []
    if limits:
        lines.append("limits:")
        lines.extend([f"  - {item}" for item in limits])
    payload = result.get("result") or {}
    lines.append("result:")
    lines.append(json.dumps(payload, ensure_ascii=False, indent=2))
    return "\n".join(lines)


def stream_search_nodes(
    keyword: str = "",
    page: int = 1,
    limit: int = 20,
    *,
    lifecycle_filter: str = "",
    status_filter: str = "",
    node_type_filter: str = "",
    json_mode: bool = False,
) -> dict:
    """Phase 5 全量治理升级: 冷节点流式分页查询。

    使用 ijson 流式扫描 knowledge_graph.json (~600MB)，不加载全量到内存。
    支持关键词/生命周期/711状态/节点类型过滤，分页返回。

    Args:
        keyword: 匹配节点 id/label/path 的关键词（大小写不敏感）
        page: 页码 (1-based)
        limit: 每页条数 (默认20)
        lifecycle_filter: 生命周期阶段过滤 (如 'active', 'deprecated')
        status_filter: 711 状态过滤 (如 'pass', 'missing')
        node_type_filter: 节点类型过滤 (如 'module', 'doc', 'code_unit')
        json_mode: 是否返回 JSON 友好格式

    Returns:
        {page, limit, total_matches, nodes: [...], filters_applied: {...}}
    """
    import ijson

    full_path = PROJECT_ROOT / "data" / "knowledge_graph.json"
    if not full_path.exists():
        return {"error": "knowledge_graph.json 不存在，请先运行 build_all_indexes.py"}

    kw_lower = keyword.lower().strip() if keyword else ""
    lifecycle_lower = lifecycle_filter.lower().strip() if lifecycle_filter else ""
    status_lower = status_filter.lower().strip() if status_filter else ""
    type_lower = node_type_filter.lower().strip() if node_type_filter else ""

    matches: list[dict] = []
    total_scanned = 0

    # ijson streaming: iterate over each node in the nodes array
    # Use ijson.items for efficient per-item streaming
    try:
        with open(full_path, "r", encoding="utf-8") as f:
            # Stream each node as a Python dict
            node_stream = ijson.items(f, "nodes.item")
            for node in node_stream:
                total_scanned += 1

                node_id = str(node.get("id", ""))
                node_type = str(node.get("type", ""))
                meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
                label = str(meta.get("title", meta.get("path", node_id)))
                lifecycle_val = str(
                    node.get("lifecycle", meta.get("lifecycle", ""))
                )
                state_711 = node.get("711_state", {})
                status_val = (
                    str(state_711.get("status", ""))
                    if isinstance(state_711, dict)
                    else str(state_711)
                )

                # Keyword filter
                if kw_lower:
                    searchable = (
                        f"{node_id} {label} "
                        f"{str(meta.get('path', ''))} "
                        f"{str(meta.get('file_path', ''))}"
                    ).lower()
                    if kw_lower not in searchable:
                        continue

                # Lifecycle filter
                if lifecycle_lower and lifecycle_lower not in lifecycle_val.lower():
                    continue

                # 711 status filter
                if status_lower and status_lower not in status_val.lower():
                    continue

                # Node type filter
                if type_lower and type_lower != node_type.lower():
                    continue

                matches.append(node)

    except Exception as e:
        return {"error": f"流式扫描失败: {e}"}

    # Slice for pagination
    total_matches = len(matches)
    start_idx = (page - 1) * limit
    end_idx = start_idx + limit
    page_items = matches[start_idx:end_idx]

    # Compose output nodes (compact)
    out_nodes = []
    for node in page_items:
        meta = node.get("meta", {}) if isinstance(node.get("meta"), dict) else {}
        compact = {
            "id": str(node.get("id", "")),
            "type": str(node.get("type", "unknown")),
            "label": str(
                meta.get("title", meta.get("path", str(node.get("id", ""))))
            ),
            "path": str(
                meta.get("path", meta.get("file_path", ""))
            ),
            "lifecycle": str(
                node.get("lifecycle", meta.get("lifecycle", ""))
            ),
        }
        # Add governance fields if present
        state_711 = node.get("711_state")
        if isinstance(state_711, dict):
            compact["711_state"] = {
                k: state_711.get(k)
                for k in ("status", "score", "checks_passed", "checks_total")
                if k in state_711
            }
        gates = node.get("trust_gates") or node.get("three_iron_gates")
        if isinstance(gates, dict):
            compact["trust_gates"] = {
                k: gates.get(k) for k in ("可追溯", "可验证", "可问责") if k in gates
            }
        owner = node.get("owner", meta.get("owner"))
        if owner:
            compact["owner"] = str(owner)
        out_nodes.append(compact)

    return {
        "page": page,
        "limit": limit,
        "total_matches": total_matches,
        "total_scanned": total_scanned,
        "nodes": out_nodes,
        "filters_applied": {
            "keyword": keyword or None,
            "lifecycle": lifecycle_filter or None,
            "711_status": status_filter or None,
            "node_type": node_type_filter or None,
        },
    }


def format_stream_search(result: dict) -> str:
    if result.get("error"):
        return f"[ERROR] {result['error']}"
    lines = [
        f"冷节点流式查询结果:",
        f"  第 {result['page']} 页 / 每页 {result['limit']} 条",
        f"  匹配: {result['total_matches']} 节点 (扫描 {result['total_scanned']} 节点)",
        f"  过滤条件: {json.dumps(result.get('filters_applied', {}), ensure_ascii=False)}",
        "",
    ]
    for i, node in enumerate(result.get("nodes", []), 1):
        lines.append(f"  {i}. [{node['type']}] {node['label'][:80]}")
        lines.append(f"     id={node['id']}  lifecycle={node.get('lifecycle','?')}")
        state = node.get("711_state")
        if state:
            lines.append(f"     711={state}")
        gates = node.get("trust_gates")
        if gates:
            lines.append(f"     gates={gates}")
    if not result.get("nodes"):
        lines.append("  (无结果)")
    return "\n".join(lines)


# ── 四项吸收能力格式化（shiji-kb 6D 对标） ──


def format_journey(result: Dict) -> str:
    if "error" in result:
        return result["error"]
    lines = result.get("tree", [])
    lines.append("")
    lines.append(f"统计: 访问 {result['total_visited']} 节点, "
                 f"最大深度 {result['depth']}, "
                 f"每层最多 {result['max_per_level']} 个")
    if result.get("omitted_edges", 0) > 0:
        lines.append(f"省略: {result['omitted_edges']} 条边（超过每层上限）")
    return "\n".join(lines)


def format_timeline(result: Dict) -> str:
    if "error" in result:
        return result["error"]
    lines = [f"时间线: {result['node']}"]
    lines.append(f"  节点ID: {result['node_id']}")
    lines.append(f"  事件数: {result['event_count']}")
    lines.append("")

    REL_LABELS = {
        "changed_by": "变更影响",
        "deprecated_by": "被替代",
        "activated_by": "被激活",
        "supersedes": "替代",
        "evolves_from": "演化自",
        "created_by": "创建",
    }

    if not result.get("events"):
        lines.append("  (无时间线事件)")
        return "\n".join(lines)

    for i, evt in enumerate(result["events"]):
        rel = evt["relation"]
        rel_label = REL_LABELS.get(rel, rel)
        ts = evt.get("timestamp", "")
        ts_display = ts if ts else "无时间戳"
        direction = "→" if evt["direction"] == "out" else "←"

        if evt["direction"] == "out":
            target = evt.get("target_label", evt.get("target_id", "?"))
            lines.append(f"  {direction} [{rel}] {rel_label}: {target}  ({ts_display})")
        else:
            source = evt.get("source_label", evt.get("source_id", "?"))
            lines.append(f"  {direction} [{rel}] {rel_label}: {source}  ({ts_display})")

    return "\n".join(lines)


def format_orphan_cleanup(result: Dict) -> str:
    if "error" in result:
        return f"[ERROR] {result['error']}"

    mode = result.get("mode", "safe")
    mode_label = "SAFE 模式（不修改图谱）" if mode == "safe" else "执行模式（已清理）"

    lines = [
        f"孤立节点清理报告（{mode_label}）",
        "─" * 40,
        f"图谱总节点: {result['total_nodes']}",
        f"孤立节点数: {result['orphan_count']}",
    ]

    type_counts = result.get("type_counts", {})
    if type_counts:
        lines.append("  按类型分布:")
        for t, c in sorted(type_counts.items(), key=lambda x: -x[1]):
            lines.append(f"    {t}: {c} 个")

    lines.append(f"可安全清理: {result['safe_to_clean_count']} 个")
    lines.append(f"受治理保护: {result['protected_count']} 个（有治理边的孤立节点）")

    if mode == "safe" and result.get("safe_to_clean"):
        lines.append("")
        lines.append("前 10 个可清理节点:")
        for o in result["safe_to_clean"][:10]:
            lines.append(f"  [{o.get('type', '?')}] {o.get('label', o.get('id', '?'))}")
        lines.append("")
        lines.append("执行清理请传: --orphan-cleanup --no-safe")
    elif mode == "execute":
        if "cleaned_count" in result:
            lines.append("")
            lines.append(f"已清理: {result['cleaned_count']} 个节点")
            lines.append(f"骨架层节点: {result.get('skeleton_nodes_before', '?')} → {result.get('skeleton_nodes_after', '?')}")

    if result.get("protected"):
        lines.append("")
        lines.append(f"受保护节点（前 {min(5, len(result['protected']))} 个）:")
        for o in result["protected"][:5]:
            lines.append(f"  [{o.get('type', '?')}] {o.get('label', o.get('id', '?'))}")

    return "\n".join(lines)


def format_quality(result: Dict) -> str:
    if "error" in result:
        return result["error"]

    # F-06: 空结果明确提示
    if result.get("total_scored", 0) == 0:
        return f"质量评估: {result.get('keyword', '?')}\n  未找到可评分的节点。请检查关键词或图谱数据。"

    lines = [f"质量评估: {result['keyword']}"]
    lines.append(f"评分节点: {result['total_scored']} 个")

    dist = result.get("tier_distribution", {})
    if dist:
        dist_str = " | ".join(f"Tier{k}:{v}" for k, v in dist.items())
        lines.append(f"分布: {dist_str}")

    if result.get("note"):
        lines.append(f"注: {result['note']}")

    lines.append("")

    for node in result.get("nodes", []):
        tier = node["quality_tier"]
        tier_bar = "█" * tier + "░" * (5 - tier)
        lines.append(f"  [{tier_bar}] Tier {tier}/5  [{node['type']}] {node['label'][:60]}")

        sig = node.get("signals", {})
        lines.append(f"         raw={node['raw_score']:.3f}  "
                     f"doc={sig.get('doc_edges', 0)}  "
                     f"drift={sig.get('drift_edges', 0)}  "
                     f"degree={sig.get('total_degree', 0)}  "
                     f"test={'✓' if sig.get('test_coverage') else '✗'}")

    return "\n".join(lines)


# =====================================================================
#  Main
# =====================================================================


def main():
    # ── L2: --tier 分阶加载 + --full 向后兼容 (§4) ──
    tier = "auto"  # 默认 auto (§4 向后兼容)
    original_tier = tier
    if "--full" in sys.argv:
        tier = "full"  # 向后兼容标志
        original_tier = "full"
    if "--tier" in sys.argv:
        ti = sys.argv.index("--tier")
        tier = sys.argv[ti + 1] if ti + 1 < len(sys.argv) and not sys.argv[ti + 1].startswith("--") else "full"
        original_tier = tier

    # ── ADR-0211: 双模式选择 ──
    # --tier/--full 强制走 JSON 文件加载（内存模式）
    force_memory = "--mode-memory" in sys.argv or "--tier" in sys.argv or "--full" in sys.argv
    use_pg = not force_memory
    if use_pg:
        # 探测 PG 是否可用且有数据
        try:
            from database.bridges.kg_bridge import get_kg_bridge
            _pg_bridge = get_kg_bridge()
            if not _pg_bridge.has_data():
                use_pg = False
        except Exception:
            use_pg = False

    engine_mode = "pg" if use_pg else "memory"

    data = load_graph(tier=tier) if not use_pg else {"nodes": [], "edges": []}
    if not data and not use_pg:
        sys.exit(1)

    # ── L5: auto tier 空结果自动升阶 ──
    _is_small_dataset = len(data.get("nodes", [])) < 200 if data else True
    _user_explicit_tier = original_tier in ("skeleton", "lite", "full") or "--tier" in sys.argv or "--full" in sys.argv
    _needs_escalation = _is_small_dataset and not _user_explicit_tier and not use_pg

    engine = get_tracked_engine(GraphEngine(data, tier=original_tier, mode=engine_mode))
    json_mode = "--json" in sys.argv
    # ── L1: --verbose 控制节点摘要详细度（默认compact） ──
    verbose_mode = "--verbose" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]

    if "--mode" in sys.argv:
        idx = sys.argv.index("--mode")
        mode = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        query = ""
        if "--query" in sys.argv:
            qi = sys.argv.index("--query")
            query = sys.argv[qi + 1] if qi + 1 < len(sys.argv) else ""
        depth = 2
        if "--depth" in sys.argv:
            di = sys.argv.index("--depth")
            try:
                depth = int(sys.argv[di + 1])
            except (IndexError, ValueError):
                depth = 2
        lens_id = ""
        if "--lens" in sys.argv:
            li = sys.argv.index("--lens")
            lens_id = sys.argv[li + 1] if li + 1 < len(sys.argv) and not sys.argv[li + 1].startswith("--") else ""
        result = engine.query_mode(mode, keyword=query, depth=depth, lens_id=lens_id)

        # L5 auto tier escalation: governance/status/approval 在骨架层 (72节点) 扫描覆盖不足
        # → 自动升阶到 full 获取全量 85002 节点治理数据
        if _needs_escalation and mode in ("governance", "status", "approval"):
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 层阶 {mode} 模式仅扫描 {len(data.get('nodes', []))} 节点"
                      f" → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    e2 = GraphEngine(d2, tier=tier_step)
                    r2 = e2.query_mode(mode, keyword=query, depth=depth, lens_id=lens_id)
                    if "error" not in r2:
                        result = r2
                        break
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_mode(result))

    elif "--blast" in sys.argv or "--blast-up" in sys.argv:
        is_up = "--blast-up" in sys.argv
        flag = "--blast-up" if is_up else "--blast"
        idx = sys.argv.index(flag)
        kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--") else ""
        if not kw:
            print(f"用法: {flag} <文件名/文档ID/关键词> [--depth N] [--symbol-level]")
            sys.exit(1)
        depth = 3
        if "--depth" in sys.argv:
            di = sys.argv.index("--depth")
            try:
                depth = int(sys.argv[di + 1])
            except (IndexError, ValueError):
                pass
        symbol_level = "--symbol-level" in sys.argv
        direction = "upstream" if is_up else "downstream"
        result = engine.blast_radius(kw, direction=direction, max_depth=depth, symbol_level=symbol_level)

        # L5 auto tier escalation
        if _needs_escalation and "error" in result:
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 无结果 → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    e2 = GraphEngine(d2)
                    r2 = e2.blast_radius(kw, direction=direction, max_depth=depth, symbol_level=symbol_level)
                    if "error" not in r2:
                        result = r2
                        break

        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_blast(result))

    elif "--impact" in sys.argv:
        idx = sys.argv.index("--impact")
        kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        if not kw or kw.startswith("--"):
            print("用法: --impact <文件名/文档ID/关键词> [--symbol-level]")
            sys.exit(1)
        symbol_level = "--symbol-level" in sys.argv
        result = engine.impact_analysis(kw, symbol_level=symbol_level)

        # L5 auto tier escalation
        if _needs_escalation and "error" in result:
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 无结果 → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    e2 = GraphEngine(d2)
                    r2 = e2.impact_analysis(kw, symbol_level=symbol_level)
                    if "error" not in r2:
                        result = r2
                        break

        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_impact(result))

    elif "--orphans" in sys.argv:
        result = engine.find_orphans()
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_orphans(result))

    elif "--hotspots" in sys.argv:
        result = engine.hotspots()
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_hotspots(result))

    elif "--coupling" in sys.argv:
        result = engine.cross_module_coupling()
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_coupling(result))

    elif "--path" in sys.argv:
        idx = sys.argv.index("--path")
        from_kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        to_kw = sys.argv[idx + 2] if idx + 2 < len(sys.argv) else ""
        if not from_kw or not to_kw or from_kw.startswith("--"):
            print("用法: --path <起点> <终点>")
            sys.exit(1)
        result = engine.find_path(from_kw, to_kw)
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_path(result))

    elif "--node" in sys.argv:
        idx = sys.argv.index("--node")
        kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        if not kw or kw.startswith("--"):
            print("用法: --node <节点ID/文件名/关键词>")
            sys.exit(1)
        matches = engine.find_node(kw)

        # L5 auto tier escalation
        _current_engine = engine
        if not matches and _needs_escalation:
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 无结果 → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    _current_engine = GraphEngine(d2)
                    matches = _current_engine.find_node(kw)
                    if matches:
                        break

        if not matches:
            print(f"未找到匹配 '{kw}' 的节点")
            sys.exit(1)
        nid = matches[0]
        result = {
            "node": _current_engine._node_summary(nid, compact=not verbose_mode),
            "incoming": [
                {"source": src, "relation": rel}
                for src, rel in _current_engine.reverse_adj.get(nid, [])
            ],
            "outgoing": [
                {"target": tgt, "relation": rel}
                for tgt, rel in _current_engine.adj.get(nid, [])
            ],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_node(result))

    elif "--search-nodes" in sys.argv:
        # Phase 5: 冷节点流式分页查询 — 使用 ijson 流式扫描 full graph
        idx = sys.argv.index("--search-nodes")
        kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--") else ""
        page = 1
        limit = 20
        lifecycle_filter = ""
        status_filter = ""
        node_type_filter = ""
        if "--page" in sys.argv:
            pi = sys.argv.index("--page")
            try:
                page = int(sys.argv[pi + 1])
            except (IndexError, ValueError):
                pass
        if "--limit" in sys.argv:
            li = sys.argv.index("--limit")
            try:
                limit = int(sys.argv[li + 1])
            except (IndexError, ValueError):
                pass
        if "--filter-lifecycle" in sys.argv:
            fli = sys.argv.index("--filter-lifecycle")
            lifecycle_filter = sys.argv[fli + 1] if fli + 1 < len(sys.argv) and not sys.argv[fli + 1].startswith("--") else ""
        if "--filter-711" in sys.argv:
            fsi = sys.argv.index("--filter-711")
            status_filter = sys.argv[fsi + 1] if fsi + 1 < len(sys.argv) and not sys.argv[fsi + 1].startswith("--") else ""
        if "--filter-type" in sys.argv:
            fti = sys.argv.index("--filter-type")
            node_type_filter = sys.argv[fti + 1] if fti + 1 < len(sys.argv) and not sys.argv[fti + 1].startswith("--") else ""
        result = stream_search_nodes(
            keyword=kw,
            page=page,
            limit=limit,
            lifecycle_filter=lifecycle_filter,
            status_filter=status_filter,
            node_type_filter=node_type_filter,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_stream_search(result))

    # ── 四项吸收能力（shiji-kb 6D 对标 SSOT: KG_4_MODES_SHIJIAK_ABSORPTION_SSOT） ──

    elif "--journey" in sys.argv:
        idx = sys.argv.index("--journey")
        kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--") else ""
        if not kw:
            print("用法: --journey <code_symbol或关键词> [--depth N] [--symbol-level]")
            sys.exit(1)
        depth = 3
        if "--depth" in sys.argv:
            di = sys.argv.index("--depth")
            try:
                depth = int(sys.argv[di + 1])
            except (IndexError, ValueError):
                pass
        symbol_level = "--symbol-level" in sys.argv
        result = engine.journey(kw, max_depth=depth, symbol_level=symbol_level)

        # L5 auto tier escalation
        if _needs_escalation and "error" in result:
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 无结果 → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    e2 = GraphEngine(d2, tier=tier_step)
                    result = e2.journey(kw, max_depth=depth, symbol_level=symbol_level)
                    if "error" not in result:
                        break

        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_journey(result))

    elif "--timeline" in sys.argv:
        idx = sys.argv.index("--timeline")
        kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--") else ""
        if not kw:
            print("用法: --timeline <code_symbol或关键词>")
            sys.exit(1)
        result = engine.timeline(kw)

        # L5 auto tier escalation
        if _needs_escalation and "error" in result:
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 无结果 → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    e2 = GraphEngine(d2, tier=tier_step)
                    result = e2.timeline(kw)
                    if "error" not in result:
                        break

        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_timeline(result))

    elif "--orphan-cleanup" in sys.argv:
        safe = "--no-safe" not in sys.argv
        # F-02: --no-safe 要求 --yes 二次确认
        if not safe and "--yes" not in sys.argv:
            print("错误: --no-safe 必须同时传 --yes 确认。用法: --orphan-cleanup --no-safe --yes", file=sys.stderr)
            sys.exit(1)
        node_type = ""
        if "--node-type" in sys.argv:
            nti = sys.argv.index("--node-type")
            node_type = sys.argv[nti + 1] if nti + 1 < len(sys.argv) and not sys.argv[nti + 1].startswith("--") else ""
        result = engine.orphan_cleanup(safe=safe, node_type_filter=node_type)

        # F-04: L5 auto tier escalation — 骨架层 orphan 检测失真
        if _needs_escalation and result.get("orphan_count", 0) == 0:
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 层阶 orphan_count=0 → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    e2 = GraphEngine(d2, tier=tier_step)
                    result = e2.orphan_cleanup(safe=safe, node_type_filter=node_type)
                    if result.get("orphan_count", 0) > 0:
                        break

        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_orphan_cleanup(result))

    elif "--quality" in sys.argv:
        idx = sys.argv.index("--quality")
        kw = sys.argv[idx + 1] if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--") else ""
        min_tier = 0
        if "--min-quality" in sys.argv:
            mi = sys.argv.index("--min-quality")
            try:
                min_tier = int(sys.argv[mi + 1])
            except (IndexError, ValueError):
                pass
        result = engine.quality_score(kw, min_tier=min_tier)

        # F-04: L5 auto tier escalation — 骨架层评分失真
        if _needs_escalation and "error" in result:
            for tier_step in ("lite", "full"):
                print(f"   ⚠️ {original_tier} 无结果 → 升阶到 {tier_step}...", file=sys.stderr)
                d2 = load_graph(tier=tier_step)
                if d2 and len(d2.get("nodes", [])) >= 200:
                    e2 = GraphEngine(d2, tier=tier_step)
                    result = e2.quality_score(kw, min_tier=min_tier)
                    if "error" not in result:
                        break

        # F-06: 空结果明确提示
        if result.get("total_scored", 0) == 0 and "error" not in result:
            result["note"] = "未找到可评分的节点"

        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_quality(result))

    elif "--stats" in sys.argv:
        result = engine.stats()
        print(json.dumps(result, ensure_ascii=False, indent=2) if json_mode else format_stats(result))

    else:
        print(__doc__)
        print("\n当前图谱统计:")
        result = engine.stats()
        print(format_stats(result))


if __name__ == "__main__":
    main()
