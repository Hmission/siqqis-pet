# D-FORMAT:v1
"""
KG PostgreSQL 桥接层 (ADR-0211)

将 1.8GB 单体 knowledge_graph.json 分片存入 PostgreSQL，实现按需查询。
表结构见 database/migrations/versions/20260614_kg_tables.sql。

使用方式（模块级单例）:
    from database.bridges.kg_bridge import get_kg_bridge
    bridge = get_kg_bridge()
    nodes = bridge.get_nodes_by_ids(["doc_1", "doc_2"])

桥接模式：所有方法在 PG 模式下走 _get_conn() 连接池，返回后 close() 归还。
非 PG 模式（JSON fallback）抛异常由调用方降级。
"""

from __future__ import annotations

import json
import logging
import time
from functools import wraps
from typing import Any, Dict, List, Optional, Set, Tuple

from database.bridges.common import _get_conn, _is_db, _is_pg

logger = logging.getLogger(__name__)

# ── ADR-0212 B4: 重试装饰器 ──

_RETRYABLE_ERRORS = ("OperationalError", "InterfaceError")


def _with_retry(max_retries: int = 2, base_delay: float = 0.5):
    """连接异常自动重试装饰器（指数退避）。

    仅重试 psycopg2.OperationalError / InterfaceError（连接断开、超时）。
    不重试 ProgrammingError（SQL 语法）或 IntegrityError（唯一约束）。
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(max_retries + 1):
                try:
                    return fn(*args, **kwargs)
                except Exception as exc:
                    exc_type = type(exc).__name__
                    if exc_type not in _RETRYABLE_ERRORS or attempt >= max_retries:
                        raise
                    delay = base_delay * (2 ** attempt)
                    logger.warning(
                        "[kg_bridge] %s 重试 %d/%d (%.1fs): %s",
                        fn.__name__, attempt + 1, max_retries, delay, exc,
                    )
                    time.sleep(delay)
                    last_exc = exc
            raise last_exc  # type: ignore[misc]
        return wrapper
    return decorator

# ── 模块级缓存：节点索引（id → 轻量摘要），避免每次查询全表扫描 ──
_node_index_cache: Dict[str, dict] | None = None


def _parse_meta(raw: Any) -> dict:
    """安全解析 JSONB meta 字段。"""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {}
    return {}


class _KgBridge:
    """知识图谱 PostgreSQL 桥接器。

    所有查询方法返回 dict/list 结构，对齐现有 GraphEngine 消费格式。
    """

    # ── 节点查询 ──

    def get_nodes_by_ids(self, ids: List[str] | Set[str]) -> Dict[str, dict]:
        """批量获取指定 ID 的节点，返回 {id: node_dict} 映射。

        用于 BFS 展开时批量加载邻域节点。
        """
        if not ids:
            return {}
        if not _is_db():
            return {}

        id_list = list(ids)
        conn = _get_conn()
        try:
            # psycopg2 的 IN 需要手动构造占位符
            placeholders = ",".join(["%s"] * len(id_list))
            cur = conn.execute(
                f"SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes WHERE id IN ({placeholders})",
                id_list,
            )
            rows = cur.fetchall()
            result: Dict[str, dict] = {}
            for row in rows:
                result[row["id"]] = {
                    "id": row["id"],
                    "type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "lifecycle": row["lifecycle"],
                    "meta": _parse_meta(row["meta"]),
                }
            return result
        except Exception as exc:
            logger.warning("[kg_bridge] get_nodes_by_ids 失败: %s", exc)
            return {}
        finally:
            conn.close()

    def get_nodes_by_module(self, module: str) -> List[dict]:
        """按模块加载节点子集。用于模块级分片加载。"""
        if not module or not _is_db():
            return []

        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes WHERE module = %s",
                (module,),
            )
            rows = cur.fetchall()
            return [
                {
                    "id": row["id"],
                    "type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "lifecycle": row["lifecycle"],
                    "meta": _parse_meta(row["meta"]),
                }
                for row in rows
            ]
        except Exception as exc:
            logger.warning("[kg_bridge] get_nodes_by_module(%s) 失败: %s", module, exc)
            return []
        finally:
            conn.close()

    def get_nodes_by_type(self, node_type: str, limit: int = 500) -> List[dict]:
        """\u6309 node_type \u52a0\u8f7d\u8282\u70b9\u5b50\u96c6\u3002\u7528\u4e8e KG \u5b9e\u4f53\u7c7b\u578b\u8fc7\u6ee4\u3002"""
        if not node_type or not _is_db():
            return []

        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes WHERE node_type = %s LIMIT %s",
                (node_type, limit),
            )
            rows = cur.fetchall()
            return [
                {
                    "id": row["id"],
                    "node_type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "lifecycle": row["lifecycle"],
                    "meta": _parse_meta(row["meta"]),
                }
                for row in rows
            ]
        except Exception as exc:
            logger.warning("[kg_bridge] get_nodes_by_type(%s) \u5931\u8d25: %s", node_type, exc)
            return []
        finally:
            conn.close()

    def get_all_nodes(self, limit: int = 500) -> List[dict]:
        """\u52a0\u8f7d\u6240\u6709 KG \u8282\u70b9\u3002"""
        if not _is_db():
            return []

        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes LIMIT %s",
                (limit,),
            )
            rows = cur.fetchall()
            return [
                {
                    "id": row["id"],
                    "node_type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "lifecycle": row["lifecycle"],
                    "meta": _parse_meta(row["meta"]),
                }
                for row in rows
            ]
        except Exception as exc:
            logger.warning("[kg_bridge] get_all_nodes \u5931\u8d25: %s", exc)
            return []
        finally:
            conn.close()

    def subgraph_bfs(self, root_id: str, n_hop: int) -> tuple:
        """BFS \u5b50\u56fe\u67e5\u8be2\uff1a\u4ece root_id \u51fa\u53d1\uff0c\u62d3\u5c55 n_hop \u6b65\u3002

        Returns (nodes: List[dict], edges: List[dict]).
        """
        if not root_id or not _is_db():
            return [], []

        conn = _get_conn()
        try:
            # Collect nodes via BFS
            visited_nodes: dict = {}
            visited_edges: list = []
            frontier = [root_id]

            for hop in range(n_hop):
                if not frontier:
                    break
                next_frontier = []
                # Get nodes for current frontier
                placeholders = ",".join(["%s"] * len(frontier))
                cur = conn.execute(
                    f"SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes WHERE id IN ({placeholders})",
                    frontier,
                )
                for row in cur.fetchall():
                    nid = row["id"]
                    if nid not in visited_nodes:
                        visited_nodes[nid] = {
                            "id": nid,
                            "node_type": row["node_type"],
                            "label": row["label"],
                            "module": row["module"],
                            "lifecycle": row["lifecycle"],
                            "meta": _parse_meta(row["meta"]),
                        }

                # Get outgoing edges for current frontier
                cur2 = conn.execute(
                    f"SELECT source, target, relation, weight FROM kg_edges WHERE source IN ({placeholders})",
                    frontier,
                )
                for row in cur2.fetchall():
                    visited_edges.append({
                        "source": row["source"],
                        "target": row["target"],
                        "relation": row["relation"],
                        "weight": row["weight"],
                    })
                    target = row["target"]
                    if target not in visited_nodes:
                        next_frontier.append(target)

                frontier = next_frontier

            # Fetch any remaining unvisited nodes
            if frontier:
                placeholders = ",".join(["%s"] * len(frontier))
                cur3 = conn.execute(
                    f"SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes WHERE id IN ({placeholders})",
                    frontier,
                )
                for row in cur3.fetchall():
                    nid = row["id"]
                    if nid not in visited_nodes:
                        visited_nodes[nid] = {
                            "id": nid,
                            "node_type": row["node_type"],
                            "label": row["label"],
                            "module": row["module"],
                            "lifecycle": row["lifecycle"],
                            "meta": _parse_meta(row["meta"]),
                        }

            return list(visited_nodes.values()), visited_edges
        except Exception as exc:
            logger.warning("[kg_bridge] subgraph_bfs(%s, %d) \u5931\u8d25: %s", root_id, n_hop, exc)
            return [], []
        finally:
            conn.close()

    @_with_retry()
    def search_nodes(
        self, keyword: str, *, limit: int = 20, prefer_symbols: bool = False
    ) -> List[str]:
        """模糊搜索节点 ID/label/meta，返回匹配的节点 ID 列表。

        搜索范围对标内存模式 find_node()：id, label, meta.doc_id,
        meta.path, meta.title, meta.qname。
        """
        if not keyword or not _is_db():
            return []

        kw = keyword.lower()
        like_kw = f"%{kw}%"
        conn = _get_conn()
        try:
            # ILIKE 搜索 id + label + meta 四字段（对标内存模式）
            cur = conn.execute(
                """SELECT id, node_type, meta FROM kg_nodes
                   WHERE id ILIKE %s
                      OR label ILIKE %s
                      OR meta->>'doc_id' ILIKE %s
                      OR meta->>'path' ILIKE %s
                      OR meta->>'title' ILIKE %s
                      OR meta->>'qname' ILIKE %s
                   LIMIT %s""",
                (like_kw, like_kw, like_kw, like_kw, like_kw, like_kw,
                 limit * 3),
            )
            rows = cur.fetchall()

            # 精确匹配优先（id 或 meta.doc_id 完全一致）
            exact: List[str] = []
            fuzzy: List[str] = []
            for row in rows:
                nid = row["id"]
                meta = _parse_meta(row["meta"])
                if nid.lower() == kw or (meta.get("doc_id", "")).lower() == kw:
                    exact.append(nid)
                else:
                    fuzzy.append(nid)

            if prefer_symbols:
                exact.sort(key=lambda x: (0 if x.startswith("sym_") else 1, x))
                fuzzy.sort(key=lambda x: (0 if x.startswith("sym_") else 1, x))

            return (exact + fuzzy)[:limit]
        except Exception as exc:
            logger.warning("[kg_bridge] search_nodes(%s) 失败: %s", keyword, exc)
            return []
        finally:
            conn.close()

    # ── 邻接查询 ──

    def get_outgoing_edges(self, node_id: str) -> List[Tuple[str, str]]:
        """获取节点的出边 [(target, relation), ...]"""
        if not node_id or not _is_db():
            return []

        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT target, relation FROM kg_edges WHERE source = %s",
                (node_id,),
            )
            return [(row["target"], row["relation"]) for row in cur.fetchall()]
        except Exception as exc:
            logger.warning("[kg_bridge] get_outgoing_edges(%s) 失败: %s", node_id, exc)
            return []
        finally:
            conn.close()

    def get_incoming_edges(self, node_id: str) -> List[Tuple[str, str]]:
        """获取节点的入边 [(source, relation), ...]"""
        if not node_id or not _is_db():
            return []

        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT source, relation FROM kg_edges WHERE target = %s",
                (node_id,),
            )
            return [(row["source"], row["relation"]) for row in cur.fetchall()]
        except Exception as exc:
            logger.warning("[kg_bridge] get_incoming_edges(%s) 失败: %s", node_id, exc)
            return []
        finally:
            conn.close()

    def has_edges(self, node_id: str, direction: str = "out") -> bool:
        """轻量级边存在性检查（SELECT ... LIMIT 1）。

        用于惰性邻接表 __contains__，避免拉取全部边。
        direction: "out" = 出边, "in" = 入边
        """
        if not node_id or not _is_db():
            return False
        conn = _get_conn()
        try:
            if direction == "out":
                cur = conn.execute(
                    "SELECT 1 FROM kg_edges WHERE source = %s LIMIT 1",
                    (node_id,),
                )
            else:
                cur = conn.execute(
                    "SELECT 1 FROM kg_edges WHERE target = %s LIMIT 1",
                    (node_id,),
                )
            return cur.fetchone() is not None
        except Exception:
            return False
        finally:
            conn.close()

    def adjacent_key_count(self, direction: str = "out") -> int:
        """有邻接边的唯一节点数（聚合查询）。

        direction: "out" 统计有出边的 source 数，"in" 统计有入边的 target 数。
        """
        if not _is_db():
            return 0
        conn = _get_conn()
        try:
            col = "source" if direction == "out" else "target"
            cur = conn.execute(f"SELECT COUNT(DISTINCT {col}) AS cnt FROM kg_edges")
            return cur.fetchone()["cnt"]
        except Exception:
            return 0
        finally:
            conn.close()

    def adjacent_keys(self, direction: str = "out") -> list:
        """获取所有有邻接边的唯一节点 ID 列表。

        direction: "out" 返回所有 source，"in" 返回所有 target。
        注意：可能返回大量行（42K+），仅在 __iter__ 等场景使用。
        """
        if not _is_db():
            return []
        conn = _get_conn()
        try:
            col = "source" if direction == "out" else "target"
            cur = conn.execute(f"SELECT DISTINCT {col} AS node_id FROM kg_edges")
            return [row["node_id"] for row in cur.fetchall()]
        except Exception:
            return []
        finally:
            conn.close()

    def get_batch_outgoing_edges(
        self, node_ids: Set[str]
    ) -> Dict[str, List[Tuple[str, str]]]:
        """批量获取多个节点的出边，返回 {source: [(target, relation), ...]}。

        用于 BFS 同层节点批量预取，避免 N+1 查询。
        """
        if not node_ids or not _is_db():
            return {}

        id_list = list(node_ids)
        placeholders = ",".join(["%s"] * len(id_list))
        conn = _get_conn()
        try:
            cur = conn.execute(
                f"SELECT source, target, relation FROM kg_edges WHERE source IN ({placeholders})",
                id_list,
            )
            result: Dict[str, List[Tuple[str, str]]] = {}
            for row in cur.fetchall():
                src = row["source"]
                if src not in result:
                    result[src] = []
                result[src].append((row["target"], row["relation"]))
            return result
        except Exception as exc:
            logger.warning("[kg_bridge] get_batch_outgoing_edges 失败: %s", exc)
            return {}
        finally:
            conn.close()

    def get_batch_incoming_edges(
        self, node_ids: Set[str]
    ) -> Dict[str, List[Tuple[str, str]]]:
        """批量获取多个节点的入边。"""
        if not node_ids or not _is_db():
            return {}

        id_list = list(node_ids)
        if not id_list:
            return {}

        placeholders = ",".join(["%s"] * len(id_list))
        conn = _get_conn()
        try:
            cur = conn.execute(
                f"SELECT source, target, relation FROM kg_edges WHERE target IN ({placeholders})",
                id_list,
            )
            result: Dict[str, List[Tuple[str, str]]] = {}
            for row in cur.fetchall():
                tgt = row["target"]
                if tgt not in result:
                    result[tgt] = []
                result[tgt].append((row["source"], row["relation"]))
            return result
        except Exception as exc:
            logger.warning("[kg_bridge] get_batch_incoming_edges 失败: %s", exc)
            return {}
        finally:
            conn.close()

    def get_adjacency(
        self, node_ids: Set[str], *, direction: str = "both"
    ) -> Tuple[Dict[str, List[Tuple[str, str]]], Dict[str, List[Tuple[str, str]]]]:
        """批量获取多个节点的正/反向邻接。

        返回 (outgoing, incoming)，对齐 GraphEngine.adj / GraphEngine.reverse_adj 结构。
        """
        if not node_ids or not _is_db():
            return ({}, {})

        outgoing = self.get_batch_outgoing_edges(node_ids)
        incoming = self.get_batch_incoming_edges(node_ids)

        if direction == "outgoing":
            return (outgoing, {})
        elif direction == "incoming":
            return ({}, incoming)
        else:
            return (outgoing, incoming)

    # ── BFS 邻域查询 ──

    def bfs_neighbors(
        self, start_id: str, *, depth: int = 2, max_nodes: int = 500
    ) -> Tuple[Dict[str, dict], Dict[str, List[Tuple[str, str]]], Dict[str, List[Tuple[str, str]]]]:
        """BFS N 跳邻域查询。

        返回 (nodes_dict, outgoing_adj, incoming_adj) 三元组，可直接填充到 GraphEngine。
        节点数受 max_nodes 限制，防止爆炸半径过大。

        Args:
            start_id: 起始节点 ID
            depth: BFS 深度
            max_nodes: 最大节点数上限

        Returns:
            (nodes, outgoing_adj, incoming_adj)
        """
        if not start_id or not _is_db():
            return ({}, {}, {})

        from collections import deque

        # 第一层：获取起始节点
        start_nodes = self.get_nodes_by_ids([start_id])
        if not start_nodes:
            return ({}, {}, {})

        visited: Set[str] = {start_id}
        all_nodes: Dict[str, dict] = dict(start_nodes)
        outgoing: Dict[str, List[Tuple[str, str]]] = {}
        incoming: Dict[str, List[Tuple[str, str]]] = {}
        queue = deque([(start_id, 0)])

        current_layer: Set[str] = {start_id}

        for _ in range(depth):
            if not current_layer or len(visited) >= max_nodes:
                break

            # 批量获取当前层的出边
            batch_out = self.get_batch_outgoing_edges(current_layer)
            batch_in = self.get_batch_incoming_edges(current_layer)

            for src, edges in batch_out.items():
                outgoing[src] = edges
            for tgt, edges in batch_in.items():
                incoming[tgt] = edges

            # 收集下一层节点 ID
            next_layer_ids: Set[str] = set()
            for edges in batch_out.values():
                for tgt, _ in edges:
                    if tgt not in visited:
                        next_layer_ids.add(tgt)
            for edges in batch_in.values():
                for src, _ in edges:
                    if src not in visited:
                        next_layer_ids.add(src)

            # 去重 + 上限控制
            next_layer_ids -= visited
            remaining = max_nodes - len(visited)
            next_layer_ids = set(list(next_layer_ids)[:remaining])

            if not next_layer_ids:
                break

            # 批量加载下一层节点
            new_nodes = self.get_nodes_by_ids(next_layer_ids)
            all_nodes.update(new_nodes)
            visited.update(next_layer_ids)
            current_layer = next_layer_ids

            # 继续深度遍历
            new_queue = deque()
            for nid in next_layer_ids:
                new_queue.append((nid, _ + 1))
            queue = new_queue

        return (all_nodes, outgoing, incoming)

    def bfs_neighbors_directed(
        self, start_id: str, *, direction: str = "downstream", depth: int = 3, max_nodes: int = 500
    ) -> Tuple[Dict[str, dict], Dict[str, List[Tuple[str, str]]], Dict[str, List[Tuple[str, str]]]]:
        """有向 BFS N 跳邻域查询。

        direction="downstream" 只走出边，direction="upstream" 只走入边。
        """
        if not start_id or not _is_db():
            return ({}, {}, {})

        # 第一层：获取起始节点
        start_nodes = self.get_nodes_by_ids([start_id])
        if not start_nodes:
            return ({}, {}, {})

        visited: Set[str] = {start_id}
        all_nodes: Dict[str, dict] = dict(start_nodes)
        outgoing: Dict[str, List[Tuple[str, str]]] = {}
        incoming: Dict[str, List[Tuple[str, str]]] = {}
        current_layer: Set[str] = {start_id}

        for _ in range(depth):
            if not current_layer or len(visited) >= max_nodes:
                break

            if direction == "downstream":
                batch_out = self.get_batch_outgoing_edges(current_layer)
                for src, edges in batch_out.items():
                    outgoing[src] = edges

                next_layer_ids: Set[str] = set()
                for edges in batch_out.values():
                    for tgt, _ in edges:
                        if tgt not in visited:
                            next_layer_ids.add(tgt)
            else:
                batch_in = self.get_batch_incoming_edges(current_layer)
                for tgt, edges in batch_in.items():
                    incoming[tgt] = edges

                next_layer_ids = set()
                for edges in batch_in.values():
                    for src, _ in edges:
                        if src not in visited:
                            next_layer_ids.add(src)

            next_layer_ids -= visited
            remaining = max_nodes - len(visited)
            next_layer_ids = set(list(next_layer_ids)[:remaining])

            if not next_layer_ids:
                break

            new_nodes = self.get_nodes_by_ids(next_layer_ids)
            all_nodes.update(new_nodes)
            visited.update(next_layer_ids)
            current_layer = next_layer_ids

        return (all_nodes, outgoing, incoming)

    # ── 统计查询 ──

    def degree_stats(self, top_n: int = 20) -> List[dict]:
        """入度/出度排名（hotspots）。

        返回 [{id, in_degree, out_degree, total_degree, label, node_type}, ...]
        """
        if not _is_db():
            return []

        conn = _get_conn()
        try:
            cur = conn.execute(
                """
                WITH out_deg AS (
                    SELECT source AS id, COUNT(*) AS out_degree
                    FROM kg_edges GROUP BY source
                ),
                in_deg AS (
                    SELECT target AS id, COUNT(*) AS in_degree
                    FROM kg_edges GROUP BY target
                )
                SELECT
                    COALESCE(o.id, i.id) AS id,
                    COALESCE(o.out_degree, 0) AS out_degree,
                    COALESCE(i.in_degree, 0) AS in_degree,
                    COALESCE(o.out_degree, 0) + COALESCE(i.in_degree, 0) AS total_degree,
                    n.label,
                    n.node_type
                FROM out_deg o
                FULL OUTER JOIN in_deg i ON o.id = i.id
                JOIN kg_nodes n ON n.id = COALESCE(o.id, i.id)
                ORDER BY total_degree DESC
                LIMIT %s
                """,
                (top_n,),
            )
            return [
                {
                    "id": row["id"],
                    "in_degree": row["in_degree"],
                    "out_degree": row["out_degree"],
                    "total_degree": row["total_degree"],
                    "label": row["label"],
                    "node_type": row["node_type"],
                }
                for row in cur.fetchall()
            ]
        except Exception as exc:
            logger.warning("[kg_bridge] degree_stats 失败: %s", exc)
            return []
        finally:
            conn.close()

    @_with_retry()
    def cross_module_edges(self) -> dict:
        """跨模块耦合统计。

        返回 {cross_module_count, total_edges, coupling_pairs: [{pair, count}, ...]}
        """
        if not _is_db():
            return {"cross_module_count": 0, "total_edges": 0, "coupling_pairs": []}

        conn = _get_conn()
        try:
            # 获取总边数
            total_cur = conn.execute("SELECT COUNT(*) AS cnt FROM kg_edges")
            total_edges = total_cur.fetchone()["cnt"]

            # 跨模块边统计（空 module 映射为 'unknown'，与内存模式语义对齐）
            cur = conn.execute(
                """
                SELECT
                    LEAST(COALESCE(NULLIF(sn.module, ''), 'unknown'),
                          COALESCE(NULLIF(tn.module, ''), 'unknown'))
                    || ' <-> ' ||
                    GREATEST(COALESCE(NULLIF(sn.module, ''), 'unknown'),
                             COALESCE(NULLIF(tn.module, ''), 'unknown')) AS pair,
                    COUNT(*) AS edge_count
                FROM kg_edges e
                JOIN kg_nodes sn ON e.source = sn.id
                JOIN kg_nodes tn ON e.target = tn.id
                WHERE COALESCE(NULLIF(sn.module, ''), 'unknown')
                   != COALESCE(NULLIF(tn.module, ''), 'unknown')
                GROUP BY pair
                ORDER BY edge_count DESC
                LIMIT 20
                """
            )
            pairs = [
                {"pair": row["pair"], "edge_count": row["edge_count"]}
                for row in cur.fetchall()
            ]

            # 跨模块边总数
            cross_cur = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM kg_edges e
                JOIN kg_nodes sn ON e.source = sn.id
                JOIN kg_nodes tn ON e.target = tn.id
                WHERE COALESCE(NULLIF(sn.module, ''), 'unknown')
                   != COALESCE(NULLIF(tn.module, ''), 'unknown')
                """
            )
            cross_count = cross_cur.fetchone()["cnt"]

            return {
                "cross_module_count": cross_count,
                "total_edges": total_edges,
                "coupling_pairs": pairs,
            }
        except Exception as exc:
            logger.warning("[kg_bridge] cross_module_edges 失败: %s", exc)
            return {"cross_module_count": 0, "total_edges": 0, "coupling_pairs": []}
        finally:
            conn.close()

    def governance_gap_counts(self) -> dict:
        """治理缺口聚合统计 (ADR-0211 Step4)。

        直接在 SQL 层 COUNT + JSONB 条件，对齐 _node_missing_meta() 的四维缺口：
        source / owner / lifecycle / 711_checks。

        返回:
            {total_nodes, gaps_by_type: {node_type: count},
             gaps_by_missing: {source, owner, lifecycle, 711_checks},
             gap_total: 至少有一项缺失的节点总数}
        """
        if not _is_db():
            return {"total_nodes": 0, "gaps_by_type": {}, "gaps_by_missing": {}, "gap_total": 0}

        conn = _get_conn()
        try:
            # 总节点数
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM kg_nodes")
            total = cur.fetchone()["cnt"]

            # 按 node_type 统计
            cur = conn.execute(
                "SELECT node_type, COUNT(*) AS cnt FROM kg_nodes GROUP BY node_type ORDER BY cnt DESC"
            )
            by_type = {row["node_type"]: row["cnt"] for row in cur.fetchall()}

            # ── 四维缺口 SQL 统计（对齐 _node_missing_meta） ──
            # source: meta 中 source/source_path/doc_id/path 均为空
            cur = conn.execute(
                """SELECT COUNT(*) AS cnt FROM kg_nodes
                   WHERE (meta->>'source' IS NULL OR meta->>'source' = '')
                     AND (meta->>'source_path' IS NULL OR meta->>'source_path' = '')
                     AND (meta->>'doc_id' IS NULL OR meta->>'doc_id' = '')
                     AND (meta->>'path' IS NULL OR meta->>'path' = '')"""
            )
            missing_source = cur.fetchone()["cnt"]

            # owner: meta 中 owner/reviewer/confirmed_by 均为空
            cur = conn.execute(
                """SELECT COUNT(*) AS cnt FROM kg_nodes
                   WHERE (meta->>'owner' IS NULL OR meta->>'owner' = '')
                     AND (meta->>'reviewer' IS NULL OR meta->>'reviewer' = '')
                     AND (meta->>'confirmed_by' IS NULL OR meta->>'confirmed_by' = '')"""
            )
            missing_owner = cur.fetchone()["cnt"]

            # lifecycle: 顶层 lifecycle 列 + meta 内 lifecycle 均为空
            cur = conn.execute(
                """SELECT COUNT(*) AS cnt FROM kg_nodes
                   WHERE (lifecycle IS NULL OR lifecycle = '')
                     AND (meta->>'lifecycle' IS NULL OR meta->>'lifecycle' = '')"""
            )
            missing_lifecycle = cur.fetchone()["cnt"]

            # 711_checks: meta 中无 711_checks 键
            cur = conn.execute(
                "SELECT COUNT(*) AS cnt FROM kg_nodes WHERE meta->'711_checks' IS NULL"
            )
            missing_711 = cur.fetchone()["cnt"]

            # 至少有一项缺失的节点总数（DISTINCT 去重）
            cur = conn.execute(
                """SELECT COUNT(*) AS cnt FROM kg_nodes WHERE (
                       ((meta->>'source' IS NULL OR meta->>'source' = '')
                        AND (meta->>'source_path' IS NULL OR meta->>'source_path' = '')
                        AND (meta->>'doc_id' IS NULL OR meta->>'doc_id' = '')
                        AND (meta->>'path' IS NULL OR meta->>'path' = ''))
                    OR ((meta->>'owner' IS NULL OR meta->>'owner' = '')
                        AND (meta->>'reviewer' IS NULL OR meta->>'reviewer' = '')
                        AND (meta->>'confirmed_by' IS NULL OR meta->>'confirmed_by' = ''))
                    OR ((lifecycle IS NULL OR lifecycle = '')
                        AND (meta->>'lifecycle' IS NULL OR meta->>'lifecycle' = ''))
                    OR (meta->'711_checks' IS NULL)
                )"""
            )
            gap_total = cur.fetchone()["cnt"]

            return {
                "total_nodes": total,
                "gaps_by_type": by_type,
                "gaps_by_missing": {
                    "source": missing_source,
                    "owner": missing_owner,
                    "lifecycle": missing_lifecycle,
                    "711_checks": missing_711,
                },
                "gap_total": gap_total,
            }
        except Exception as exc:
            logger.warning("[kg_bridge] governance_gap_counts 失败: %s", exc)
            return {"total_nodes": 0, "gaps_by_type": {}, "gaps_by_missing": {}, "gap_total": 0}
        finally:
            conn.close()

    def sample_gap_nodes(self, limit: int = 200) -> List[dict]:
        """采样治理缺口节点 (ADR-0211 Step4)。

        返回有缺失的节点数据（对齐 _node_missing_meta 四维缺口检查），
        用于构建治理 backlog 队列项。

        返回格式与 load_full_graph() 中节点格式一致：
          {id, type, label, module, lifecycle, meta}
        """
        if not _is_db() or limit <= 0:
            return []

        conn = _get_conn()
        try:
            cur = conn.execute(
                """SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes WHERE (
                       ((meta->>'source' IS NULL OR meta->>'source' = '')
                        AND (meta->>'source_path' IS NULL OR meta->>'source_path' = '')
                        AND (meta->>'doc_id' IS NULL OR meta->>'doc_id' = '')
                        AND (meta->>'path' IS NULL OR meta->>'path' = ''))
                    OR ((meta->>'owner' IS NULL OR meta->>'owner' = '')
                        AND (meta->>'reviewer' IS NULL OR meta->>'reviewer' = '')
                        AND (meta->>'confirmed_by' IS NULL OR meta->>'confirmed_by' = ''))
                    OR ((lifecycle IS NULL OR lifecycle = '')
                        AND (meta->>'lifecycle' IS NULL OR meta->>'lifecycle' = ''))
                    OR (meta->'711_checks' IS NULL)
                ) LIMIT %s""",
                (limit,),
            )
            return [
                {
                    "id": row["id"],
                    "type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "lifecycle": row["lifecycle"],
                    "meta": _parse_meta(row["meta"]),
                }
                for row in cur.fetchall()
            ]
        except Exception as exc:
            logger.warning("[kg_bridge] sample_gap_nodes 失败: %s", exc)
            return []
        finally:
            conn.close()

    def node_count(self) -> int:
        """获取节点总数。"""
        if not _is_db():
            return 0
        conn = _get_conn()
        try:
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM kg_nodes")
            return cur.fetchone()["cnt"]
        except Exception:
            return 0
        finally:
            conn.close()

    def edge_count(self) -> int:
        """获取边总数。"""
        if not _is_db():
            return 0
        conn = _get_conn()
        try:
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM kg_edges")
            return cur.fetchone()["cnt"]
        except Exception:
            return 0
        finally:
            conn.close()

    # ── 全量加载（兼容回退） ──

    @_with_retry()
    def load_edges_for_nodes(self, node_ids: list[str]) -> list[dict]:
        """按需加载指定节点集的关系边（ADR-0211 Step5 补完）。

        查询 source 或 target 在给定节点集中的所有边。
        返回标准边格式: [{"source", "target", "relation", "weight"}, ...]
        """
        if not node_ids or not _is_db():
            return []

        id_list = list(set(node_ids))
        if not id_list:
            return []

        # 分批查询，每批 500 个，防 SQL IN 子句过大
        _BATCH = 500
        all_edges: list[dict] = []
        conn = _get_conn()
        try:
            for i in range(0, len(id_list), _BATCH):
                batch = id_list[i:i + _BATCH]
                placeholders = ",".join(["%s"] * len(batch))
                cur = conn.execute(
                    f"SELECT source, target, relation, weight FROM kg_edges "
                    f"WHERE source IN ({placeholders}) OR target IN ({placeholders})",
                    batch + batch,
                )
                for row in cur.fetchall():
                    all_edges.append({
                        "source": row["source"],
                        "target": row["target"],
                        "relation": row["relation"],
                        "weight": row["weight"],
                    })
            return all_edges
        except Exception as exc:
            logger.warning("[kg_bridge] load_edges_for_nodes(%d nodes) 失败: %s", len(id_list), exc)
            return []
        finally:
            conn.close()

    @_with_retry()
    def load_nodes_only(self) -> Dict[str, Any]:
        """仅加载节点（不加载边），供 PG 按需模式初始化使用。

        返回 {"nodes": [...]} 格式，边由 _LazyAdjacency 按需查询。
        """
        if not _is_db():
            return {"nodes": []}

        conn = _get_conn()
        try:
            nodes_cur = conn.execute(
                "SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes"
            )
            nodes = [
                {
                    "id": row["id"],
                    "type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "lifecycle": row["lifecycle"],
                    "meta": _parse_meta(row["meta"]),
                }
                for row in nodes_cur.fetchall()
            ]
            return {"nodes": nodes}
        except Exception as exc:
            logger.warning("[kg_bridge] load_nodes_only 失败: %s", exc)
            return {"nodes": []}
        finally:
            conn.close()

    def load_full_graph(self) -> Dict[str, Any]:
        """全量加载为 {"nodes": [...], "edges": [...]} 格式。

        仅在需要全量图的场景使用（数据导出、完整遍历）。
        常规查询请使用按需方法。
        """
        if not _is_db():
            return {"nodes": [], "edges": []}

        conn = _get_conn()
        try:
            nodes_cur = conn.execute(
                "SELECT id, node_type, label, module, lifecycle, meta FROM kg_nodes"
            )
            nodes = [
                {
                    "id": row["id"],
                    "type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "lifecycle": row["lifecycle"],
                    "meta": _parse_meta(row["meta"]),
                }
                for row in nodes_cur.fetchall()
            ]

            edges_cur = conn.execute(
                "SELECT source, target, relation, weight FROM kg_edges"
            )
            edges = [
                {
                    "source": row["source"],
                    "target": row["target"],
                    "relation": row["relation"],
                    "type": row["relation"],   # 兼容旧版 "type" 字段
                    "weight": row["weight"],
                }
                for row in edges_cur.fetchall()
            ]

            return {"nodes": nodes, "edges": edges}
        except Exception as exc:
            logger.warning("[kg_bridge] load_full_graph 失败: %s", exc)
            return {"nodes": [], "edges": []}
        finally:
            conn.close()

    # ── 数据导入（从 JSON 批量写入 PG） ──

    def truncate_tables(self) -> None:
        """清空 KG 表（导入前使用）。"""
        if not _is_db():
            return
        conn = _get_conn()
        try:
            conn.execute("TRUNCATE kg_nodes, kg_edges, kg_modules RESTART IDENTITY CASCADE")
            conn.commit()
        except Exception as exc:
            logger.error("[kg_bridge] truncate_tables 失败: %s", exc)
            conn.rollback()
            raise
        finally:
            conn.close()

    def insert_nodes_batch(self, nodes: List[dict]) -> int:
        """批量插入节点。返回插入行数。"""
        if not nodes or not _is_db():
            return 0

        conn = _get_conn()
        try:
            from psycopg2.extras import execute_batch

            cur = conn.cursor()
            execute_batch(
                cur,
                """
                INSERT INTO kg_nodes (id, node_type, label, module, lifecycle, meta)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    node_type = EXCLUDED.node_type,
                    label = EXCLUDED.label,
                    module = EXCLUDED.module,
                    lifecycle = EXCLUDED.lifecycle,
                    meta = EXCLUDED.meta
                """,
                [
                    (
                        n["id"],
                        n.get("type", ""),
                        n.get("label", ""),
                        (n.get("meta", {}) or {}).get("module", "") if isinstance(n.get("meta"), dict) else "",
                        (n.get("meta", {}) or {}).get("lifecycle", "") if isinstance(n.get("meta"), dict) else "",
                        json.dumps(n.get("meta", {}), ensure_ascii=False, default=str)
                        if isinstance(n.get("meta"), dict) else "{}",
                    )
                    for n in nodes
                ],
                page_size=5000,
            )
            cur.close()
            conn.commit()
            return len(nodes)
        except Exception as exc:
            logger.error("[kg_bridge] insert_nodes_batch 失败: %s", exc)
            conn.rollback()
            raise
        finally:
            conn.close()

    def insert_edges_batch(self, edges: List[dict]) -> int:
        """批量插入边。返回插入行数。"""
        if not edges or not _is_db():
            return 0

        conn = _get_conn()
        try:
            from psycopg2.extras import execute_batch

            cur = conn.cursor()
            execute_batch(
                cur,
                """
                INSERT INTO kg_edges (source, target, relation, weight, annotation)
                VALUES (%s, %s, %s, %s, %s)
                """,
                [
                    (
                        e["source"],
                        e["target"],
                        e.get("relation", e.get("type", "relates")),
                        e.get("weight", 1.0),
                        json.dumps(e.get("annotation", {}), ensure_ascii=False, default=str)
                        if isinstance(e.get("annotation"), dict) else "{}",
                    )
                    for e in edges
                ],
                page_size=5000,
            )
            cur.close()
            conn.commit()
            return len(edges)
        except Exception as exc:
            logger.error("[kg_bridge] insert_edges_batch 失败: %s", exc)
            conn.rollback()
            raise
        finally:
            conn.close()

    def refresh_module_stats(self) -> None:
        """更新 kg_modules 统计表。"""
        if not _is_db():
            return
        conn = _get_conn()
        try:
            conn.execute(
                """
                INSERT INTO kg_modules (module_id, node_count, edge_count, updated_at)
                SELECT
                    COALESCE(module, 'unknown') AS module_id,
                    COUNT(*) AS node_count,
                    0,
                    NOW()
                FROM kg_nodes
                GROUP BY module
                ON CONFLICT (module_id) DO UPDATE SET
                    node_count = EXCLUDED.node_count,
                    updated_at = NOW()
                """
            )

            # 边数按模块统计（源节点属于该模块的边）
            conn.execute(
                """
                UPDATE kg_modules m SET
                    edge_count = sub.cnt,
                    updated_at = NOW()
                FROM (
                    SELECT sn.module AS module_id, COUNT(*) AS cnt
                    FROM kg_edges e
                    JOIN kg_nodes sn ON e.source = sn.id
                    GROUP BY sn.module
                ) sub
                WHERE m.module_id = sub.module_id
                """
            )
            conn.commit()
        except Exception as exc:
            logger.warning("[kg_bridge] refresh_module_stats 失败: %s", exc)
            conn.rollback()
        finally:
            conn.close()

    # ── A3: 消除 GraphEngine 直接 _get_conn ──

    @_with_retry()
    def find_orphans(self) -> List[Dict[str, Any]]:
        """查找孤立节点（无任何边）。返回全部行，不限 200。"""
        if not _is_db():
            return []
        conn = _get_conn()
        try:
            cur = conn.execute("""
                SELECT n.id, n.node_type, n.label, n.module, n.meta
                FROM kg_nodes n
                WHERE NOT EXISTS (SELECT 1 FROM kg_edges e WHERE e.source = n.id)
                  AND NOT EXISTS (SELECT 1 FROM kg_edges e WHERE e.target = n.id)
            """)
            return [
                {
                    "id": row["id"],
                    "type": row["node_type"],
                    "label": row["label"],
                    "module": row["module"],
                    "meta": _parse_meta(row["meta"]),
                }
                for row in cur.fetchall()
            ]
        except Exception as exc:
            logger.warning("[kg_bridge] find_orphans 失败: %s", exc)
            return []
        finally:
            conn.close()

    def edge_relation_counts(self) -> Dict[str, int]:
        """按关系类型统计边数量。"""
        if not _is_db():
            return {}
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT relation, COUNT(*) AS cnt FROM kg_edges GROUP BY relation ORDER BY cnt DESC"
            )
            return {row["relation"]: row["cnt"] for row in cur.fetchall()}
        except Exception as exc:
            logger.warning("[kg_bridge] edge_relation_counts 失败: %s", exc)
            return {}
        finally:
            conn.close()

    @_with_retry()
    def semantic_chain_edges(
        self, relations: List[str], per_relation_limit: int = 30
    ) -> Dict[str, List[Dict[str, Any]]]:
        """按核心语义关系类型获取边样本。返回 {relation: [edge_dict, ...]}。

        包含 annotation JSONB 列（如存在），支持治理状态/置信度/证据读取。
        """
        if not relations or not _is_db():
            return {}
        conn = _get_conn()
        try:
            result: Dict[str, List[Dict[str, Any]]] = {}
            for relation in relations:
                cur = conn.execute(
                    "SELECT source, target, relation, weight, annotation FROM kg_edges "
                    "WHERE relation = %s LIMIT %s",
                    (relation, per_relation_limit),
                )
                result[relation] = [
                    {
                        "source": row["source"],
                        "target": row["target"],
                        "relation": row["relation"],
                        "weight": row["weight"],
                        "annotation": _parse_meta(row.get("annotation")),
                    }
                    for row in cur.fetchall()
                ]
            return result
        except Exception as exc:
            logger.warning("[kg_bridge] semantic_chain_edges 失败: %s", exc)
            return {}
        finally:
            conn.close()

    def subgraph_edges(
        self, node_ids: List[str], limit: int = 160
    ) -> List[Dict[str, Any]]:
        """获取 node_ids 集合内部之间的边。"""
        if not node_ids or not _is_db():
            return []
        conn = _get_conn()
        try:
            placeholders = ",".join(["%s"] * len(node_ids))
            cur = conn.execute(
                f"SELECT source, target, relation, weight FROM kg_edges "
                f"WHERE source IN ({placeholders}) AND target IN ({placeholders}) "
                f"LIMIT %s",
                node_ids + node_ids + [limit],
            )
            return [
                {
                    "source": row["source"],
                    "target": row["target"],
                    "relation": row["relation"],
                    "weight": row["weight"],
                }
                for row in cur.fetchall()
            ]
        except Exception as exc:
            logger.warning("[kg_bridge] subgraph_edges 失败: %s", exc)
            return []
        finally:
            conn.close()

    def check_table_exists(self) -> bool:
        """检查 kg_nodes 表是否存在。"""
        if not _is_db():
            return False
        conn = _get_conn()
        try:
            cur = conn.execute(
                "SELECT EXISTS (SELECT FROM pg_tables WHERE tablename = 'kg_nodes') AS exists"
            )
            row = cur.fetchone()
            return row["exists"] if row else False
        except Exception:
            return False
        finally:
            conn.close()

    def has_data(self) -> bool:
        """检查 KG 表是否有数据。"""
        return self.node_count() > 0


# ── 模块级单例 ──

_kg_bridge: _KgBridge | None = None


def get_kg_bridge() -> _KgBridge:
    """获取 _KgBridge 单例。"""
    global _kg_bridge
    if _kg_bridge is None:
        _kg_bridge = _KgBridge()
    return _kg_bridge
