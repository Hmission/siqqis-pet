"""
调度-审校主链长盯巡检。

守护进程周期读取本地 dispatch / breakpoint-health API，
把摘要、类问题归档、超长 todo 链写入 system_state，并按状态切换写 inbox / outbox。
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict
from urllib import error as urllib_error
from urllib import request as urllib_request

from . import BASE_DIR, logger
from .health import _write_king_outbox_message

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.agent.agent_inbox_utils import (  # noqa: E402
    read_system_state,
    resolve_by_dedup_key,
    write_message,
    write_system_state,
)
from utils.dispatch_review_longrun import (  # noqa: E402
    LONGRUN_STATE_KEY,
    activate_longrun_task_state,
    build_guard_summary,
    build_longrun_lease,
    build_longrun_snapshot,
    build_longrun_todo_chain,
    build_longrun_view,
    build_resume_entry,
    build_validation_rollout,
    merge_longrun_state,
    read_longrun_state_from_system_state,
    seed_lease_from_legacy_state,
    utc_now_iso,
)

_DEFAULT_API_BASE = "http://127.0.0.1:8001"


def _fetch_json(url: str, timeout: float = 5.0) -> Dict[str, Any]:
    req = urllib_request.Request(url, headers={"Accept": "application/json"})
    with urllib_request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _compose_message_body(snapshot: Dict[str, Any], guard_summary: Dict[str, Any]) -> str:
    return (
        f"任务 {snapshot.get('dispatch_task_id') or '-'}"
        f" | status={snapshot.get('lifecycle_status') or '-'}"
        f" | review_task={snapshot.get('review_task_id') or '-'}"
        f" | execution={snapshot.get('execution_id') or '-'}"
        f" | 当前 todo={guard_summary.get('current_todo_label') or '-'}"
    )


def _notify_on_transition(task_id: str, snapshot: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    guard_summary = dict(state.get("guard_summary") or {})
    current_signature = str(guard_summary.get("event_signature") or "").strip()
    previous_signature = str(state.get("last_notified_signature") or "").strip()
    if not current_signature or current_signature == previous_signature:
        return state

    dedup_keys = {
        "offline": f"dispatch_longrun:{task_id}:offline",
        "defect": f"dispatch_longrun:{task_id}:defect",
        "review_handoff": f"dispatch_longrun:{task_id}:review_handoff",
        "terminal": f"dispatch_longrun:{task_id}:terminal",
        "archived": f"dispatch_longrun:{task_id}:archived",
        "unobserved": f"dispatch_longrun:{task_id}:unobserved",
        "monitoring": f"dispatch_longrun:{task_id}:monitoring",
    }
    active_kind = str(guard_summary.get("event_kind") or "monitoring").strip()
    for kind, dedup_key in dedup_keys.items():
        if kind != active_kind:
            resolve_by_dedup_key(dedup_key)

    payload = {
        "dispatch_task_id": task_id,
        "defect_class": guard_summary.get("defect_key"),
        "recommended_action": guard_summary.get("recommended_action"),
        "evidence": {
            "status": snapshot.get("lifecycle_status"),
            "review_task_id": snapshot.get("review_task_id"),
            "active_review_url": snapshot.get("active_review_url"),
            "execution_id": snapshot.get("execution_id"),
            "attempt_id": snapshot.get("attempt_id"),
            "workflow_id": snapshot.get("workflow_id"),
            "checkpoint_blocking_review_pause": snapshot.get("checkpoint_blocking_review_pause"),
        },
        LONGRUN_STATE_KEY: build_longrun_view({LONGRUN_STATE_KEY: state}, task_id=task_id),
    }
    body = _compose_message_body(snapshot, guard_summary)
    title = str(guard_summary.get("title") or "长盯状态更新").strip()
    summary = str(guard_summary.get("summary") or "").strip()
    priority = "important" if guard_summary.get("needs_human_takeover") else "normal"

    if active_kind in {"offline", "defect", "review_handoff", "archived", "unobserved"}:
        write_message(
            source="dispatch_review_longrun",
            title=title,
            body=body,
            priority=priority,
            action_required=str(guard_summary.get("recommended_action") or "请接管当前长跑事项"),
            dedup_key=dedup_keys[active_kind],
            summary=summary,
            payload=payload,
        )
        _write_king_outbox_message(title=title, body=summary or body, priority=priority)
    elif active_kind == "terminal":
        write_message(
            source="dispatch_review_longrun",
            title=title,
            body=body,
            priority="normal",
            action_required="none",
            dedup_key=dedup_keys["terminal"],
            summary=summary,
            payload=payload,
        )
        _write_king_outbox_message(title=title, body=summary or body, priority="normal")
    else:
        write_message(
            source="dispatch_review_longrun",
            title=title,
            body=body,
            priority="normal",
            action_required="none",
            dedup_key=dedup_keys["monitoring"],
            summary=summary,
            payload=payload,
        )

    try:
        from scripts.agent.write_session_context_bridge import write_bridge

        write_bridge(last_n=12)
    except Exception as exc:  # pragma: no cover - 最多影响桥接加速
        logger.debug("dispatch_review_longrun bridge refresh skipped: %s", exc)

    state["last_notified_signature"] = current_signature
    state["last_notified_at"] = utc_now_iso()
    return state


def _sample_task(task_id: str) -> Dict[str, Any]:
    base = _DEFAULT_API_BASE.rstrip("/")
    project = _fetch_json(f"{base}/api/dispatch/projects/{task_id}")
    breakpoint_health = _fetch_json(f"{base}/api/dispatch/projects/{task_id}/breakpoint-health")
    return {
        "project": project,
        "breakpoint_health": breakpoint_health,
    }


def _list_active_tasks() -> tuple:
    """列出所有非终态的调度任务ID（通用长盯巡检）。

    返回 (task_ids, error_message)；error_message 非空表示「没能枚举」——
    调用方必须记 enumerated=False，不得把回退种子当成真实枚举结果。
    """
    base = _DEFAULT_API_BASE.rstrip("/")
    active_statuses = ["running", "paused", "queued", "dispatching"]
    params = "&".join(f"statuses={s}" for s in active_statuses)
    url = f"{base}/api/dispatch/projects?{params}&page_size=200"
    try:
        data = _fetch_json(url)
        projects = data.get("projects", []) if isinstance(data, dict) else []
        return [p.get("task_id", "") for p in projects if p.get("task_id")], ""
    except Exception as exc:
        return [], str(exc)


def _patrol_dispatch_review_longrun() -> None:
    """PATROL-37: 通用多任务巡检：列出所有活跃任务，逐一采样并写入 system_state。"""
    system_state = read_system_state()
    current_state = read_longrun_state_from_system_state(system_state)
    now_iso = utc_now_iso()

    # ---- 通用长盯：列出全部非终态任务 ----
    active_task_ids, list_error = _list_active_tasks()
    enumerated = not list_error
    if not active_task_ids:
        # 降级：无活跃任务时回退到种子任务占位（不是枚举证据，租约侧另行判 unknown/stale）
        fallback_id = str(current_state.get("active_task_id") or "").strip()
        fallback_id = fallback_id or "TASK-A60C1E5F"
        active_task_ids = [fallback_id]

    all_snapshots: list = []
    primary_task_id = active_task_ids[0]

    for task_id in active_task_ids:
        try:
            payload = _sample_task(task_id)
            snapshot = build_longrun_snapshot(
                task_id,
                payload.get("project"),
                payload.get("breakpoint_health"),
                fetch_status="ok",
            )
        except urllib_error.HTTPError as exc:
            snapshot = build_longrun_snapshot(
                task_id,
                None,
                None,
                fetch_status="http_error",
                error_message=f"HTTP {exc.code}: {exc.reason}",
            )
        except Exception as exc:  # pragma: no cover - 守护降级路径
            snapshot = build_longrun_snapshot(
                task_id,
                None,
                None,
                fetch_status="unreachable",
                error_message=str(exc),
            )
        all_snapshots.append(snapshot)

    # ---- 构建主摘要（以第一个任务为主视图）----
    primary_snapshot = all_snapshots[0]
    observed = primary_snapshot.get("fetch_status") == "ok"
    previous_entries = [
        item
        for item in (current_state.get("active_longrun_tasks") or [])
        if isinstance(item, dict) and str(item.get("task_id") or "").strip() == primary_task_id
    ]
    previous_activated_at = str((previous_entries[0] if previous_entries else {}).get("activated_at") or "").strip()
    previous_lease = dict(current_state.get("lease") or {}) or seed_lease_from_legacy_state(system_state)
    lease = build_longrun_lease(
        previous_lease,
        primary_snapshot,
        activated_at=previous_activated_at,
        now_iso=now_iso,
    )

    primary_todo_chain = build_longrun_todo_chain(primary_task_id, primary_snapshot)
    primary_guard = build_guard_summary(primary_task_id, primary_snapshot, primary_todo_chain, lease=lease)

    next_state = activate_longrun_task_state(
        system_state,
        primary_task_id,
        source="daemon",
        now_iso=now_iso,
        observed=observed,
    )
    next_state["task_snapshot"] = primary_snapshot
    next_state["guard_summary"] = primary_guard
    next_state["long_todo_chain"] = primary_todo_chain
    next_state["resume_entry"] = build_resume_entry(primary_snapshot, primary_todo_chain)
    next_state["validation_rollout"] = build_validation_rollout(
        primary_task_id,
        primary_snapshot,
        active_task_count=len(active_task_ids),
    )
    next_state["lease"] = lease
    next_state["updated_at"] = now_iso
    next_state["multi_task_patrol"] = {
        "mode": "generic" if enumerated else "unavailable",
        "active_task_ids": active_task_ids,
        "patrolled_at": now_iso,
        "task_count": len(active_task_ids),
        "enumerated": enumerated,
        "list_error": list_error,
    }

    # ---- 通知主任务状态变更 ----
    next_state = _notify_on_transition(primary_task_id, primary_snapshot, next_state)

    merged_state = merge_longrun_state(system_state, next_state)
    write_system_state(merged_state)

