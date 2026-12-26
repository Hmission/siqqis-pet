"""
任务图谱管理器 — task_planner.py

功能：创建/管理任务 DAG（有向无环图），支持依赖追踪、里程碑、接口契约卡、状态推进。
用途：鸿雁 STEP2-STEP6 的核心引擎。

CLI:
  python scripts/agent/task_planner.py create --goal "画布翻新" [--tasks-file plan.json]
  python scripts/agent/task_planner.py status [--graph-id <id>]
  python scripts/agent/task_planner.py complete --task <task_id> [--graph-id <id>]
  python scripts/agent/task_planner.py fail --task <task_id> [--graph-id <id>]
  python scripts/agent/task_planner.py next [--graph-id <id>]
  python scripts/agent/task_planner.py add-task --graph-id <id> --task <json>
  python scripts/agent/task_planner.py list
  python scripts/agent/task_planner.py validate [--graph-id <id>]

存储: data/task_graph/{graph_id}/graph.json

修改前置条件:
- 变更任务选择逻辑前先确认 `agent_router_state` 与任务图谱字段兼容，避免 planner 自造第二状态源

修改约束:
- 只能把 emotion bias 作为任务排序偏置，不能覆盖依赖关系、治理阻断或任务目标
"""

import argparse
import json
import sys
import uuid
from pathlib import Path

# 以脚本方式运行时 sys.path[0] 是 scripts/agent，仓根与 siqqis_core/src 不在其中 →
# `from siqqis_core import binds` 必 ModuleNotFoundError（2026-11-24 观测面自证波实测：
# task_planner 长期 rc=1，被 API 的「无活跃任务图谱」空态掩盖）。自举两路径，幂等。
_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT, _ROOT / "siqqis_core" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

# Windows 管道/重定向下 stdout 回落 GBK → API 以 utf-8 解码中文 error 文案会花屏。自钉 UTF-8。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from siqqis_core import binds
from datetime import datetime, timezone
from collections import deque


__siqqis_core_manifest__ = {   'dimension': 'planning',
    'description': '任务图谱管理器：创建/管理任务 DAG，依赖追踪、里程碑、接口契约卡、状态推进（鸿雁 STEP2-STEP6 核心引擎）',
    'capabilities': [   {   'id': 'task_dag_planner',
                            'type': 'module',
                            'tier': 'core',
                            'description': '任务 DAG 全生命周期 create/status/complete/fail + 依赖追踪 + '
                                           '接口契约卡',
                            'health_probe': {   'method': 'file_exists',
                                                'target': 'scripts/agent/task_planner.py'},
                            'upstream': [],
                            'downstream': [   'task_graph/<graph_id>/graph.json',
                                              'task_graph/<graph_id>/contracts/'],
                            'observability_surface': {   'siqqis_panel': None,
                                                         'api_endpoint': None,
                                                         'rationale_if_none': 'CLI 引擎 · 无独立面板 · 产物 '
                                                                              'task_graph 图账由鸿雁 '
                                                                              'route/return '
                                                                              '与治理链消费'},
                            'notes': 'downstream 为相对产物形状，根由 _DATA_ROOT（热数据根单点）决定，不写死盘符'}]}

BASE = Path(__file__).resolve().parent.parent.parent

try:
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import dual_write_data_json as _dual_write_data_json, get_data_root as _gdr

    _DATA_ROOT = _gdr()
except Exception:
    _DATA_ROOT = BASE / "data"
    _dual_write_data_json = None

TASK_GRAPH_DIR = _DATA_ROOT / "task_graph"
_RISK_ORDER = {"low": 0, "medium": 1, "high": 2}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_graph(graph_id: str) -> dict | None:
    path = TASK_GRAPH_DIR / graph_id / "graph.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _save_graph(graph: dict):
    graph_id = graph["graph_id"]
    graph_dir = TASK_GRAPH_DIR / graph_id
    graph_dir.mkdir(parents=True, exist_ok=True)
    graph["updated_at"] = _now()
    path = graph_dir / "graph.json"
    payload = json.dumps(graph, ensure_ascii=False, indent=2)
    if _dual_write_data_json is not None:
        _dual_write_data_json(f"task_graph/{graph_id}/graph.json", payload)
    else:
        path.write_text(payload, encoding="utf-8")


def _find_latest_graph() -> dict | None:
    """找到最新的活跃任务图谱。"""
    if not TASK_GRAPH_DIR.exists():
        return None
    graphs = []
    for d in TASK_GRAPH_DIR.iterdir():
        if d.is_dir() and (d / "graph.json").exists():
            g = json.loads((d / "graph.json").read_text(encoding="utf-8"))
            if g.get("status") == "active":
                graphs.append(g)
    if not graphs:
        return None
    return max(graphs, key=lambda g: g.get("updated_at", ""))


def _get_graph(graph_id: str | None) -> dict:
    """获取指定或最新的图谱，找不到则报错退出。"""
    if graph_id:
        g = _load_graph(graph_id)
        if not g:
            print(json.dumps({"ok": False, "error": f"图谱不存在: {graph_id}"}, ensure_ascii=False))
            sys.exit(1)
        return g
    g = _find_latest_graph()
    if not g:
        print(json.dumps({"ok": False, "error": "无活跃任务图谱"}, ensure_ascii=False))
        sys.exit(1)
    return g


