#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
workflow_graph.py · 图记忆增强路由（P1b Graph4LLM 落地）

为 agent_router 提供轻量 WorkflowGraph 记忆：
- 每次 route 写入 RouteNode + RouteEdge
- 每次 return 更新 RouteNode.score
- 下次 route 时查历史匹配 → 推荐专工 + 置信度

用法（供 agent_router_commands.py 调用）:
  from scripts.agent.workflow_graph import WorkflowGraph
  wg = WorkflowGraph()
  hits = wg.lookup(query)              # 查历史路由
  wg.add_route(query, agent, conf)     # 写入路由记录
  wg.update_score(activation_id, 1.0)  # return 时更新评分
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_BASE = Path(__file__).resolve().parents[2]
GRAPH_FILE = _BASE / "data" / "agent_routing" / "workflow_graph.json"
_LOCK = threading.Lock()
_MAX_NODES = 1000


@dataclass
class RouteNode:
    node_id: str
    query: str
    query_normalized: str
    specialist: str
    confidence: float
    score: float | None = None
    status: str = "routed"          # routed / returned / failed
    timestamp: str = ""
    activation_id: str = ""
    session_id: str = ""             # 多窗适配：route 时的 DWS_SESSION
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class RouteEdge:
    source: str
    target: str
    relation: str                    # ROUTED_TO / PRODUCED / FOLLOWED_BY
    timestamp: str = ""


class WorkflowGraph:
    """图记忆路由：查询历史 + 写入节点 + 更新评分"""

    def __init__(self) -> None:
        self._graph: dict[str, Any] = self._load()

    # ── 公开方法 ─────────────────────────────────────────

    def lookup(self, query: str, min_similarity: float = 0.3) -> list[dict[str, Any]]:
        """查历史路由 — normalized text overlap + 窗口限最近 30 条"""
        normalized = self._normalize(query)
        nodes = list(self._graph.get("nodes", {}).values())
        # 只查最近 200 条
        recent = sorted(nodes, key=lambda n: n.get("timestamp", ""), reverse=True)[:200]

        scored: list[tuple[float, dict]] = []
        for node in recent:
            sim = self._text_overlap(normalized, node.get("query_normalized", ""))
            if sim >= min_similarity:
                scored.append((sim, node))

        scored.sort(key=lambda x: -x[0])
        return [
            {
                "node_id": n["node_id"],
                "specialist": n.get("specialist", ""),
                "query": n.get("query", ""),
                "confidence": n.get("confidence", 0.0),
                "score": n.get("score"),
                "similarity": round(s, 3),
                "status": n.get("status", "routed"),
                "timestamp": n.get("timestamp", ""),
            }
            for s, n in scored[:5]
        ]

    def add_route(
        self,
        query: str,
        specialist: str,
        confidence: float,
        *,
        activation_id: str = "",
        context: dict[str, Any] | None = None,
    ) -> str:
        """写入一次路由记录 + ROUTED_TO 边"""
        node_id = f"rn-{uuid.uuid4().hex[:8]}"
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        node = RouteNode(
            node_id=node_id,
            query=query,
            query_normalized=self._normalize(query),
            specialist=specialist,
            confidence=confidence,
            timestamp=now_iso,
            activation_id=activation_id,
            session_id=os.environ.get("DWS_SESSION", ""),
            context=context or {},
        )
        with _LOCK:
            g = self._load()
            g.setdefault("nodes", {})[node_id] = asdict(node)
            if activation_id:
                node.label = f"激活 {activation_id}"
            g.setdefault("edges", []).append(
                asdict(RouteEdge(source="gate", target=node_id, relation="ROUTED_TO", timestamp=now_iso))
            )
            self._trim(g)
            self._save(g)
        return node_id

    def update_score(self, node_id: str, score: float, *, status: str = "returned") -> bool:
        """return 时更新节点评分"""
        with _LOCK:
            g = self._load()
            node = g.get("nodes", {}).get(node_id)
            if not node:
                return False
            node["score"] = max(0.0, min(1.0, score))
            node["status"] = status
            node["timestamp"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            self._save(g)
        return True

    def specialist_stats(self, top_k: int = 10) -> list[dict[str, Any]]:
        """各专工路由统计"""
        nodes = list(self._graph.get("nodes", {}).values())
        by_specialist: dict[str, list[float]] = {}
        for n in nodes:
            sp = n.get("specialist", "unknown")
            sc = n.get("score")
            if sc is not None:
                by_specialist.setdefault(sp, []).append(sc)
        stats = []
        for sp, scores in by_specialist.items():
            stats.append({
                "specialist": sp,
                "count": len(scores),
                "avg_score": round(sum(scores) / len(scores), 3),
                "max_score": round(max(scores), 3),
                "min_score": round(min(scores), 3),
            })
        stats.sort(key=lambda x: -x["count"])
        return stats[:top_k]

    def to_dict(self) -> dict[str, Any]:
        return self._graph

    # ── 内部方法 ─────────────────────────────────────────

    @staticmethod
    def _normalize(text: str) -> str:
        """去掉停用词 + lowercase"""
        stop_words = {"的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一",
                      "一个", "上", "也", "很", "到", "说", "要", "去", "你", "会", "着",
                      "没有", "看", "好", "自己", "这", "他", "她", "它", "们", "a", "an",
                      "the", "of", "in", "to", "for", "with", "on", "at", "by", "is",
                      "are", "was", "were", "be", "been", "being", "have", "has", "had",
                      "do", "does", "did", "but", "or", "if", "so", "not"}
        text = text.lower().strip()
        tokens = text.replace(",", " ").replace("，", " ").replace("。", " ").replace("、", " ").split()
        return " ".join(t for t in tokens if t not in stop_words and len(t) >= 1)

    @staticmethod
    def _text_overlap(a: str, b: str) -> float:
        """Jaccard-like 重叠度 + 中文子串回退"""
        ta = set(a.split())
        tb = set(b.split())
        if not ta or not tb:
            return 0.0
        jaccard = len(ta & tb) / max(len(ta | tb), 1)
        # 若 Jaccard 低，尝试子串匹配（中文场景）
        if jaccard < 0.3:
            astripped = a.strip()
            bstripped = b.strip()
            if len(astripped) >= 2 and len(bstripped) >= 2:
                if astripped in bstripped or bstripped in astripped:
                    return 0.6
        return jaccard

    def _load(self) -> dict[str, Any]:
        try:
            if GRAPH_FILE.exists():
                return json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
        return {"schema": "workflow_graph.v1", "nodes": {}, "edges": []}

    def _save(self, g: dict[str, Any]) -> None:
        GRAPH_FILE.parent.mkdir(parents=True, exist_ok=True)
        GRAPH_FILE.write_text(json.dumps(g, ensure_ascii=False, indent=2), encoding="utf-8")
        self._graph = g  # refresh in-memory

    def _trim(self, g: dict[str, Any]) -> None:
        nodes = g.get("nodes", {})
        if len(nodes) <= _MAX_NODES:
            return
        sorted_ids = sorted(nodes, key=lambda nid: nodes[nid].get("timestamp", ""))
        for nid in sorted_ids[: len(nodes) - _MAX_NODES]:
            del nodes[nid]
        edges = g.get("edges", [])
        valid_ids = set(nodes.keys())
        g["edges"] = [e for e in edges if e.get("source") in valid_ids or e.get("target") in valid_ids]
