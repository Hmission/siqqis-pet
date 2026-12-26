"""
GAP-02: 多智能体并行执行 — Worker Pool + 上下文隔离。

支持多个 thinking_loop 实例并行运行，共享资源加锁。
"""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from enum import Enum

logger = logging.getLogger("king_console.task_scheduler")

BASE_DIR = Path(__file__).resolve().parent.parent
MAX_WORKERS = 3

_file_locks: Dict[str, threading.Lock] = {}
_file_locks_guard = threading.Lock()


def _get_file_lock(path: str) -> threading.Lock:
    """获取文件级锁，防止并行写入冲突。"""
    with _file_locks_guard:
        if path not in _file_locks:
            _file_locks[path] = threading.Lock()
        return _file_locks[path]


class ParallelTaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class ParallelTask:
    task_id: str
    description: str
    agent_id: str = ""
    status: ParallelTaskStatus = ParallelTaskStatus.QUEUED
    result: Optional[Dict[str, Any]] = None
    future: Optional[Future] = field(default=None, repr=False)
    started_at: float = 0
    finished_at: float = 0
    events: List[Dict[str, Any]] = field(default_factory=list)


class TaskScheduler:
    """多智能体并行任务调度器。"""

    def __init__(self, max_workers: int = MAX_WORKERS):
        self._pool = ThreadPoolExecutor(max_workers=max_workers,
                                         thread_name_prefix="siqqis_core_worker")
        self._tasks: Dict[str, ParallelTask] = {}
        self._lock = threading.Lock()

    def submit(
        self,
        task_id: str,
        description: str,
        agent_id: str = "",
        config_id: str = "",
        on_event: Optional[Callable] = None,
    ) -> ParallelTask:
        """提交一个并行任务。"""
        task = ParallelTask(task_id=task_id, description=description, agent_id=agent_id)

        def _run():
            task.status = ParallelTaskStatus.RUNNING
            task.started_at = time.time()

            def _collect_event(evt):
                task.events.append(evt)
                if on_event:
                    evt["task_id"] = task_id
                    on_event(evt)

            try:
                from king_console.thinking_loop import ThinkingLoop
                loop = ThinkingLoop(
                    config_id=config_id,
                    agent_id=agent_id,
                    recon_only=False,
                )
                result = loop.run(description, on_event=_collect_event)
                task.result = result
                task.status = (
                    ParallelTaskStatus.DONE if result.get("ok")
                    else ParallelTaskStatus.FAILED
                )
            except Exception as e:
                task.result = {"ok": False, "error": str(e)}
                task.status = ParallelTaskStatus.FAILED
            finally:
                task.finished_at = time.time()

            return task.result

        future = self._pool.submit(_run)
        task.future = future

        with self._lock:
            self._tasks[task_id] = task

        return task

    def submit_batch(
        self,
        tasks: List[Dict[str, str]],
        on_event: Optional[Callable] = None,
    ) -> List[ParallelTask]:
        """批量提交多个并行任务。"""
        results = []
        for i, t in enumerate(tasks):
            tid = t.get("task_id", f"parallel_{int(time.time())}_{i}")
            pt = self.submit(
                task_id=tid,
                description=t["description"],
                agent_id=t.get("agent_id", ""),
                config_id=t.get("config_id", ""),
                on_event=on_event,
            )
            results.append(pt)
        return results

    def wait_all(self, timeout: float = 300) -> Dict[str, Any]:
        """等待所有任务完成。"""
        deadline = time.time() + timeout
        with self._lock:
            tasks = list(self._tasks.values())

        for task in tasks:
            if task.future and not task.future.done():
                remaining = deadline - time.time()
                if remaining > 0:
                    try:
                        task.future.result(timeout=remaining)
                    except Exception:
                        pass

        return self.status()

    def status(self) -> Dict[str, Any]:
        """返回所有任务状态。"""
        with self._lock:
            tasks = list(self._tasks.values())

        return {
            "total": len(tasks),
            "running": sum(1 for t in tasks if t.status == ParallelTaskStatus.RUNNING),
            "done": sum(1 for t in tasks if t.status == ParallelTaskStatus.DONE),
            "failed": sum(1 for t in tasks if t.status == ParallelTaskStatus.FAILED),
            "tasks": [
                {
                    "task_id": t.task_id,
                    "description": t.description[:80],
                    "agent_id": t.agent_id,
                    "status": t.status.value,
                    "duration_ms": int((t.finished_at - t.started_at) * 1000) if t.finished_at else 0,
                }
                for t in tasks
            ],
        }

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
        if task and task.future and not task.future.done():
            task.future.cancel()
            task.status = ParallelTaskStatus.CANCELLED
            return True
        return False

    def clear_completed(self) -> int:
        with self._lock:
            done_ids = [
                tid for tid, t in self._tasks.items()
                if t.status in (ParallelTaskStatus.DONE, ParallelTaskStatus.FAILED,
                                ParallelTaskStatus.CANCELLED)
            ]
            for tid in done_ids:
                del self._tasks[tid]
        return len(done_ids)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False)


_scheduler: Optional[TaskScheduler] = None


def get_scheduler() -> TaskScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = TaskScheduler()
    return _scheduler
