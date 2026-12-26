"""
GAP-04: 目标驱动模型 — 大王设定高层目标，AI 自主拆解执行验收。

从指令驱动("改这个")升级为目标驱动("响应时间 < 200ms")。
AI 自动拆解子任务 → 多轮自主执行 → 逐个验收 → 汇报。
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("king_console.goal_driven")


def _asdict_enum_safe(obj) -> dict:
    """dataclass → dict，安全处理 Enum 字段。"""
    from dataclasses import asdict
    return json.loads(json.dumps(asdict(obj), default=lambda o: o.value if isinstance(o, Enum) else str(o)))

BASE_DIR = Path(__file__).resolve().parent.parent
GOALS_DIR = BASE_DIR / "data" / "goals"


class GoalStatus(str, Enum):
    PENDING = "pending"
    DECOMPOSING = "decomposing"
    IN_PROGRESS = "in_progress"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class SubTask:
    id: str
    description: str
    agent_hint: str = ""
    success_criteria: str = ""
    status: TaskStatus = TaskStatus.PENDING
    result: str = ""
    duration_ms: int = 0


@dataclass
class Goal:
    id: str
    description: str
    constraints: List[str] = field(default_factory=list)
    success_metrics: List[str] = field(default_factory=list)
    tasks: List[SubTask] = field(default_factory=list)
    status: GoalStatus = GoalStatus.PENDING
    created_at: float = field(default_factory=time.time)
    progress: float = 0.0
    report: str = ""


class GoalDrivenEngine:
    """目标驱动引擎：目标分解 → 逐项执行 → 验收。"""

    def __init__(self):
        GOALS_DIR.mkdir(parents=True, exist_ok=True)
        self._active_goal: Optional[Goal] = None

    def create_goal(
        self,
        description: str,
        constraints: Optional[List[str]] = None,
        success_metrics: Optional[List[str]] = None,
    ) -> Goal:
        goal_id = f"goal_{int(time.time())}"
        goal = Goal(
            id=goal_id,
            description=description,
            constraints=constraints or [],
            success_metrics=success_metrics or [],
        )
        self._active_goal = goal
        self._save_goal(goal)
        return goal

    def decompose(
        self,
        goal: Goal,
        call_model: Callable[[str], str],
    ) -> Goal:
        """用 AI 将目标分解为可执行子任务。"""
        goal.status = GoalStatus.DECOMPOSING

        prompt = (
            f"你是 SIQQIS_CORE 任务分解引擎。将以下目标分解为具体可执行的子任务。\n\n"
            f"## 目标\n{goal.description}\n\n"
        )
        if goal.constraints:
            prompt += f"## 约束\n" + "\n".join(f"- {c}" for c in goal.constraints) + "\n\n"
        if goal.success_metrics:
            prompt += f"## 成功度量\n" + "\n".join(f"- {m}" for m in goal.success_metrics) + "\n\n"
        prompt += (
            "请输出 JSON 数组（严格 JSON，无注释）：\n"
            '[{"id": "t1", "description": "...", "agent_hint": "智能体提示", '
            '"success_criteria": "验收标准"}]\n'
            "子任务数量 2-8 个，按执行顺序排列。"
        )

        raw = call_model(prompt)
        tasks = self._parse_tasks(raw)
        goal.tasks = tasks
        goal.status = GoalStatus.IN_PROGRESS
        self._save_goal(goal)
        return goal

    def execute_next(
        self,
        goal: Goal,
        thinking_loop_runner: Callable[[str, str], Dict[str, Any]],
        on_event: Optional[Callable] = None,
    ) -> Optional[SubTask]:
        """执行下一个待完成的子任务。"""
        emit = on_event or (lambda e: None)
        task = next((t for t in goal.tasks if t.status == TaskStatus.PENDING), None)
        if task is None:
            return None

        task.status = TaskStatus.RUNNING
        start = time.time()

        emit({"type": "goal_progress", "task_id": task.id,
              "description": task.description, "status": "running"})

        try:
            result = thinking_loop_runner(task.description, task.agent_hint)
            task.result = result.get("response", "")[:500]
            task.status = TaskStatus.DONE if result.get("ok") else TaskStatus.FAILED
        except Exception as e:
            task.result = str(e)
            task.status = TaskStatus.FAILED

        task.duration_ms = int((time.time() - start) * 1000)
        self._update_progress(goal)
        self._save_goal(goal)

        emit({"type": "goal_progress", "task_id": task.id,
              "status": task.status.value, "duration_ms": task.duration_ms})
        return task

    def run_all(
        self,
        goal: Goal,
        thinking_loop_runner: Callable[[str, str], Dict[str, Any]],
        on_event: Optional[Callable] = None,
        require_confirm: bool = True,
    ) -> Goal:
        """逐个执行所有子任务直到完成或失败。"""
        emit = on_event or (lambda e: None)

        while True:
            task = self.execute_next(goal, thinking_loop_runner, on_event)
            if task is None:
                break
            if task.status == TaskStatus.FAILED:
                logger.warning("子任务 %s 失败，暂停目标", task.id)
                goal.status = GoalStatus.PAUSED
                self._save_goal(goal)
                emit({"type": "goal_paused", "failed_task": task.id,
                      "reason": task.result})
                return goal

        goal.status = GoalStatus.VERIFYING
        self._save_goal(goal)
        return goal

    def verify(self, goal: Goal, call_model: Callable[[str], str]) -> Goal:
        """验收目标是否达成。"""
        task_results = "\n".join(
            f"- [{t.status.value}] {t.description}: {(t.result or '')[:100]}"
            for t in goal.tasks
        )
        prompt = (
            f"验收以下目标是否达成：\n\n"
            f"目标：{goal.description}\n"
            f"成功度量：{', '.join(goal.success_metrics)}\n\n"
            f"子任务执行结果：\n{task_results}\n\n"
            f"请判断：目标是否达成？输出 JSON："
            f'{{"achieved": true/false, "report": "验收报告"}}'
        )
        raw = call_model(prompt)
        try:
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                result = json.loads(raw[start:end])
                goal.report = result.get("report", "")
                goal.status = (
                    GoalStatus.COMPLETED if result.get("achieved") else GoalStatus.FAILED
                )
        except (json.JSONDecodeError, KeyError):
            goal.report = raw[:500]
            goal.status = GoalStatus.FAILED

        self._save_goal(goal)
        return goal

    def get_status(self, goal: Goal) -> Dict[str, Any]:
        return {
            "id": goal.id,
            "description": goal.description,
            "status": goal.status.value,
            "progress": goal.progress,
            "tasks": [_asdict_enum_safe(t) for t in goal.tasks],
            "report": goal.report,
        }

    def _update_progress(self, goal: Goal) -> None:
        if not goal.tasks:
            goal.progress = 0.0
            return
        done = sum(1 for t in goal.tasks if t.status in (TaskStatus.DONE, TaskStatus.SKIPPED))
        goal.progress = round(done / len(goal.tasks), 2)

    def _parse_tasks(self, raw: str) -> List[SubTask]:
        try:
            start = raw.find("[")
            end = raw.rfind("]") + 1
            if start >= 0 and end > start:
                items = json.loads(raw[start:end])
                return [
                    SubTask(
                        id=item.get("id", f"t{i+1}"),
                        description=item.get("description", ""),
                        agent_hint=item.get("agent_hint", ""),
                        success_criteria=item.get("success_criteria", ""),
                    )
                    for i, item in enumerate(items)
                ]
        except (json.JSONDecodeError, KeyError):
            pass
        return [SubTask(id="t1", description="无法分解，整体执行")]

    def _save_goal(self, goal: Goal) -> None:
        try:
            path = GOALS_DIR / f"{goal.id}.json"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(_asdict_enum_safe(goal), f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning("目标持久化失败: %s", e)

    def load_goal(self, goal_id: str) -> Optional[Goal]:
        path = GOALS_DIR / f"{goal_id}.json"
        if not path.exists():
            return None
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            tasks = [SubTask(**t) for t in data.pop("tasks", [])]
            return Goal(**data, tasks=tasks)
        except Exception:
            return None

    def list_goals(self) -> List[Dict[str, Any]]:
        results = []
        for p in sorted(GOALS_DIR.glob("goal_*.json"), reverse=True):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                results.append({
                    "id": d["id"], "description": d["description"],
                    "status": d["status"], "progress": d.get("progress", 0),
                })
            except Exception:
                continue
        return results[:20]