def _read_planning_emotion_bias() -> dict:
    """只读读取当前会话规划偏置；失败时安全降级为空。"""
    try:
        from scripts.agent.agent_router_state import read_state, get_session_id
    except Exception:
        return {}
    try:
        state = read_state()
    except Exception:
        return {}
    if not isinstance(state, dict):
        return {}
    session_scope = state.get("session_scope") if isinstance(state.get("session_scope"), dict) else {}
    session_id = str(session_scope.get("session_id") or get_session_id() or "").strip()
    session_views = state.get("session_views") if isinstance(state.get("session_views"), dict) else {}
    current_activation_id = ""
    if session_id and isinstance(session_views.get(session_id), dict):
        current_activation_id = str((session_views.get(session_id) or {}).get("current_activation_id") or "").strip()
    packets = state.get("activation_packets") if isinstance(state.get("activation_packets"), dict) else {}
    packet = dict(packets.get(current_activation_id) or {}) if current_activation_id else {}
    bias = dict(packet.get("emotion_bias_packet") or {})
    if not bias:
        return {}
    return {
        "mode": str(bias.get("mode", "") or ""),
        "biases": [str(item) for item in list(bias.get("biases") or [])[:4]],
        "ttl": str(bias.get("ttl", "") or ""),
        "subject_id": str(packet.get("emotion_subject_id", "") or ""),
    }


def _read_runtime_priority_pressure() -> dict:
    try:
        from scripts.agent.agent_router_state import read_state
        from scripts.agent.continuity_contract import build_continuity_contract
    except Exception:
        return {}
    try:
        state = read_state()
    except Exception:
        return {}
    if not isinstance(state, dict):
        return {}
    contract = build_continuity_contract(
        state_snapshot=state,
        task_context=str(state.get("task_context") or ""),
    )
    return {
        "failure_primary": str(((contract.get("failure_taxonomy") or {}).get("primary")) or ""),
        "pressure_level": str(((contract.get("capability_pressure") or {}).get("pressure_level")) or ""),
        "task_contract_ready": bool((contract.get("task_contract") or {}).get("acceptance_ready")),
    }


def _task_bias_sort_key(task: dict, planning_bias: dict, runtime_pressure: dict | None = None) -> tuple:
    mode = str((planning_bias or {}).get("mode", "") or "")
    runtime_pressure = dict(runtime_pressure or {})
    risk = _RISK_ORDER.get(str(task.get("risk_level", "medium") or "medium"), 1)
    title = str(task.get("title", "") or "").lower()
    description = str(task.get("description", "") or "").lower()
    task_type = str(task.get("type", "task") or "task").lower()
    is_experiment = task_type == "experiment" or "experiment" in title or "实验" in title or "实验" in description
    safety_pressure = 0
    if runtime_pressure.get("pressure_level") == "high":
        safety_pressure += 1
    if runtime_pressure.get("failure_primary") in {"contract", "deploy", "browser_bridge"}:
        safety_pressure += 1
    if runtime_pressure.get("task_contract_ready") is False:
        safety_pressure += 1
    if safety_pressure:
        return (0 if task_type == "milestone" else 1, 1 if is_experiment else 0, risk, title)
    if mode == "conservative":
        return (risk, 1 if is_experiment else 0, title)
    if mode == "exploratory":
        return (0 if is_experiment else 1, risk, title)
    if mode == "committed_guarded":
        return (0 if task_type == "milestone" else 1, risk, title)
    return (risk, title)


# ── 校验 ─────────────────────────────────────────────


def validate_dag(graph: dict) -> dict:
    """校验 DAG：无环、无孤立节点、里程碑覆盖关键路径。"""
    tasks = graph.get("tasks", [])
    task_ids = {t["id"] for t in tasks}
    errors = []

    for t in tasks:
        for dep in t.get("depends_on", []):
            if dep not in task_ids:
                errors.append(f"任务 {t['id']} 依赖不存在的任务 {dep}")

    if _has_cycle(tasks):
        errors.append("DAG 中检测到环")

    milestone_ids = {t["id"] for t in tasks if t.get("type") == "milestone"}
    non_milestone = [t for t in tasks if t.get("type") != "milestone"]
    orphan_tasks = [
        t["id"]
        for t in non_milestone
        if not any(t["id"] in m.get("depends_on", []) for m in tasks if m.get("type") == "milestone")
        and not any(t["id"] in other.get("depends_on", []) for other in tasks if other["id"] != t["id"])
    ]

    has_milestones = len(milestone_ids) > 0
    task_count = len(non_milestone)

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "task_count": len(tasks),
        "milestone_count": len(milestone_ids),
        "has_milestones": has_milestones,
        "warnings": (
            [f"发现 {len(orphan_tasks)} 个末端任务无里程碑覆盖: {orphan_tasks[:3]}"]
            if orphan_tasks and has_milestones
            else []
        ),
    }


def _has_cycle(tasks: list) -> bool:
    """Kahn's algorithm 检测是否有环。"""
    adj = {t["id"]: [] for t in tasks}
    in_degree = {t["id"]: 0 for t in tasks}
    for t in tasks:
        for dep in t.get("depends_on", []):
            if dep in adj:
                adj[dep].append(t["id"])
                in_degree[t["id"]] += 1

    queue = deque(tid for tid, deg in in_degree.items() if deg == 0)
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for neighbor in adj[node]:
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                queue.append(neighbor)

    return visited != len(tasks)


# ── 命令实现 ─────────────────────────────────────────


