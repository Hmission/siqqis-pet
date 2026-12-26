"""
E4: 跨对话任务状态管理器 — 保存/恢复/查询任务执行状态，支持对话重启后恢复上下文。
用法：
  python scripts/agent/task_state_manager.py --save --task-id "E1-checkpoint" --status in_progress --data '{"step":3}'
  python scripts/agent/task_state_manager.py --resume --task-id "E1-checkpoint"
  python scripts/agent/task_state_manager.py --list
  python scripts/agent/task_state_manager.py --suspend --task-id "E1-checkpoint" --reason "对话中断"
  python scripts/agent/task_state_manager.py --cleanup --days 7
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
TASK_STATE_DIR = _BASE / "data" / "task_states"


def _state_path(task_id: str) -> Path:
    """获取任务状态文件路径。"""
    safe_id = task_id.replace("/", "_").replace("\\", "_").replace(" ", "_")
    return TASK_STATE_DIR / f"{safe_id}.json"


def save_state(
    task_id: str, status: str, data: dict | None = None, agent_id: str | None = None, description: str = ""
) -> dict:
    """保存任务状态。"""
    TASK_STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = _state_path(task_id)
    existing = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    state = {
        "task_id": task_id,
        "status": status,
        "description": description or existing.get("description", ""),
        "agent_id": agent_id or existing.get("agent_id"),
        "data": data or existing.get("data", {}),
        "created_at": existing.get("created_at", datetime.now(timezone.utc).isoformat()),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "history": existing.get("history", []),
    }

    # 记录状态变更
    state["history"].append(
        {
            "status": status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    if len(state["history"]) > 20:
        state["history"] = state["history"][-20:]

    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "task_id": task_id, "status": status}


def resume_state(task_id: str) -> dict:
    """恢复任务状态（供新对话读取）。"""
    path = _state_path(task_id)
    if not path.exists():
        return {"ok": False, "error": f"Task state not found: {task_id}"}

    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return {"ok": True, "state": state}
    except (json.JSONDecodeError, OSError) as e:
        return {"ok": False, "error": str(e)}


def suspend_task(task_id: str, reason: str = "") -> dict:
    """挂起任务。"""
    return save_state(task_id, "suspended", data={"suspend_reason": reason})


def list_tasks(status_filter: str | None = None) -> list[dict]:
    """列出所有任务状态。"""
    results = []
    if not TASK_STATE_DIR.exists():
        return results

    for f in sorted(TASK_STATE_DIR.glob("*.json")):
        try:
            state = json.loads(f.read_text(encoding="utf-8"))
            if status_filter and state.get("status") != status_filter:
                continue
            results.append(
                {
                    "task_id": state.get("task_id", f.stem),
                    "status": state.get("status", "unknown"),
                    "description": state.get("description", ""),
                    "agent_id": state.get("agent_id"),
                    "updated_at": state.get("updated_at"),
                }
            )
        except (json.JSONDecodeError, OSError):
            continue

    return results


def cleanup_old(days: int = 7) -> dict:
    """清理超过 N 天的已完成任务。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    removed = 0

    for f in TASK_STATE_DIR.glob("*.json"):
        try:
            state = json.loads(f.read_text(encoding="utf-8"))
            if state.get("status") not in ("completed", "cancelled"):
                continue
            updated = datetime.fromisoformat(state.get("updated_at", ""))
            if updated < cutoff:
                f.unlink()
                removed += 1
        except Exception:
            continue

    return {"removed": removed}


def main():
    parser = argparse.ArgumentParser(description="跨对话任务状态管理器")
    parser.add_argument("--save", action="store_true", help="保存任务状态")
    parser.add_argument("--resume", action="store_true", help="恢复任务状态")
    parser.add_argument("--suspend", action="store_true", help="挂起任务")
    parser.add_argument("--list", action="store_true", help="列出任务")
    parser.add_argument("--cleanup", action="store_true", help="清理旧任务")
    parser.add_argument("--task-id", dest="task_id", help="任务ID")
    parser.add_argument("--status", default="in_progress", help="任务状态")
    parser.add_argument("--data", default="{}", help="任务数据 JSON")
    parser.add_argument("--reason", default="", help="挂起原因")
    parser.add_argument("--days", type=int, default=7, help="清理天数阈值")
    parser.add_argument("--filter", dest="status_filter", help="状态过滤")
    args = parser.parse_args()

    if args.save:
        data = json.loads(args.data) if args.data else {}
        result = save_state(args.task_id, args.status, data)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.resume:
        result = resume_state(args.task_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.suspend:
        result = suspend_task(args.task_id, args.reason)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.list:
        result = list_tasks(args.status_filter)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cleanup:
        result = cleanup_old(args.days)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
