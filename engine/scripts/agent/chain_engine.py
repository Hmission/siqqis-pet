"""
长链编排引擎 v1.0 — DAG 拓扑排序 + JSON DAG 解析 + 条件分支 + 失败重路由

职责：
  - 解析 JSON DAG 任务图（nodes / edges / depends_on）
  - 拓扑排序生成执行顺序，最大化并行度
  - 条件分支路由（agent return 时指定 next_agent）
  - 失败重路由（failed → fallback agent）

调用方式：
  python scripts/agent/chain_engine.py --dag '{"nodes":[...]}' --mode plan
  python scripts/agent/chain_engine.py --dag '{"nodes":[...]}' --mode execute

程序化调用：
  from scripts.agent.chain_engine import resolve_dag, topological_order
  plan = topological_order(dag)

设计约束：
  - DAG 格式兼容 --chain 的现有逗号分隔格式（向后兼容）
  - 拓扑排序 O(N+E)
  - 并行节点自动分组（同一层级无依赖 = 可并行）
  - 失败最多重试 1 次，仍失败则路由到 fallback agent

修改前置条件：
  - 读取 scripts/agent/agent_router_registry.py 理解 AGENT_REGISTRY
  - 理解 --chain 参数当前只支持逗号分隔列表
  - JSON DAG 新增属性不破坏已有 --chain 字符串格式

修改约束：
  - 不改变 cmd_route 的 chain: list[str] | None 签名语义
  - JSON 解析失败→回退到逗号分隔模式
  - 拓扑排序失败→报错退出，不降级串行
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def is_json_dag(raw: str | None) -> bool:
    """判断输入是否为 JSON DAG 格式（而非逗号分隔字符串）。

    JSON DAG 格式示例:
      {"nodes":[{"id":"a","agent":"nv-yao"},{"id":"b","agent":"zhuo-mu-niao","depends_on":["a"]}]}

    逗号分隔格式示例:
      nv-yao,zhuo-mu-niao,lao-gui
    """
    if not raw or not isinstance(raw, str):
        return False
    stripped = raw.strip()
    if not stripped.startswith("{"):
        return False
    try:
        parsed = json.loads(stripped)
        return isinstance(parsed, dict) and "nodes" in parsed
    except (json.JSONDecodeError, ValueError):
        return False


def parse_dag(raw: str | None) -> dict:
    """解析 DAG 输入。支持两种格式：
    1. JSON DAG: {"nodes": [...], "checkpoints": [...], "on_failure": "..."}
    2. 逗号分隔: "nv-yao,zhuo-mu-niao,lao-gui" (自动转为串行 DAG)
    """
    if not raw:
        return {"nodes": [], "checkpoints": [], "on_failure": "abort"}

    stripped = raw.strip()

    if is_json_dag(stripped):
        dag = json.loads(stripped)
        dag.setdefault("checkpoints", [])
        dag.setdefault("on_failure", "retry_or_fallback")
        _validate_dag(dag)
        return dag

    # 逗号分隔 → 转为串行 DAG
    agents = [a.strip() for a in stripped.split(",") if a.strip()]
    nodes = []
    prev_id = None
    for i, agent in enumerate(agents):
        node_id = f"n{i}"
        node_def = {"id": node_id, "agent": agent}
        if prev_id is not None:
            node_def["depends_on"] = [prev_id]
        nodes.append(node_def)
        prev_id = node_id

    return {"nodes": nodes, "checkpoints": [], "on_failure": "abort"}


def _validate_dag(dag: dict) -> None:
    """验证 DAG 结构合法性。"""
    nodes = dag.get("nodes", [])
    if not nodes:
        raise ValueError("DAG 必须至少有一个节点")

    node_ids = {n["id"] for n in nodes}
    for node in nodes:
        for dep in node.get("depends_on", []):
            if dep not in node_ids:
                raise ValueError(f"节点 {node['id']} 依赖了不存在的节点: {dep}")

    # 循环检测
    has_cycle, cycle_nodes = detect_cycle(dag)
    if has_cycle:
        raise ValueError(f"DAG 检测到循环依赖: {' → '.join(cycle_nodes)}")


def detect_cycle(dag: dict) -> tuple[bool, list[str]]:
    """检测 DAG 中是否存在循环依赖。返回 (has_cycle, cycle_nodes)。"""
    nodes = dag.get("nodes", [])
    node_ids = {n["id"] for n in nodes}

    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for n in nodes:
        for dep in n.get("depends_on", []):
            if dep in node_ids:
                adj[dep].append(n["id"])

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {nid: WHITE for nid in node_ids}
    parent: dict[str, str | None] = {nid: None for nid in node_ids}

    cycle_nodes: list[str] = []

    def dfs(u: str) -> bool:
        color[u] = GRAY
        for v in adj.get(u, []):
            if color[v] == GRAY:
                # 找到循环，回溯路径
                path = [v, u]
                p = parent[u]
                while p is not None and p != v:
                    path.append(p)
                    p = parent[p]
                path.append(v)
                path.reverse()
                cycle_nodes.extend(path)
                return True
            if color[v] == WHITE:
                parent[v] = u
                if dfs(v):
                    return True
        color[u] = BLACK
        return False

    for nid in node_ids:
        if color[nid] == WHITE:
            if dfs(nid):
                return True, cycle_nodes

    return False, []


def topological_order(dag: dict) -> list[dict]:
    """拓扑排序，返回按执行顺序排列的层级列表。

    每层包含一组互不依赖的节点（可并行执行）。
    返回格式:
    [
      {"level": 0, "nodes": [{"id":"a","agent":"nv-yao"}]},
      {"level": 1, "nodes": [{"id":"b","agent":"zhuo-mu-niao"},{"id":"c","agent":"lao-gui"}]},
    ]
    """
    nodes = dag.get("nodes", [])
    if not nodes:
        return []

    node_map = {n["id"]: n for n in nodes}
    in_degree: dict[str, int] = {n["id"]: len(n.get("depends_on", [])) for n in nodes}

    # 构建正向邻接表
    adj: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for n in nodes:
        for dep in n.get("depends_on", []):
            if dep in adj:
                adj[dep].append(n["id"])

    queue = deque([nid for nid, deg in in_degree.items() if deg == 0])
    levels: list[list[dict]] = []

    while queue:
        level_nodes = []
        for _ in range(len(queue)):
            nid = queue.popleft()
            level_nodes.append(node_map[nid])
            for child in adj.get(nid, []):
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    queue.append(child)
        levels.append(level_nodes)

    if sum(in_degree.values()) != 0:
        raise ValueError("拓扑排序失败：存在未解析的依赖（可能是循环依赖未被检测）")

    result = []
    for level_idx, level_nodes in enumerate(levels):
        result.append(
            {
                "level": level_idx,
                "nodes": level_nodes,
                "parallel": len(level_nodes) > 1,
            }
        )

    return result


def resolve_dag(raw: str) -> dict:
    """主入口：解析 DAG → 验证 → 拓扑排序 → 返回完整计划。

    Returns:
        {
            "ok": true,
            "dag": {...},
            "plan": [{level, nodes, parallel}, ...],
            "total_nodes": N,
            "total_levels": L,
            "max_parallel": M,
            "checkpoints": [...],
            "on_failure": "retry_or_fallback",
            "format": "json_dag" | "csv_chain",
        }
    """
    try:
        dag = parse_dag(raw)
    except (ValueError, json.JSONDecodeError) as e:
        return {
            "ok": False,
            "error": f"DAG 解析失败: {e}",
            "dag": None,
            "plan": [],
        }

    try:
        plan = topological_order(dag)
    except ValueError as e:
        return {
            "ok": False,
            "error": str(e),
            "dag": dag,
            "plan": [],
        }

    total_nodes = len(dag.get("nodes", []))
    max_parallel = max((len(lvl["nodes"]) for lvl in plan), default=0)

    return {
        "ok": True,
        "dag": dag,
        "plan": plan,
        "total_nodes": total_nodes,
        "total_levels": len(plan),
        "max_parallel": max_parallel,
        "checkpoints": dag.get("checkpoints", []),
        "on_failure": dag.get("on_failure", "abort"),
        "format": "json_dag" if is_json_dag(raw) else "csv_chain",
    }


def resolve_fallback(intent_result: dict, agent_registry: dict) -> str | None:
    """根据意图分类结果解析 fallback agent。

    用于失败重路由场景：agent return status=failed → 自动 handoff 到 fallback agent。
    """
    fallback_agent = intent_result.get("fallback_agent")
    if fallback_agent and fallback_agent in agent_registry:
        return fallback_agent
    return None


def build_chain_execution_plan(dag: dict) -> list[dict]:
    """构建可执行的长链计划，为每个节点生成执行指令。

    Returns:
        [
          {
            "step": 1,
            "node_id": "recon",
            "agent": "nv-yao",
            "command": "python scripts/agent/agent_router.py route --agent nv-yao --context ...",
            "is_checkpoint": false,
            "on_failure": "retry_or_fallback",
            "fallback_agent": "zhuo-mu-niao",
          },
          ...
        ]
    """
    plan = topological_order(dag)
    checkpoints = set(dag.get("checkpoints", []))
    on_failure = dag.get("on_failure", "abort")

    steps = []
    step_num = 1

    for level in plan:
        for node in level["nodes"]:
            step = {
                "step": step_num,
                "level": level["level"],
                "node_id": node["id"],
                "agent": node["agent"],
                "command": f"python scripts/agent/agent_router.py route --agent {node['agent']}",
                "is_checkpoint": node["id"] in checkpoints,
                "on_failure": on_failure,
                "fallback_agent": node.get("fallback"),
                "depends_on": node.get("depends_on", []),
            }
            steps.append(step)
            step_num += 1

    return steps


# ── CLI 入口 ──────────────────────────────────────
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="长链编排引擎")
    parser.add_argument("--dag", required=True, help="DAG JSON 字符串或逗号分隔 agent 列表")
    parser.add_argument(
        "--mode",
        default="plan",
        choices=["plan", "execute", "validate"],
        help="plan=输出执行计划; execute=执行计划; validate=只验证不执行",
    )
    parser.add_argument("--verbose", action="store_true", help="详细输出")
    args = parser.parse_args()

    result = resolve_dag(args.dag)

    if args.mode == "validate":
        if result["ok"]:
            print(
                json.dumps(
                    {"valid": True, "nodes": result["total_nodes"], "levels": result["total_levels"]},
                    ensure_ascii=False,
                )
            )
        else:
            print(json.dumps({"valid": False, "error": result["error"]}, ensure_ascii=False))
            sys.exit(1)
    elif args.mode == "plan":
        if result["ok"]:
            execution_plan = build_chain_execution_plan(result["dag"])
            output = {
                "ok": True,
                "summary": {
                    "total_nodes": result["total_nodes"],
                    "total_levels": result["total_levels"],
                    "max_parallel": result["max_parallel"],
                    "checkpoints": result["checkpoints"],
                    "on_failure": result["on_failure"],
                    "format": result["format"],
                },
                "plan": result["plan"],
                "execution": execution_plan,
            }
            print(json.dumps(output, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)
    elif args.mode == "execute":
        # 执行模式：按拓扑顺序逐层执行
        if not result["ok"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)

        print(
            json.dumps(
                {"status": "plan_ready", "nodes": result["total_nodes"], "levels": result["total_levels"]},
                ensure_ascii=False,
            )
        )
        print("execute mode: 请通过 agent_router 逐层调度，chain_engine 只负责规划")
