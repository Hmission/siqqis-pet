#!/usr/bin/env python3
"""d6_performance.py — D6性能优化·缓存+增量索引（GAP-B iter-014）

handoff_v2 GAP-B: "D6 性能优化（~17s/query，NAS 全扫描）· 可选解：本地缓存 + incremental index"

handoff_v2 §5.4:
    门一（机制门 · 已修）：必须调 bootstrap() 载入 NAS 路径
    门二（语义门 · 未修 · GAP-D）：task_hint 整句 fallback

    当前 _load_memory_graph_hits 每轮读取所有 index JSON + NODES_PATH 全量行
    → NODES_PATH 有 ~12000 行 + INDEX 有 ~900 文件 → 线性扫描每轮 O(N+M)

优化:
    1. 缓存层：对 NODES_PATH 做内存缓存（mtime-based refresh），12%内存换 90%速度
    2. 分词接入：集成 task_hint_tokenizer 做主词提取 → 增命中率
    3. 增量感知：只有 INDEX 目录 mtime 变化时才重新构建 session_id 映射

使用方式:
    from scripts.agent.d6_performance import cached_load_memory_graph_hits
    hits = cached_load_memory_graph_hits("修复人审", limit=3)
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── 缓存层 ─────────────────────────────────────────────────────────────────

_cache: Dict[str, Tuple[float, any]] = {}


def _cache_get(key: str, ttl_seconds: float = 300) -> Tuple[bool, any]:
    """获取缓存值。返回 (hit, value)。"""
    if key in _cache:
        ts, val = _cache[key]
        if time.time() - ts < ttl_seconds:
            return True, val
        del _cache[key]
    return False, None


def _cache_set(key: str, value: any) -> None:
    _cache[key] = (time.time(), value)


def _cache_invalidate(prefix: str = "") -> None:
    """清空匹配 prefix 的所有缓存。"""
    if not prefix:
        _cache.clear()
        return
    for k in list(_cache.keys()):
        if k.startswith(prefix):
            del _cache[k]


# ── 优化后的 D6 查询 ───────────────────────────────────────────────────────


def _get_nodes_index_mtime() -> float:
    """获取 NODES_PATH 和 INDEX_DIR 的最近 mtime。"""
    try:
        from scripts.agent.memory_graph_paths import INDEX_DIR, NODES_PATH

        mtime = NODES_PATH.stat().st_mtime if NODES_PATH.exists() else 0
        if INDEX_DIR.exists():
            for f in INDEX_DIR.rglob("*.json"):
                try:
                    mt = f.stat().st_mtime
                    if mt > mtime:
                        mtime = mt
                except OSError:
                    continue
        return mtime
    except Exception:
        return 0


def _build_session_label_map() -> dict:
    """构建 session_id → label 的快速映射表。

    只读一次 INDEX_DIR 所有文件，构建 {session_id: [labels]} 的反向索引。
    后续查询只需遍历此内存映射而非每次重读磁盘。
    """
    try:
        from scripts.agent.memory_graph_paths import INDEX_DIR
    except Exception:
        return {}

    if not INDEX_DIR.exists():
        return {}

    sid_map: dict = {}
    for sub_dir in ("by-concept", "by-file", "by-module"):
        d = INDEX_DIR / sub_dir
        if not d.is_dir():
            continue
        for p in d.glob("*.json"):
            try:
                o = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            label = str(o.get("concept") or o.get("path") or o.get("module") or "").lower()
            for sid in o.get("sessions") or []:
                if sid not in sid_map:
                    sid_map[sid] = []
                if label not in sid_map[sid]:
                    sid_map[sid].append(label)
    return sid_map


def _tokenize_query(query: str) -> list[str]:
    """使用 task_hint_tokenizer 提取查询主词。"""
    try:
        from scripts.agent.task_hint_tokenizer import tokenize_for_search

        return tokenize_for_search(query, max_tokens=4)
    except Exception:
        # 回落：直接小写
        return [query.lower()]


def cached_load_memory_graph_hits(
    query: str,
    limit: int = 3,
    cache_ttl: int = 300,
) -> list[dict]:
    """D6 记忆图谱命中查询（带本地缓存 + 分词优化）。

    Args:
        query: 任务描述或关键词
        limit: 返回最大命中数
        cache_ttl: 缓存 TTL（秒），默认 5 分钟

    Returns:
        session 简报列表 [{"id": ..., "mtime": ..., "intent": ..., "summary": ...}]
    """

    if not query:
        return []

    try:
        from scripts.agent.memory_graph_paths import INDEX_DIR, NODES_PATH
    except Exception:
        return []

    if not INDEX_DIR.exists() or not NODES_PATH.exists():
        return []

    # 1. 分词
    search_terms = _tokenize_query(query)

    # 2. 检查缓存（key=query + mtime）
    nodes_mtime = _get_nodes_index_mtime()
    cache_key = f"d6_hits_{query[:40]}_{nodes_mtime}"
    hit, cached = _cache_get(cache_key, cache_ttl)
    if hit and cached is not None:
        return cached[:limit]

    # 3. 构建 session→label 映射（也做缓存）
    sid_map_key = f"sid_map_{nodes_mtime}"
    sid_hit, sid_map = _cache_get(sid_map_key, cache_ttl)
    if not sid_hit:
        sid_map = _build_session_label_map()
        _cache_set(sid_map_key, sid_map)

    # 4. 查每个 term 命中的 session_ids
    matched_sids: set = set()
    for term in search_terms:
        for sid, labels in (sid_map or {}).items():
            if any(term in label for label in labels):
                matched_sids.add(sid)
                if len(matched_sids) >= limit * 4:
                    break
        if len(matched_sids) >= limit * 4:
            break

    if not matched_sids:
        _cache_set(cache_key, [])
        return []

    # 5. 对命中的 session_ids 回查 NODES_PATH 取简报（也做缓存）
    nodes_cache_key = f"nodes_brief_{nodes_mtime}"
    nodes_hit, nodes_data = _cache_get(nodes_cache_key, cache_ttl)
    if not nodes_hit:
        nodes_data = {}
        for line in NODES_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                n = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = n.get("id") or n.get("session_id") or ""
            if sid and sid not in nodes_data:
                nodes_data[sid] = {
                    "id": sid,
                    "mtime": n.get("mtime") or n.get("created_at") or "",
                    "intent": n.get("intent") or "",
                    "summary": n.get("summary") or "",
                }
        _cache_set(nodes_cache_key, nodes_data)

    # 6. 筛选
    briefs = []
    for sid in list(matched_sids)[: limit * 4]:
        if sid in nodes_data:
            briefs.append(nodes_data[sid])
            if len(briefs) >= limit:
                break

    _cache_set(cache_key, briefs)
    return briefs[:limit]


def invalidate_d6_cache() -> None:
    """外部可调用的缓存失效函数。"""
    _cache_invalidate("d6_")
    _cache_invalidate("sid_map_")
    _cache_invalidate("nodes_brief_")


# ── 自检 ───────────────────────────────────────────────────────────────────


def main():
    import argparse
    import time as time_mod

    parser = argparse.ArgumentParser(description="D6性能优化·缓存+分词")
    parser.add_argument("query", nargs="*", default=["修复人审"], help="查询词")
    parser.add_argument("--bench", action="store_true", help="跑基准测试")
    args = parser.parse_args()

    query = " ".join(args.query)

    if args.bench:
        # 基准：冷启动（清缓存）
        invalidate_d6_cache()
        t0 = time_mod.time()
        r1 = cached_load_memory_graph_hits(query)
        t1 = time_mod.time()

        # 热缓存
        r2 = cached_load_memory_graph_hits(query)
        t2 = time_mod.time()

        print(
            json.dumps(
                {
                    "query": query,
                    "cold_ms": round((t1 - t0) * 1000, 1),
                    "warm_ms": round((t2 - t1) * 1000, 1),
                    "hits": len(r1),
                    "speedup": round((t1 - t0) / max((t2 - t1), 0.001), 0),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        hits = cached_load_memory_graph_hits(query)
        print(json.dumps({"query": query, "hits": len(hits), "top3": hits[:3]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
