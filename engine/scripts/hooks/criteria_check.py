"""
Return Hook: 语义验收（criteria_check）

在专工 return 时，检查当前任务图谱中是否有对应的 DAG 任务及验收标准。
如果找到，输出待验收的标准清单，提醒 LLM 或大王确认。

不阻塞 return，仅输出提示信息。
"""

from __future__ import annotations

import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
TASK_GRAPH_DIR = BASE / "data" / "task_graph"


def criteria_check_hook(ctx: dict) -> dict | None:
    """检查是否有活跃的 DAG 任务需要语义验收。"""
    agent_id = ctx.get("agent_id", "")
    status = ctx.get("status", "")

    if status != "success":
        return None

    graph = _find_active_graph()
    if not graph:
        return None

    in_progress_tasks = [
        t for t in graph.get("tasks", []) if t.get("status") == "in_progress" and t.get("agent") == agent_id
    ]

    if not in_progress_tasks:
        return None

    task = in_progress_tasks[0]
    criteria = task.get("acceptance_criteria", [])

    if not criteria:
        return {
            "task_id": task["id"],
            "title": task.get("title", "?"),
            "has_criteria": False,
            "hint": "该任务无验收标准，建议手动确认完成质量",
        }

    return {
        "task_id": task["id"],
        "title": task.get("title", "?"),
        "has_criteria": True,
        "criteria": criteria,
        "hint": f"请确认以下 {len(criteria)} 条验收标准是否满足，然后执行 task_planner.py complete --task {task['id']}",
    }


def _find_active_graph() -> dict | None:
    """找到最新活跃图谱。"""
    if not TASK_GRAPH_DIR.exists():
        return None
    graphs = []
    for d in TASK_GRAPH_DIR.iterdir():
        if d.is_dir() and (d / "graph.json").exists():
            try:
                g = json.loads((d / "graph.json").read_text(encoding="utf-8"))
                if g.get("status") == "active":
                    graphs.append(g)
            except (json.JSONDecodeError, OSError):
                continue
    if not graphs:
        return None
    return max(graphs, key=lambda g: g.get("updated_at", ""))
