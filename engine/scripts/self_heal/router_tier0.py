"""Self-Healing Router · Tier-0 LLM-free 兜底。

抄自 arXiv:2603.01548 · 2026-02 ·《Self-Healing Router》：把当前可用的"工具调用路径"
建成加权有向图 ``tool graph``，工具失败时把该边权置 ``∞`` 后 Dijkstra 重算最短路。
**典型场景**（self-heal 引擎的 Tier-0 兜底）：

    - 启 daemon 的 primary 方式 `start_guardian_windows.ps1` 失败
      → Tier-0 router 切到 `guardian_loop.py --single-tick`（保持活体信号）
    - `/api/siqqis/vitals` 502
      → Tier-0 router 切到直接读 `data/governance/cursor_link_health.json`
    - 潜意识 body_sync `--execute` 写盘被锁，或 body 无时间戳/轻微漂移
      → Tier-0 router 切到 `.bak` fallback 路径

**铁律**：任何确定性可修复的故障都**禁止**直接进 LLM reflection（Tier-1），必须先走
Tier-0。只有 Tier-0 图上无可达路径才升级到 VIGIL reflection。
"""

from __future__ import annotations

import argparse
import heapq
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

INF = float("inf")

_REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_GRAPH_PATH = _REPO_ROOT / "data" / "self_heal" / "tool_graph.json"


@dataclass
class ToolEdge:
    src: str
    dst: str
    cost: float = 1.0
    label: str = ""
    # 运行时状态：失败一次 → 权重升高；连续失败 → 置 ∞
    failure_count: int = 0

    @property
    def effective_cost(self) -> float:
        if self.failure_count >= 3:
            return INF
        # 每次失败 × 2 惩罚
        return self.cost * (2**self.failure_count)


@dataclass
class ToolGraph:
    """有向加权图 · 节点=症状/工具，边=修复路径。"""

    edges: List[ToolEdge] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ToolGraph":
        edges = []
        for e in data.get("edges", []) or []:
            edges.append(
                ToolEdge(
                    src=str(e["src"]),
                    dst=str(e["dst"]),
                    cost=float(e.get("cost", 1.0)),
                    label=str(e.get("label", "")),
                    failure_count=int(e.get("failure_count", 0)),
                )
            )
        return cls(edges=edges)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "edges": [
                {
                    "src": e.src,
                    "dst": e.dst,
                    "cost": e.cost,
                    "label": e.label,
                    "failure_count": e.failure_count,
                }
                for e in self.edges
            ],
        }

    def nodes(self) -> Iterable[str]:
        seen = set()
        for e in self.edges:
            for n in (e.src, e.dst):
                if n not in seen:
                    seen.add(n)
                    yield n

    def outgoing(self, node: str) -> List[ToolEdge]:
        return [e for e in self.edges if e.src == node]

    def mark_failure(self, src: str, dst: str) -> None:
        for e in self.edges:
            if e.src == src and e.dst == dst:
                e.failure_count += 1
                return
        raise KeyError(f"edge not found: {src}->{dst}")

    def reset_failure(self, src: str | None = None, dst: str | None = None) -> int:
        """重置失败计数（src/dst 任一为 None 视为通配）· 返回重置的边数。"""
        n = 0
        for e in self.edges:
            if (src is None or e.src == src) and (dst is None or e.dst == dst):
                if e.failure_count:
                    e.failure_count = 0
                    n += 1
        return n


def dijkstra_shortest(
    graph: ToolGraph,
    source: str,
    target: str,
) -> Tuple[Optional[float], List[str]]:
    """Dijkstra 最短路 · 返回 (总权, 节点路径)；不可达返回 (None, [])。"""
    dist: Dict[str, float] = {source: 0.0}
    prev: Dict[str, Optional[str]] = {source: None}
    heap: List[Tuple[float, str]] = [(0.0, source)]
    visited = set()

    while heap:
        d, u = heapq.heappop(heap)
        if u in visited:
            continue
        visited.add(u)
        if u == target:
            break
        for edge in graph.outgoing(u):
            c = edge.effective_cost
            if c == INF:
                continue
            nd = d + c
            if nd < dist.get(edge.dst, INF):
                dist[edge.dst] = nd
                prev[edge.dst] = u
                heapq.heappush(heap, (nd, edge.dst))

    if target not in dist:
        return None, []
    path: List[str] = []
    cur: Optional[str] = target
    while cur is not None:
        path.append(cur)
        cur = prev.get(cur)
    path.reverse()
    return dist[target], path