def cmd_create(goal: str, tasks_file: str | None = None):
    """创建新的任务图谱。"""
    graph_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]

    tasks = []
    if tasks_file:
        tf = Path(tasks_file)
        if tf.exists():
            tasks = json.loads(tf.read_text(encoding="utf-8"))
            if isinstance(tasks, dict) and "tasks" in tasks:
                tasks = tasks["tasks"]
        else:
            print(json.dumps({"ok": False, "error": f"任务文件不存在: {tasks_file}"}, ensure_ascii=False))
            sys.exit(1)

    # 为每个任务设置默认状态；解析 trigger 字段（Wave 48）
    for t in tasks:
        if "status" not in t:
            t["status"] = "pending"
        # trigger: {type: "manual"|"event"|"schedule", event_source?: str, cron?: str}
        if "trigger" not in t:
            t["trigger"] = {"type": "manual"}

    graph = {
        "graph_id": graph_id,
        "goal": goal,
        "status": "active",
        "created_at": _now(),
        "updated_at": _now(),
        "tasks": tasks,
        "contracts": [],
        "metadata": {
            "created_by": "task_planner",
            "version": "1.0",
        },
    }

    if tasks:
        v = validate_dag(graph)
        if not v["ok"]:
            graph["validation_errors"] = v["errors"]

    _save_graph(graph)
    contracts_dir = TASK_GRAPH_DIR / graph_id / "contracts"
    contracts_dir.mkdir(parents=True, exist_ok=True)

    result = {
        "ok": True,
        "action": "create",
        "graph_id": graph_id,
        "goal": goal,
        "task_count": len(tasks),
    }
    if tasks:
        result["validation"] = validate_dag(graph)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_status(graph_id: str | None = None):
    """查看任务图谱状态。"""
    graph = _get_graph(graph_id)
    tasks = graph.get("tasks", [])

    counts = {"pending": 0, "in_progress": 0, "completed": 0, "failed": 0, "skipped": 0}
    for t in tasks:
        s = t.get("status", "pending")
        counts[s] = counts.get(s, 0) + 1

    total = len(tasks)
    done = counts["completed"]
    progress_pct = round(done / total * 100, 1) if total > 0 else 0

    bar_len = 20
    filled = int(bar_len * done / total) if total > 0 else 0
    bar = "■" * filled + "□" * (bar_len - filled)

    in_progress = [t for t in tasks if t.get("status") == "in_progress"]
    next_tasks = _get_next_tasks(tasks)

    result = {
        "ok": True,
        "action": "status",
        "graph_id": graph["graph_id"],
        "goal": graph.get("goal", "?"),
        "status": graph.get("status", "?"),
        "progress": f"[{bar}] {done}/{total} ({progress_pct}%)",
        "counts": counts,
        "in_progress": [
            {"id": t["id"], "title": t.get("title", "?"), "agent": t.get("agent", "?")} for t in in_progress
        ],
        "next_available": [
            {"id": t["id"], "title": t.get("title", "?"), "agent": t.get("agent", "?")} for t in next_tasks[:3]
        ],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_complete(task_id: str, graph_id: str | None = None):
    """标记任务完成。"""
    graph = _get_graph(graph_id)
    task = _find_task(graph, task_id)
    if not task:
        print(json.dumps({"ok": False, "error": f"任务不存在: {task_id}"}, ensure_ascii=False))
        sys.exit(1)

    task["status"] = "completed"
    task["completed_at"] = _now()

    unlocked = _get_newly_unlocked(graph["tasks"], task_id)

    all_done = all(t.get("status") in ("completed", "skipped") for t in graph["tasks"])
    if all_done:
        graph["status"] = "completed"
        graph["completed_at"] = _now()

    # ADR-0206 D2: 更新屏障和 fork group 状态
    newly_satisfied_barriers = _update_barriers(graph)
    newly_completed_forks = _update_fork_groups(graph)

    # ADR-0206 D2: 自动保存断点
    _save_checkpoint(graph)

    _save_graph(graph)

    result = {
        "ok": True,
        "action": "complete",
        "task_id": task_id,
        "graph_status": graph["status"],
        "unlocked": [{"id": t["id"], "title": t.get("title", "?"), "agent": t.get("agent", "?")} for t in unlocked],
    }
    if newly_satisfied_barriers:
        result["barriers_satisfied"] = newly_satisfied_barriers
    if newly_completed_forks:
        result["forks_completed"] = newly_completed_forks
    if all_done:
        result["graph_completed"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_fail(task_id: str, graph_id: str | None = None):
    """标记任务失败。"""
    graph = _get_graph(graph_id)
    task = _find_task(graph, task_id)
    if not task:
        print(json.dumps({"ok": False, "error": f"任务不存在: {task_id}"}, ensure_ascii=False))
        sys.exit(1)

    task["status"] = "failed"
    task["failed_at"] = _now()
    _save_graph(graph)

    result = {
        "ok": True,
        "action": "fail",
        "task_id": task_id,
        "hint": "可通过 add-task 添加修复任务，或手动重置状态",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _got_rank(graph: dict, next_tasks: list) -> list:
    """用 think_tool GoT 推理来排序下个任务。

    思路：
    - 将任务图的 goal + 任务拓扑 构造为 GoT suggest 的 problem
    - think_tool 返回的推理节点按置信度排序
    - 若 GoT 不可用（无 embedding 等），安全降级为原始顺序
    """
    try:
        from scripts.thinking.think_tool import _load_thought_graph, _save_thought_graph
        import json, uuid
    except ImportError:
        return next_tasks

    goal = graph.get("goal", "")
    if not goal:
        return next_tasks

    # 构造拓扑描述
    task_descs = []
    for t in next_tasks:
        deps = ", ".join(t.get("depends_on", [])) or "无依赖"
        task_descs.append(f"{t['id']}: {t.get('title','')} (依赖: {deps})")

    problem = (
        f"任务图谱目标: {goal}\\n"
        f"下一步候选: {' | '.join(task_descs[:5])}\\n"
        f"请推理哪个任务应先执行，并给出置信度。"
    )

    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, str(BASE / "scripts/thinking/think_tool.py"),
             "suggest", "--problem", problem, "--got"],
            capture_output=True, text=True, timeout=30,
            cwd=str(BASE), encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            return next_tasks
        output = result.stdout.strip()
        if not output:
            return next_tasks
        # 解析 suggest --got 输出；若含置信度排序则应用
        try:
            suggestion = json.loads(output)
            ranked = suggestion.get("ranked", []) if isinstance(suggestion, dict) else []
            if ranked:
                # 按 GoT 给出的排序优先级重新排列
                got_order = {r.get("id", ""): i for i, r in enumerate(ranked)}
                scored_tasks = []
                for t in next_tasks:
                    pos = got_order.get(t["id"])
                    if pos is not None:
                        scored_tasks.append((pos, t))
                    else:
                        scored_tasks.append((999, t))
                scored_tasks.sort(key=lambda x: x[0])
                return [t for _, t in scored_tasks]
        except (json.JSONDecodeError, TypeError):
            pass
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass

    return next_tasks


def cmd_next(graph_id: str | None = None, got: bool = False):
    """获取下一个可执行的任务。"""
    graph = _get_graph(graph_id)
    tasks = graph.get("tasks", [])
    next_tasks = _get_next_tasks(tasks)
    planning_bias = _read_planning_emotion_bias()
    runtime_pressure = _read_runtime_priority_pressure()

    # ADR-0206 D2: 屏障过滤 — 移除被未满足屏障阻塞的任务
    next_tasks = [t for t in next_tasks if _check_barrier_satisfied(graph, t)]

    if got and next_tasks:
        next_tasks = _got_rank(graph, next_tasks)

    if planning_bias:
        next_tasks = sorted(next_tasks, key=lambda item: _task_bias_sort_key(item, planning_bias, runtime_pressure))
    elif runtime_pressure:
        next_tasks = sorted(next_tasks, key=lambda item: _task_bias_sort_key(item, {}, runtime_pressure))

    if not next_tasks:
        all_done = all(t.get("status") in ("completed", "skipped", "failed") for t in tasks)
        if all_done:
            print(
                json.dumps(
                    {"ok": True, "action": "next", "done": True, "message": "所有任务已完成"}, ensure_ascii=False
                )
            )
        else:
            blocked = [t for t in tasks if t.get("status") == "pending"]
            print(
                json.dumps(
                    {
                        "ok": True,
                        "action": "next",
                        "done": False,
                        "blocked": True,
                        "blocked_count": len(blocked),
                        "message": f"{len(blocked)} 个任务被依赖阻塞",
                    },
                    ensure_ascii=False,
                )
            )
        return

    task = next_tasks[0]

    # Wave 48: governance_gate — 治理分 <80 且任务 risk_level 为 high 时阻塞
    sys_state_path = BASE / "data" / "agent_inbox" / "system_state.json"
    if sys_state_path.exists():
        try:
            sys_state = json.loads(sys_state_path.read_text(encoding="utf-8"))
            gov_score = sys_state.get("governance_score")
            task_risk = task.get("risk_level", "low")
            if gov_score is not None and gov_score < 80 and task_risk == "high":
                print(
                    json.dumps(
                        {
                            "ok": True,
                            "action": "next",
                            "blocked": True,
                            "reason": "governance_score_low",
                            "score": gov_score,
                            "task_id": task["id"],
                            "message": f"治理分 {gov_score} < 80，高风险任务需先修复治理",
                        },
                        ensure_ascii=False,
                    )
                )
                return
        except (json.JSONDecodeError, OSError):
            pass
    task["status"] = "in_progress"
    task["started_at"] = _now()
    _save_graph(graph)

    contract = _load_contract(graph["graph_id"], task["id"])

    result = {
        "ok": True,
        "action": "next",
        "graph_id": graph["graph_id"],
        "task": {
            "id": task["id"],
            "title": task.get("title", "?"),
            "description": task.get("description", ""),
            "agent": task.get("agent", "?"),
            "type": task.get("type", "task"),
            "acceptance_criteria": task.get("acceptance_criteria", []),
            "trigger": task.get("trigger", {"type": "manual"}),
        },
        "remaining": len([t for t in tasks if t.get("status") == "pending"]),
        "queue": [{"id": t["id"], "title": t.get("title", "?"), "agent": t.get("agent", "?")} for t in next_tasks[1:4]],
    }
    if planning_bias:
        result["planning_bias"] = planning_bias
    if runtime_pressure:
        result["runtime_pressure"] = runtime_pressure
    if contract:
        result["contract"] = contract
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_add_task(graph_id: str, task_json: str):
    """向图谱添加任务。"""
    graph = _get_graph(graph_id)
    try:
        task = json.loads(task_json)
    except json.JSONDecodeError:
        print(json.dumps({"ok": False, "error": "无效的JSON"}, ensure_ascii=False))
        sys.exit(1)

    if "id" not in task:
        task["id"] = f"T{len(graph['tasks']) + 1:03d}"
    if "status" not in task:
        task["status"] = "pending"
    if "trigger" not in task:
        task["trigger"] = {"type": "manual"}

    graph["tasks"].append(task)

    v = validate_dag(graph)
    _save_graph(graph)

    result = {
        "ok": True,
        "action": "add_task",
        "task_id": task["id"],
        "total_tasks": len(graph["tasks"]),
        "validation": v,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_list():
    """列出所有任务图谱。"""
    if not TASK_GRAPH_DIR.exists():
        print(json.dumps({"ok": True, "action": "list", "graphs": []}, ensure_ascii=False))
        return

    graphs = []
    for d in sorted(TASK_GRAPH_DIR.iterdir()):
        if d.is_dir() and (d / "graph.json").exists():
            g = json.loads((d / "graph.json").read_text(encoding="utf-8"))
            tasks = g.get("tasks", [])
            done = sum(1 for t in tasks if t.get("status") == "completed")
            graphs.append(
                {
                    "graph_id": g["graph_id"],
                    "goal": g.get("goal", "?"),
                    "status": g.get("status", "?"),
                    "tasks": f"{done}/{len(tasks)}",
                    "created_at": g.get("created_at", "?"),
                }
            )

    print(
        json.dumps({"ok": True, "action": "list", "count": len(graphs), "graphs": graphs}, ensure_ascii=False, indent=2)
    )


def cmd_validate(graph_id: str | None = None):
    """校验图谱。"""
    graph = _get_graph(graph_id)
    v = validate_dag(graph)
    v["graph_id"] = graph["graph_id"]
    print(json.dumps(v, ensure_ascii=False, indent=2))


def cmd_generate_contract(graph_id: str, task_id: str):
    """为跨前后端任务生成接口契约卡。"""
    graph = _get_graph(graph_id)
    task = _find_task(graph, task_id)
    if not task:
        print(json.dumps({"ok": False, "error": f"任务不存在: {task_id}"}, ensure_ascii=False))
        sys.exit(1)

    contract = {
        "task_id": task_id,
        "title": task.get("title", ""),
        "generated_at": _now(),
        "api_endpoint": "",
        "method": "POST",
        "request_schema": {},
        "response_schema": {},
        "frontend_component": "",
        "backend_handler": "",
        "notes": "",
    }

    for key in (
        "api_endpoint",
        "method",
        "request_schema",
        "response_schema",
        "frontend_component",
        "backend_handler",
        "notes",
    ):
        if key in task:
            contract[key] = task[key]

    contracts_dir = TASK_GRAPH_DIR / graph_id / "contracts"
    contracts_dir.mkdir(parents=True, exist_ok=True)
    contract_path = contracts_dir / f"{task_id}.json"
    contract_payload = json.dumps(contract, ensure_ascii=False, indent=2)
    if _dual_write_data_json is not None:
        _dual_write_data_json(f"task_graph/{graph_id}/contracts/{task_id}.json", contract_payload)
    else:
        contract_path.write_text(contract_payload, encoding="utf-8")

    if "contracts" not in graph:
        graph["contracts"] = []
    if task_id not in graph["contracts"]:
        graph["contracts"].append(task_id)
    _save_graph(graph)

    result = {
        "ok": True,
        "action": "generate_contract",
        "task_id": task_id,
        "contract_path": str(contract_path.relative_to(BASE)),
        "contract": contract,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_completeness_check(goal: str):
    """信息完备性检查——鸿雁规划前的主动提问协议。
    检查目标描述是否包含四维信息：功能目标、交互流程、数据模型、约束条件。
    """
    dimensions = {
        "functional_goal": {
            "label": "功能目标（谁用？做什么？）",
            "keywords": ["用户", "功能", "目标", "需求", "场景", "角色"],
            "found": False,
        },
        "interaction_flow": {
            "label": "交互流程（怎么触发？看到什么？）",
            "keywords": ["流程", "步骤", "交互", "触发", "页面", "界面", "点击", "输入", "展示"],
            "found": False,
        },
        "data_model": {
            "label": "数据模型（存什么？怎么存？）",
            "keywords": ["数据", "字段", "表", "模型", "存储", "格式", "schema", "结构"],
            "found": False,
        },
        "constraints": {
            "label": "约束条件（性能？安全？兼容？）",
            "keywords": ["性能", "安全", "兼容", "限制", "约束", "不超过", "必须", "禁止"],
            "found": False,
        },
    }

    goal_lower = goal.lower()
    for dim_id, dim in dimensions.items():
        dim["found"] = any(kw in goal_lower for kw in dim["keywords"])

    complete_count = sum(1 for d in dimensions.values() if d["found"])
    is_complete = complete_count >= 3

    missing = [d["label"] for d in dimensions.values() if not d["found"]]

    questions = []
    if not dimensions["functional_goal"]["found"]:
        questions.append("这个功能是给谁用的？核心目标是什么？")
    if not dimensions["interaction_flow"]["found"]:
        questions.append("用户的操作流程是怎样的？从哪里触发？看到什么结果？")
    if not dimensions["data_model"]["found"]:
        questions.append("需要存储哪些数据？数据结构是什么样的？")
    if not dimensions["constraints"]["found"]:
        questions.append("有什么约束条件？（性能/安全/兼容性要求）")

    result = {
        "ok": True,
        "action": "completeness_check",
        "completeness": f"{complete_count}/4",
        "is_complete": is_complete,
        "missing_dimensions": missing,
        "suggested_questions": questions,
        "verdict": "信息充分，可进入任务分解" if is_complete else "信息不足，建议先问大王以下问题",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_milestone_governance(task_id: str, graph_id: str | None = None):
    """里程碑治理触发器：当里程碑任务完成时，触发批量治理。
    输出治理命令清单，供调用方执行。
    """
    graph = _get_graph(graph_id)
    task = _find_task(graph, task_id)
    if not task:
        print(json.dumps({"ok": False, "error": f"任务不存在: {task_id}"}, ensure_ascii=False))
        sys.exit(1)

    if task.get("type") != "milestone":
        print(
            json.dumps(
                {"ok": True, "action": "milestone_governance", "skipped": True, "reason": "非里程碑任务，跳过治理"},
                ensure_ascii=False,
            )
        )
        return

    completed_since_last = []
    for t in graph.get("tasks", []):
        if t.get("status") == "completed" and t.get("type") != "milestone":
            if t["id"] in task.get("depends_on", []):
                completed_since_last.append(t["id"])

    governance_commands = [
        "python scripts/governance/doc_governance_sync.py",
        "python scripts/search/build_all_indexes.py",
    ]

    result = {
        "ok": True,
        "action": "milestone_governance",
        "milestone_id": task_id,
        "milestone_title": task.get("title", "?"),
        "tasks_covered": completed_since_last,
        "governance_commands": governance_commands,
        "hint": "依次执行以上治理命令，然后用 agent_router.py route --agent ye-xiao 进行 git 提交",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


# ── 内部工具 ─────────────────────────────────────────


def _find_task(graph: dict, task_id: str) -> dict | None:
    for t in graph.get("tasks", []):
        if t["id"] == task_id:
            return t
    return None


def _get_next_tasks(tasks: list) -> list:
    """获取所有依赖已满足的 pending 任务（拓扑排序优先，屏障感知 ADR-0206 D2）。

    注意：此函数只看 tasks 列表。屏障检查在 cmd_next 中通过 _check_barrier_satisfied 完成。
    """
    completed_ids = {t["id"] for t in tasks if t.get("status") in ("completed", "skipped")}
    ready = []
    for t in tasks:
        if t.get("status") != "pending":
            continue
        deps = t.get("depends_on", [])
        if all(d in completed_ids for d in deps):
            ready.append(t)
    return ready


def _check_barrier_satisfied(graph: dict, task: dict) -> bool:
    """检查任务是否被未满足的屏障阻塞（ADR-0206 D2）。

    如果某个屏障的 required_tasks 包含当前任务依赖的任务，
    且屏障未满足，则该任务被阻塞。
    """
    barriers = graph.get("barriers", [])
    task_deps = set(task.get("depends_on", []))
    for barrier in barriers:
        if barrier.get("status") != "waiting":
            continue
        required = set(barrier.get("required_tasks", []))
        # 如果任务的依赖与屏障的 required_tasks 有交集，屏障未满足则阻塞
        if task_deps & required:
            return False
    return True


def _update_barriers(graph: dict) -> list:
    """更新所有屏障状态，返回新满足的屏障 ID 列表（ADR-0206 D2）。"""
    completed_ids = {t["id"] for t in graph.get("tasks", []) if t.get("status") in ("completed", "skipped")}
    newly_satisfied = []
    for barrier in graph.get("barriers", []):
        if barrier.get("status") == "waiting":
            required = barrier.get("required_tasks", [])
            if all(tid in completed_ids for tid in required):
                barrier["status"] = "satisfied"
                barrier["satisfied_at"] = _now()
                newly_satisfied.append(barrier["barrier_id"])
    return newly_satisfied


def _update_fork_groups(graph: dict) -> list:
    """更新所有 fork group 状态，返回新完成的 fork ID 列表（ADR-0206 D2）。"""
    newly_completed = []
    for fg in graph.get("fork_groups", []):
        if fg.get("status") == "all_completed":
            continue
        task_ids = fg.get("task_ids", [])
        all_done = all(
            _find_task(graph, tid) and _find_task(graph, tid).get("status") in ("completed", "skipped")
            for tid in task_ids
        )
        if all_done:
            fg["status"] = "all_completed"
            fg["completed_at"] = _now()
            newly_completed.append(fg["fork_id"])
    return newly_completed


def _get_newly_unlocked(tasks: list, just_completed_id: str) -> list:
    """获取因 just_completed_id 完成而新解锁的任务。"""
    completed_ids = {t["id"] for t in tasks if t.get("status") in ("completed", "skipped")}
    unlocked = []
    for t in tasks:
        if t.get("status") != "pending":
            continue
        deps = t.get("depends_on", [])
        if just_completed_id in deps and all(d in completed_ids for d in deps):
            unlocked.append(t)
    return unlocked


def _load_contract(graph_id: str, task_id: str) -> dict | None:
    contract_path = TASK_GRAPH_DIR / graph_id / "contracts" / f"{task_id}.json"
    if contract_path.exists():
        return json.loads(contract_path.read_text(encoding="utf-8"))
    return None


# ── ADR-0206 D2: DAG 断点恢复 + Fork/Join ──────────


def _save_checkpoint(graph: dict) -> Path:
    """保存 DAG 执行断点到 checkpoint.json（ADR-0206 D2）。

    断点内容：已完成/进行中/失败任务集合 + 当前时间戳。
    存储位置：data/task_graph/{graph_id}/checkpoint.json
    """
    graph_id = graph["graph_id"]
    graph_dir = TASK_GRAPH_DIR / graph_id
    graph_dir.mkdir(parents=True, exist_ok=True)

    tasks = graph.get("tasks", [])
    checkpoint = {
        "graph_id": graph_id,
        "saved_at": _now(),
        "schema_version": "v1",
        "goal": graph.get("goal", ""),
        "graph_status": graph.get("status", "active"),
        "task_states": {
            t["id"]: {
                "status": t.get("status", "pending"),
                "started_at": t.get("started_at"),
                "completed_at": t.get("completed_at"),
                "failed_at": t.get("failed_at"),
            }
            for t in tasks
        },
        "barriers": graph.get("barriers", []),
        "fork_groups": graph.get("fork_groups", []),
        "counts": {
            "pending": sum(1 for t in tasks if t.get("status") == "pending"),
            "in_progress": sum(1 for t in tasks if t.get("status") == "in_progress"),
            "completed": sum(1 for t in tasks if t.get("status") == "completed"),
            "failed": sum(1 for t in tasks if t.get("status") == "failed"),
        },
    }

    path = graph_dir / "checkpoint.json"
    payload = json.dumps(checkpoint, ensure_ascii=False, indent=2)
    if _dual_write_data_json is not None:
        _dual_write_data_json(f"task_graph/{graph_id}/checkpoint.json", payload)
    else:
        path.write_text(payload, encoding="utf-8")
    return path


def _load_checkpoint(graph_id: str) -> dict | None:
    """加载 DAG 执行断点。"""
    path = TASK_GRAPH_DIR / graph_id / "checkpoint.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def cmd_checkpoint(graph_id: str | None = None):
    """手动保存当前 DAG 断点。"""
    graph = _get_graph(graph_id)
    path = _save_checkpoint(graph)
    tasks = graph.get("tasks", [])
    result = {
        "ok": True,
        "action": "checkpoint",
        "graph_id": graph["graph_id"],
        "checkpoint_path": str(path),
        "counts": {
            "pending": sum(1 for t in tasks if t.get("status") == "pending"),
            "in_progress": sum(1 for t in tasks if t.get("status") == "in_progress"),
            "completed": sum(1 for t in tasks if t.get("status") == "completed"),
            "failed": sum(1 for t in tasks if t.get("status") == "failed"),
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_recover(graph_id: str | None = None):
    """从断点恢复 DAG 状态（ADR-0206 D2）。

    恢复策略：
    1. 加载 checkpoint.json
    2. 将 in_progress 任务重置为 pending（因为中断意味着未完成）
    3. completed/failed 状态保持不变
    4. 恢复 barriers 和 fork_groups
    5. 输出恢复摘要
    """
    gid = graph_id
    if not gid:
        g = _find_latest_graph()
        if not g:
            print(json.dumps({"ok": False, "error": "无活跃任务图谱"}, ensure_ascii=False))
            sys.exit(1)
        gid = g["graph_id"]

    checkpoint = _load_checkpoint(gid)
    if not checkpoint:
        print(json.dumps({"ok": False, "error": f"无断点文件: {gid}"}, ensure_ascii=False))
        sys.exit(1)

    graph = _load_graph(gid)
    if not graph:
        print(json.dumps({"ok": False, "error": f"图谱不存在: {gid}"}, ensure_ascii=False))
        sys.exit(1)

    task_states = checkpoint.get("task_states", {})
    recovered = {"pending": 0, "in_progress_reset": 0, "completed_kept": 0, "failed_kept": 0}

    for t in graph.get("tasks", []):
        saved = task_states.get(t["id"])
        if not saved:
            continue
        old_status = saved.get("status", "pending")
        if old_status == "in_progress":
            # 中断恢复：in_progress → pending（需要重新执行）
            t["status"] = "pending"
            t.pop("started_at", None)
            recovered["in_progress_reset"] += 1
        elif old_status == "completed":
            t["status"] = "completed"
            if saved.get("completed_at"):
                t["completed_at"] = saved["completed_at"]
            recovered["completed_kept"] += 1
        elif old_status == "failed":
            t["status"] = "failed"
            if saved.get("failed_at"):
                t["failed_at"] = saved["failed_at"]
            recovered["failed_kept"] += 1
        else:
            t["status"] = "pending"
            recovered["pending"] += 1

    # 恢复 barriers 和 fork_groups
    if "barriers" in checkpoint:
        graph["barriers"] = checkpoint["barriers"]
    if "fork_groups" in checkpoint:
        graph["fork_groups"] = checkpoint["fork_groups"]

    # 重新计算图谱状态
    all_done = all(t.get("status") in ("completed", "skipped") for t in graph["tasks"])
    graph["status"] = "completed" if all_done else "active"

    _save_graph(graph)

    next_tasks = _get_next_tasks(graph["tasks"])
    result = {
        "ok": True,
        "action": "recover",
        "graph_id": gid,
        "recovered_from": checkpoint.get("saved_at", "?"),
        "recovery": recovered,
        "graph_status": graph["status"],
        "next_available": [
            {"id": t["id"], "title": t.get("title", "?"), "agent": t.get("agent", "?")}
            for t in next_tasks[:5]
        ],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_fork(graph_id: str, task_ids_str: str):
    """创建并行分支组（ADR-0206 D2）。

    fork 将多个任务标记为可并行执行，它们共享同一父节点的依赖。
    fork_group 记录在 graph.fork_groups 中。

    CLI: python task_planner.py fork --graph-id <id> --tasks "T001,T002,T003"
    """
    graph = _get_graph(graph_id)
    task_ids = [tid.strip() for tid in task_ids_str.split(",") if tid.strip()]

    # 验证所有任务存在且为 pending
    errors = []
    for tid in task_ids:
        task = _find_task(graph, tid)
        if not task:
            errors.append(f"任务不存在: {tid}")
        elif task.get("status") not in ("pending", None):
            errors.append(f"任务 {tid} 状态不是 pending: {task.get('status')}")

    if errors:
        print(json.dumps({"ok": False, "error": "fork 失败", "details": errors}, ensure_ascii=False))
        sys.exit(1)

    # 创建 fork group
    fork_id = f"fork_{uuid.uuid4().hex[:8]}"
    fork_group = {
        "fork_id": fork_id,
        "task_ids": task_ids,
        "created_at": _now(),
        "status": "active",  # active → all_dispatched → all_completed
    }

    if "fork_groups" not in graph:
        graph["fork_groups"] = []
    graph["fork_groups"].append(fork_group)

    # 标记任务为 fork 成员
    for tid in task_ids:
        task = _find_task(graph, tid)
        if task:
            task["fork_id"] = fork_id

    _save_graph(graph)

    result = {
        "ok": True,
        "action": "fork",
        "fork_id": fork_id,
        "task_ids": task_ids,
        "graph_id": graph["graph_id"],
        "hint": f"已创建并行分支 {fork_id}，包含 {len(task_ids)} 个任务",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_join(graph_id: str, task_ids_str: str, barrier_name: str = ""):
    """创建汇聚屏障（ADR-0206 D2）。

    join 创建一个屏障，要求指定的所有任务完成后，屏障后的任务才能执行。
    屏障通过在目标任务的 depends_on 中添加屏障标记实现。

    CLI: python task_planner.py join --graph-id <id> --tasks "T001,T002" [--name "phase1_done"]
    """
    graph = _get_graph(graph_id)
    task_ids = [tid.strip() for tid in task_ids_str.split(",") if tid.strip()]

    # 验证所有任务存在
    errors = []
    for tid in task_ids:
        if not _find_task(graph, tid):
            errors.append(f"任务不存在: {tid}")
    if errors:
        print(json.dumps({"ok": False, "error": "join 失败", "details": errors}, ensure_ascii=False))
        sys.exit(1)

    # 创建屏障
    barrier_id = barrier_name or f"barrier_{uuid.uuid4().hex[:8]}"
    barrier = {
        "barrier_id": barrier_id,
        "required_tasks": task_ids,
        "created_at": _now(),
        "status": "waiting",  # waiting → satisfied
    }

    if "barriers" not in graph:
        graph["barriers"] = []
    graph["barriers"].append(barrier)

    # 检查屏障是否已满足
    completed_ids = {t["id"] for t in graph["tasks"] if t.get("status") in ("completed", "skipped")}
    if all(tid in completed_ids for tid in task_ids):
        barrier["status"] = "satisfied"
        barrier["satisfied_at"] = _now()

    _save_graph(graph)

    result = {
        "ok": True,
        "action": "join",
        "barrier_id": barrier_id,
        "required_tasks": task_ids,
        "barrier_status": barrier["status"],
        "graph_id": graph["graph_id"],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


@binds(agent="hong-yan", pipeline="planning_brain", kg_node="task_planner")
def main():
    parser = argparse.ArgumentParser(description="任务图谱管理器")
    sub = parser.add_subparsers(dest="command")

    create_p = sub.add_parser("create", help="创建任务图谱")
    create_p.add_argument("--goal", required=True, help="目标描述")
    create_p.add_argument("--tasks-file", default=None, help="任务列表JSON文件")

    status_p = sub.add_parser("status", help="查看状态")
    status_p.add_argument("--graph-id", default=None)

    complete_p = sub.add_parser("complete", help="标记任务完成")
    complete_p.add_argument("--task", required=True, help="任务ID")
    complete_p.add_argument("--graph-id", default=None)

    fail_p = sub.add_parser("fail", help="标记任务失败")
    fail_p.add_argument("--task", required=True, help="任务ID")
    fail_p.add_argument("--graph-id", default=None)

    next_p = sub.add_parser("next", help="获取下一个任务")
    next_p.add_argument("--graph-id", default=None)
    next_p.add_argument("--got", action="store_true", help="启用 GoT 图式推理来排序任务")

    add_p = sub.add_parser("add-task", help="添加任务")
    add_p.add_argument("--graph-id", required=True)
    add_p.add_argument("--task", required=True, help="任务JSON")

    sub.add_parser("list", help="列出所有图谱")

    validate_p = sub.add_parser("validate", help="校验图谱")
    validate_p.add_argument("--graph-id", default=None)

    contract_p = sub.add_parser("generate-contract", help="生成接口契约卡")
    contract_p.add_argument("--graph-id", required=True)
    contract_p.add_argument("--task", required=True, help="任务ID")

    check_p = sub.add_parser("completeness-check", help="信息完备性检查")
    check_p.add_argument("--goal", required=True, help="目标描述文本")

    mg_p = sub.add_parser("milestone-governance", help="里程碑治理触发")
    mg_p.add_argument("--task", required=True, help="里程碑任务ID")
    mg_p.add_argument("--graph-id", default=None)

    # ADR-0206 D2: DAG 断点恢复 + Fork/Join
    checkpoint_p = sub.add_parser("checkpoint", help="保存 DAG 断点")
    checkpoint_p.add_argument("--graph-id", default=None)

    recover_p = sub.add_parser("recover", help="从断点恢复 DAG")
    recover_p.add_argument("--graph-id", default=None)

    fork_p = sub.add_parser("fork", help="创建并行分支组")
    fork_p.add_argument("--graph-id", required=True)
    fork_p.add_argument("--tasks", required=True, help="逗号分隔的任务ID列表")

    join_p = sub.add_parser("join", help="创建汇聚屏障")
    join_p.add_argument("--graph-id", required=True)
    join_p.add_argument("--tasks", required=True, help="逗号分隔的任务ID列表")
    join_p.add_argument("--name", default="", help="屏障名称（可选）")

    args = parser.parse_args()

    if args.command == "create":
        cmd_create(args.goal, args.tasks_file)
    elif args.command == "status":
        cmd_status(args.graph_id)
    elif args.command == "complete":
        cmd_complete(args.task, args.graph_id)
    elif args.command == "fail":
        cmd_fail(args.task, args.graph_id)
    elif args.command == "next":
        cmd_next(args.graph_id, got=getattr(args, "got", False))
    elif args.command == "add-task":
        cmd_add_task(args.graph_id, args.task)
    elif args.command == "list":
        cmd_list()
    elif args.command == "validate":
        cmd_validate(getattr(args, "graph_id", None))
    elif args.command == "generate-contract":
        cmd_generate_contract(args.graph_id, args.task)
    elif args.command == "completeness-check":
        cmd_completeness_check(args.goal)
    elif args.command == "milestone-governance":
        cmd_milestone_governance(args.task, getattr(args, "graph_id", None))
    elif args.command == "checkpoint":
        cmd_checkpoint(getattr(args, "graph_id", None))
    elif args.command == "recover":
        cmd_recover(getattr(args, "graph_id", None))
    elif args.command == "fork":
        cmd_fork(args.graph_id, args.tasks)
    elif args.command == "join":
        cmd_join(args.graph_id, args.tasks, args.name)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