def reroute(
    graph: ToolGraph,
    source: str,
    target: str,
    failed_edge: Optional[Tuple[str, str]] = None,
) -> Dict[str, Any]:
    """对外主 API · 在 failed_edge 失败后返回新路径。

    返回结构：
        {
            "ok": bool,
            "cost": float | None,
            "path": ["symptom:...", "tool:...", ...],
            "escalate_to_tier1": bool,   # 不可达 → True
            "edge_failure_applied": {...} | None
        }
    """
    applied = None
    if failed_edge is not None:
        graph.mark_failure(failed_edge[0], failed_edge[1])
        applied = {"src": failed_edge[0], "dst": failed_edge[1]}
    cost, path = dijkstra_shortest(graph, source, target)
    ok = cost is not None and cost != INF
    return {
        "ok": ok,
        "cost": cost,
        "path": path,
        "escalate_to_tier1": not ok,
        "edge_failure_applied": applied,
    }


def _default_graph() -> ToolGraph:
    """零配置时的 starter graph · 覆盖 SOP §二/§三/§五/E.1/§六 五场景。"""
    e = [
        # §二 daemon 复活链
        ToolEdge("symptom:daemon_dead", "tool:start_guardian_ps1", cost=1.0, label="primary"),
        ToolEdge("symptom:daemon_dead", "tool:guardian_single_tick", cost=2.0, label="fallback"),
        ToolEdge("tool:start_guardian_ps1", "outcome:daemon_alive", cost=1.0),
        ToolEdge("tool:guardian_single_tick", "outcome:daemon_alive", cost=1.0),
        # §三 vitals 数据面链
        ToolEdge("symptom:vitals_502", "tool:vitals_http", cost=1.0, label="primary"),
        ToolEdge("symptom:vitals_502", "tool:read_cursor_link_health", cost=2.0, label="fs_fallback"),
        ToolEdge("tool:vitals_http", "outcome:vitals_live", cost=1.0),
        ToolEdge("tool:read_cursor_link_health", "outcome:vitals_live", cost=1.0),
        # §五 潜意识擒谎链
        ToolEdge("symptom:subconscious_lies", "tool:body_sync_check", cost=1.0, label="dry"),
        ToolEdge("symptom:subconscious_body_drift", "tool:body_sync_check", cost=1.0, label="drift_dry"),
        ToolEdge("tool:body_sync_check", "tool:body_sync_execute", cost=1.0, label="execute"),
        ToolEdge("tool:body_sync_execute", "outcome:mdc_synced", cost=1.0),
        # §六 洗澡链
        ToolEdge("symptom:workspace_dirty", "tool:hygiene_dry_run", cost=1.0, label="dry"),
        ToolEdge("tool:hygiene_dry_run", "tool:hygiene_execute", cost=1.0, label="execute"),
        ToolEdge("tool:hygiene_execute", "outcome:workspace_clean", cost=1.0),
    ]
    return ToolGraph(edges=e)


def load_graph(path: Path | None = None) -> ToolGraph:
    path = path or TOOL_GRAPH_PATH
    if not path.exists():
        return _default_graph()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ToolGraph.from_dict(data)
    except (OSError, json.JSONDecodeError):
        return _default_graph()


def save_graph(graph: ToolGraph, path: Path | None = None) -> Path:
    path = path or TOOL_GRAPH_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(graph.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _cmd_plan(args: argparse.Namespace) -> int:
    graph = load_graph()
    result = reroute(graph, args.source, args.target)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 3  # 3 = escalate_tier1


def _cmd_fail(args: argparse.Namespace) -> int:
    graph = load_graph()
    try:
        graph.mark_failure(args.src, args.dst)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.execute:
        save_graph(graph)
    result = reroute(graph, args.source or args.src, args.target or args.dst)
    result["edge_marked_failed"] = {"src": args.src, "dst": args.dst}
    result["saved"] = args.execute
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 3


def _cmd_reset(args: argparse.Namespace) -> int:
    graph = load_graph()
    n = graph.reset_failure(args.src, args.dst)
    if args.execute:
        save_graph(graph)
    print(json.dumps({"ok": True, "reset_edges": n, "saved": args.execute}, ensure_ascii=False, indent=2))
    return 0


def _cmd_dump(args: argparse.Namespace) -> int:
    graph = load_graph()
    print(json.dumps(graph.to_dict(), ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Self-Healing Router · Tier-0 LLM-free 兜底")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="给定 symptom 起点 + 目标，返回最短路径")
    p.add_argument("--source", required=True)
    p.add_argument("--target", required=True)
    p.set_defaults(func=_cmd_plan)

    f = sub.add_parser("fail", help="标记一条边失败并重算路径")
    f.add_argument("--src", required=True)
    f.add_argument("--dst", required=True)
    f.add_argument("--source", help="重算路径的起点（默认取 --src）")
    f.add_argument("--target", help="重算路径的终点（默认取 --dst）")
    f.add_argument("--execute", action="store_true", help="写盘保存失败计数")
    f.set_defaults(func=_cmd_fail)

    r = sub.add_parser("reset", help="重置边的失败计数")
    r.add_argument("--src", help="通配（可选）")
    r.add_argument("--dst", help="通配（可选）")
    r.add_argument("--execute", action="store_true")
    r.set_defaults(func=_cmd_reset)

    d = sub.add_parser("dump", help="dump 当前图")
    d.set_defaults(func=_cmd_dump)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
