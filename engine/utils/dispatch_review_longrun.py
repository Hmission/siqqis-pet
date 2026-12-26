"""
调度-审校长盯状态协议。

为 daemon、API、前端提供统一的长盯状态骨架、类问题归档和超长 todo 链投影。

修改前置条件:
- 长盯只围绕调度-审校主链，不触碰剪辑台入场逻辑或 workflow 引擎运行逻辑
- 长盯状态只允许写入 system_state 的 dispatch_review_longrun 键，不得创建第二事实源
修改约束:
- 默认只维护一条主盯任务，首个种子任务固定为 TASK-A60C1E5F
- 超长 todo 链必须按主链动作/证据节点拆分，禁止退化成按 C1/C2/C3 罗列症状
- 类问题归档只允许输出 none/read_model_desync/review_block_anchor_mismatch/review_resume_gap/editing_domain_boundary_pollution
"""

from __future__ import annotations

import os
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

LONGRUN_STATE_KEY = "dispatch_review_longrun"
LONGRUN_SCHEMA_VERSION = "1.0"
DEFAULT_LONGRUN_TASK_ID = "TASK-A60C1E5F"

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

# ── 租约语义（W4，2026-11-25）──────────────────────────────────────
# 病根：daemon 每轮把 last_seen_at 刷成 now，即使 8001 不可达。于是 78 天没人接管的
# 种子任务永远"心跳新鲜"，同时 fetch_status=unreachable 每周期输出同一条 error。
# 纪律：只有 fetch_status=ok 才算正观测；超租约归档等待接管，不再假活也不再每周期报错。
LONGRUN_LEASE_TTL_ENV = "SIQQIS_LONGRUN_LEASE_TTL_SEC"
DEFAULT_LONGRUN_LEASE_TTL_SEC = 72 * 3600

LEASE_STATE_ACTIVE = "active"
LEASE_STATE_UNREACHABLE = "unreachable"
LEASE_STATE_STALE = "stale"
LEASE_STATE_UNKNOWN = "unknown"
LEASE_TERMINAL_STATES = frozenset({LEASE_STATE_STALE, LEASE_STATE_UNKNOWN})

DEFECT_META: Dict[str, Dict[str, str]] = {
    "none": {
        "label": "未命中类问题",
        "summary": "当前主链未触发四类护栏，可继续沿同一 dispatch_task_id 长跑。",
        "stop_loss": "保持单主任务推进，继续盯 execution / checkpoint / review。 ",
    },
    "read_model_desync": {
        "label": "读模型时序翻转",
        "summary": "主读模型还不足以还原当前调度-审校状态，优先补齐任务锚点和执行锚点。",
        "stop_loss": "先恢复读模型真相，再决定是否继续恢复或重试。",
    },
    "review_block_anchor_mismatch": {
        "label": "人审锚点不一致",
        "summary": "任务已卡在人审，但 review_task_id 或 active_review_url 缺失，审校证据链断裂。",
        "stop_loss": "先补齐 review 锚点，不允许盲目改 UI 或引擎逻辑。",
    },
    "review_resume_gap": {
        "label": "审校回流断裂",
        "summary": "审校动作已形成证据，但调度主链没有进入清晰续跑态。",
        "stop_loss": "先验证 review 结果是否真正回流到 dispatch，再决定 checkpoint 恢复。",
    },
    "editing_domain_boundary_pollution": {
        "label": "域边界污染",
        "summary": "审校链错误碰到剪辑台域，违反“人审通过不等于进剪辑台”的边界。",
        "stop_loss": "立刻停在 review/editing 边界，禁止继续扩散到后续集群。",
    },
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_utc(ts: Any) -> Optional[datetime]:
    text = _clean_text(ts)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def resolve_lease_ttl_sec() -> int:
    raw = os.environ.get(LONGRUN_LEASE_TTL_ENV, "").strip()
    if raw:
        try:
            value = int(float(raw))
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    return DEFAULT_LONGRUN_LEASE_TTL_SEC


def seed_lease_from_legacy_state(system_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """旧态迁移：把上一版写入的 last_seen_at 转成租约基线——仅当上轮快照是正观测。

    旧 daemon 失败轮也刷 last_seen_at，所以只要 `task_snapshot.fetch_status != "ok"`，
    该时间戳就只是"轮询器活了"，不得当租约证据；返回空 dict 表示无证据。
    """
    state = read_longrun_state_from_system_state(system_state or {})
    snapshot = _as_dict(state.get("task_snapshot"))
    if _clean_text(snapshot.get("fetch_status")) != "ok":
        return {}
    task_id = _clean_text(snapshot.get("dispatch_task_id")) or _clean_text(state.get("active_task_id"))
    entries = _get_primary_task_entry(_as_list(state.get("active_longrun_tasks")), task_id)
    last_seen_at = _clean_text(entries[0].get("last_seen_at")) if entries else ""
    if not last_seen_at:
        return {}
    return {"state": LEASE_STATE_ACTIVE, "last_observed_at": last_seen_at}


def build_longrun_lease(
    previous_lease: Optional[Dict[str, Any]],
    snapshot: Optional[Dict[str, Any]],
    *,
    activated_at: Any = "",
    now_iso: Optional[str] = None,
    ttl_sec: Optional[int] = None,
) -> Dict[str, Any]:
    """算本轮长跑租约：正观测才续期，失败轮沿用上次正观测时间，超 TTL 归档。

    state:
      active       · 本轮 fetch_status=ok（唯一可续期证据）
      unreachable  · 失败但在租约内（保留既有 offline 告警语义）
      stale        · 租约过期 → 归档等待接管，不再每周期 error
      unknown      · 没有任何正观测证据（activation 时间也不可得）→ 显式 UNKNOWN
    """
    ttl = int(ttl_sec or resolve_lease_ttl_sec())
    now_text = _clean_text(now_iso) or utc_now_iso()
    now = _parse_utc(now_text) or datetime.now(timezone.utc)
    snap = _as_dict(snapshot)
    prev = _as_dict(previous_lease)
    fetch_status = _clean_text(snap.get("fetch_status")) or "unknown"
    last_observed_at = _clean_text(prev.get("last_observed_at"))
    archived_at = _clean_text(prev.get("archived_at"))

    if fetch_status == "ok":
        return {
            "state": LEASE_STATE_ACTIVE,
            "observed": True,
            "fetch_status": fetch_status,
            "ttl_sec": ttl,
            "last_observed_at": now_text,
            "observation_baseline": now_text,
            "observation_baseline_kind": "observed_now",
            "age_sec": 0,
            "reason": "",
            "archived_at": "",
            "updated_at": now_text,
        }

    baseline = last_observed_at
    baseline_kind = "last_observed_at" if baseline else ""
    if not baseline:
        baseline = _clean_text(activated_at)
        baseline_kind = "activated_at" if baseline else ""
    baseline_dt = _parse_utc(baseline)
    age_sec: Optional[int] = None
    if baseline_dt is not None:
        age_sec = max(0, int((now - baseline_dt).total_seconds()))

    if _clean_text(prev.get("state")) == LEASE_STATE_STALE:
        # 归档粘住：没拿到正观测就不许自己复活（也不许把归档时刻改写成"刚归档"）
        state, reason = LEASE_STATE_STALE, "lease_expired"
    elif age_sec is None:
        state, reason = LEASE_STATE_UNKNOWN, "no_observation_evidence"
    elif age_sec > ttl:
        state, reason = LEASE_STATE_STALE, "lease_expired"
    else:
        state, reason = LEASE_STATE_UNREACHABLE, "fetch_unreachable_within_lease"

    if state == LEASE_STATE_STALE and not archived_at:
        archived_at = now_text

    return {
        "state": state,
        "observed": False,
        "fetch_status": fetch_status,
        "ttl_sec": ttl,
        "last_observed_at": last_observed_at,
        "observation_baseline": baseline,
        "observation_baseline_kind": baseline_kind,
        "age_sec": age_sec,
        "reason": reason,
        "archived_at": archived_at,
        "updated_at": now_text,
    }


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _get_primary_task_entry(entries: List[Dict[str, Any]], task_id: str) -> List[Dict[str, Any]]:
    primary: List[Dict[str, Any]] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        if _clean_text(item.get("task_id")) == task_id:
            primary.append(item)
    return primary


def build_default_todo_chain(task_id: str) -> Dict[str, Any]:
    return {
        "schema_version": LONGRUN_SCHEMA_VERSION,
        "task_id": task_id,
        "current_todo_id": "gate-mainline-anchor",
        "items": [
            {
                "id": "gate-mainline-anchor",
                "label": "核对主链门禁与读模型锚点",
                "status": "pending",
                "detail": "确认 dispatch_task_id、status、workflow_id、execution_id 可以共同描述当前主链。",
                "evidence_key": "snapshot.read_model_ready",
            },
            {
                "id": "inspect-review-anchor",
                "label": "判断是否命中 review block 并校验锚点",
                "status": "pending",
                "detail": "若 checkpoint.blocking_review_pause=true，必须看到 review_task_id 或 active_review_url。",
                "evidence_key": "snapshot.review_anchor",
            },
            {
                "id": "handoff-review-session",
                "label": "若命中人审则切到独立审校页处理",
                "status": "pending",
                "detail": "审校动作始终在独立页面完成，主调度页只负责观测和续跑判断。",
                "evidence_key": "snapshot.checkpoint_blocking_review_pause",
            },
            {
                "id": "verify-review-domain-boundary",
                "label": "审校后确认没有误入剪辑台域",
                "status": "pending",
                "detail": "active_review_url 只能停在 review 域；若误跳 editing-board 立即归档为域边界污染。",
                "evidence_key": "snapshot.active_review_url",
            },
            {
                "id": "confirm-dispatch-resume",
                "label": "回调度页确认进入下一真实状态",
                "status": "pending",
                "detail": "审校动作结束后，必须回调度页确认 status / execution / recommended_action 是否形成续跑信号。",
                "evidence_key": "snapshot.lifecycle_status",
            },
            {
                "id": "rollout-seed-validation",
                "label": "先用种子任务验证，再推广到通用机制",
                "status": "pending",
                "detail": "先把 TASK-A60C1E5F 的守护链路跑顺，再泛化到通用调度-审校长盯。",
                "evidence_key": "rollout.active_stage",
            },
        ],
    }


def build_default_rollout(seed_task_id: str = DEFAULT_LONGRUN_TASK_ID) -> Dict[str, Any]:
    return {
        "mode": "single_task_seed_then_generic",
        "seed_task_id": seed_task_id,
        "active_stage": "seed_task_validation",
        "stages": [
            {
                "id": "seed_task_validation",
                "label": f"先验证种子任务 {seed_task_id}",
                "status": "in_progress",
            },
            {
                "id": "dispatch_guard_surface",
                "label": "把守护摘要接到调度页可见区",
                "status": "pending",
            },
            {
                "id": "generic_rollout",
                "label": "种子任务稳定后推广到通用长盯",
                "status": "pending",
            },
        ],
    }


def read_longrun_state_from_system_state(system_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = _as_dict((system_state or {}).get(LONGRUN_STATE_KEY))
    state = deepcopy(raw)
    state.setdefault("schema_version", LONGRUN_SCHEMA_VERSION)
    state.setdefault("active_task_id", "")
    state.setdefault("active_longrun_tasks", [])
    state.setdefault("guard_summary", {})
    state.setdefault("task_snapshot", {})
    state.setdefault("resume_entry", {})
    state.setdefault("long_todo_chain", {})
    state.setdefault("validation_rollout", build_default_rollout())
    state.setdefault("lease", {})
    return state


def activate_longrun_task_state(
    system_state: Optional[Dict[str, Any]],
    task_id: str,
    *,
    source: str = "dispatch_ui",
    now_iso: Optional[str] = None,
    observed: bool = True,
) -> Dict[str, Any]:
    """登记/续租主盯任务。

    observed=False（本轮没拿到正观测）时**不刷** last_seen_at：失败轮的心跳只证明
    轮询器活着，不证明任务活着；续租只认 fetch_status=ok。
    """
    now = now_iso or utc_now_iso()
    clean_task_id = _clean_text(task_id) or DEFAULT_LONGRUN_TASK_ID
    state = read_longrun_state_from_system_state(system_state or {})
    existing_entries = _get_primary_task_entry(_as_list(state.get("active_longrun_tasks")), clean_task_id)
    existing = existing_entries[0] if existing_entries else {}
    activated_at = _clean_text(existing.get("activated_at")) or now
    last_seen_at = now if observed else _clean_text(existing.get("last_seen_at"))
    state["active_task_id"] = clean_task_id
    state["active_longrun_tasks"] = [
        {
            "task_id": clean_task_id,
            "source": source,
            "activated_at": activated_at,
            "last_seen_at": last_seen_at,
            "is_primary": True,
        }
    ]
    current_chain = _as_dict(state.get("long_todo_chain"))
    if _clean_text(current_chain.get("task_id")) != clean_task_id:
        state["long_todo_chain"] = build_default_todo_chain(clean_task_id)
    else:
        current_chain["task_id"] = clean_task_id
        current_chain.setdefault("schema_version", LONGRUN_SCHEMA_VERSION)
        current_chain.setdefault("items", build_default_todo_chain(clean_task_id)["items"])
        state["long_todo_chain"] = current_chain
    rollout = _as_dict(state.get("validation_rollout"))
    if not rollout:
        rollout = build_default_rollout()
    rollout.setdefault("seed_task_id", DEFAULT_LONGRUN_TASK_ID)
    rollout.setdefault("stages", build_default_rollout()["stages"])
    state["validation_rollout"] = rollout
    state.setdefault("guard_summary", {})
    state.setdefault("resume_entry", {})
    state["updated_at"] = now
    state["activation_source"] = source
    return state


def build_longrun_snapshot(
    task_id: str,
    project: Optional[Dict[str, Any]],
    breakpoint_health: Optional[Dict[str, Any]],
    *,
    fetch_status: str = "ok",
    error_message: str = "",
) -> Dict[str, Any]:
    project = _as_dict(project)
    breakpoint_health = _as_dict(breakpoint_health)
    checkpoint = _as_dict(breakpoint_health.get("checkpoint"))
    review_evidence = _as_dict(breakpoint_health.get("review_evidence"))
    review_summary = _as_dict(project.get("review_summary"))
    execution_summary = _as_dict(project.get("execution_summary"))
    control_plane = _as_dict(project.get("control_plane"))
    active_review_url = _clean_text(review_summary.get("active_review_url"))
    workflow_id = _clean_text(project.get("selected_workflow_id") or project.get("workflow_id"))
    execution_id = _clean_text(
        execution_summary.get("active_execution_id")
        or execution_summary.get("linked_execution_id")
        or project.get("linked_execution_id")
        or project.get("temporal_run_id")
    )
    attempt_id = _clean_text(
        execution_summary.get("active_attempt_id")
        or control_plane.get("active_attempt_id")
        or project.get("active_attempt_id")
    )
    lifecycle_status = _clean_text(control_plane.get("lifecycle_status") or project.get("status"))
    read_model_ready = bool(
        _clean_text(task_id)
        and (_clean_text(project.get("project_name")) or lifecycle_status or workflow_id or execution_id)
    )
    return {
        "dispatch_task_id": _clean_text(task_id),
        "project_name": _clean_text(project.get("project_name")),
        "fetch_status": _clean_text(fetch_status) or "ok",
        "error_message": _clean_text(error_message),
        "lifecycle_status": lifecycle_status,
        "workflow_id": workflow_id,
        "execution_id": execution_id,
        "attempt_id": attempt_id,
        "recommended_action": _clean_text(breakpoint_health.get("recommended_action")),
        "checkpoint_present": bool(checkpoint.get("present")),
        "checkpoint_blocking_review_pause": bool(checkpoint.get("blocking_review_pause")),
        "review_task_id": _clean_text(review_evidence.get("review_task_id") or review_summary.get("active_task_id")),
        "review_evidence_found": bool(review_evidence.get("found")),
        "active_review_url": active_review_url,
        "review_pending_total": int(review_summary.get("pending_total") or 0),
        "read_model_ready": read_model_ready,
        "review_anchor_ready": bool(
            not checkpoint.get("blocking_review_pause")
            or _clean_text(review_evidence.get("review_task_id"))
            or active_review_url
        ),
    }


def classify_longrun_defect(snapshot: Optional[Dict[str, Any]]) -> str:
    snap = _as_dict(snapshot)
    if snap.get("fetch_status") != "ok" or not snap.get("read_model_ready"):
        return "read_model_desync"
    active_review_url = _clean_text(snap.get("active_review_url")).lower()
    if "/review/editing-board" in active_review_url:
        return "editing_domain_boundary_pollution"
    if snap.get("checkpoint_blocking_review_pause") and not (
        _clean_text(snap.get("review_task_id")) or _clean_text(snap.get("active_review_url"))
    ):
        return "review_block_anchor_mismatch"
    recommended_action = _clean_text(snap.get("recommended_action")).lower()
    if (
        _clean_text(snap.get("lifecycle_status")).lower() == "paused"
        and snap.get("review_evidence_found")
        and not snap.get("checkpoint_blocking_review_pause")
        and int(snap.get("review_pending_total") or 0) == 0
        and not _clean_text(snap.get("active_review_url"))
        and "resume" not in recommended_action
    ):
        return "review_resume_gap"
    return "none"


def _todo_status(detail: str, status: str, evidence_key: str, todo_id: str, label: str) -> Dict[str, str]:
    return {
        "id": todo_id,
        "label": label,
        "status": status,
        "detail": detail,
        "evidence_key": evidence_key,
    }


def build_longrun_todo_chain(
    task_id: str,
    snapshot: Optional[Dict[str, Any]],
    *,
    seed_task_id: str = DEFAULT_LONGRUN_TASK_ID,
) -> Dict[str, Any]:
    snap = _as_dict(snapshot)
    defect_key = classify_longrun_defect(snap)
    lifecycle_status = _clean_text(snap.get("lifecycle_status")).lower()
    blocking_review = bool(snap.get("checkpoint_blocking_review_pause"))
    review_anchor_ready = bool(snap.get("review_anchor_ready"))
    active_review_url = _clean_text(snap.get("active_review_url"))

    items = [
        _todo_status(
            f"status={_clean_text(snap.get('lifecycle_status')) or '-'} / workflow={_clean_text(snap.get('workflow_id')) or '-'} / execution={_clean_text(snap.get('execution_id')) or '-'}",
            "completed" if snap.get("read_model_ready") else ("blocked" if snap.get("fetch_status") != "ok" else "in_progress"),
            "snapshot.read_model_ready",
            "gate-mainline-anchor",
            "核对主链门禁与读模型锚点",
        ),
        _todo_status(
            f"blocking_review_pause={'true' if blocking_review else 'false'} / review_task_id={_clean_text(snap.get('review_task_id')) or '-'} / active_review_url={active_review_url or '-'}",
            "completed" if (not blocking_review or review_anchor_ready) else "blocked",
            "snapshot.review_anchor_ready",
            "inspect-review-anchor",
            "判断是否命中 review block 并校验锚点",
        ),
        _todo_status(
            "若当前卡在人审，则切到独立审校页处理；否则继续保持调度页单会话盯盘。",
            "in_progress" if blocking_review and review_anchor_ready else ("completed" if not blocking_review else "blocked"),
            "snapshot.checkpoint_blocking_review_pause",
            "handoff-review-session",
            "若命中人审则切到独立审校页处理",
        ),
        _todo_status(
            f"active_review_url={active_review_url or '-'}",
            "blocked" if defect_key == "editing_domain_boundary_pollution" else ("in_progress" if blocking_review and active_review_url else "completed"),
            "snapshot.active_review_url",
            "verify-review-domain-boundary",
            "审校后确认没有误入剪辑台域",
        ),
        _todo_status(
            f"status={_clean_text(snap.get('lifecycle_status')) or '-'} / recommended_action={_clean_text(snap.get('recommended_action')) or '-'}",
            "blocked" if defect_key == "review_resume_gap" else (
                "completed" if (lifecycle_status in {"dispatching", "running", "completed"} and not blocking_review) else (
                    "pending" if blocking_review else "in_progress"
                )
            ),
            "snapshot.lifecycle_status",
            "confirm-dispatch-resume",
            "回调度页确认进入下一真实状态",
        ),
        _todo_status(
            f"seed_task={seed_task_id} / active_task={task_id}",
            "completed" if task_id != seed_task_id or lifecycle_status == "completed" else "in_progress",
            "rollout.active_stage",
            "rollout-seed-validation",
            "先用种子任务验证，再推广到通用机制",
        ),
    ]
    current_todo_id = ""
    for item in items:
        if item["status"] in {"blocked", "in_progress", "pending"}:
            current_todo_id = item["id"]
            break
    if not current_todo_id:
        current_todo_id = items[-1]["id"]
    return {
        "schema_version": LONGRUN_SCHEMA_VERSION,
        "task_id": task_id,
        "current_todo_id": current_todo_id,
        "items": items,
    }


def build_validation_rollout(
    task_id: str,
    snapshot: Optional[Dict[str, Any]],
    active_task_count: int = 0,
) -> Dict[str, Any]:
    snap = _as_dict(snapshot)
    lifecycle_status = _clean_text(snap.get("lifecycle_status")).lower()
    guard_ready = snap.get("fetch_status") == "ok" and bool(snap.get("dispatch_task_id"))
    seed_complete = task_id != DEFAULT_LONGRUN_TASK_ID or lifecycle_status in TERMINAL_STATUSES
    generic_active = active_task_count > 1  # 多任务巡检已激活

    active_stage = "seed_task_validation"
    if seed_complete and guard_ready:
        active_stage = "generic_rollout"
    elif guard_ready:
        active_stage = "dispatch_guard_surface"

    # generic_rollout 阶段状态：多任务巡检激活 → in_progress，否则保持 ready/pending
    if generic_active:
        generic_status = "in_progress"
    elif seed_complete and guard_ready:
        generic_status = "ready"
    else:
        generic_status = "pending"

    return {
        "mode": "single_task_seed_then_generic",
        "seed_task_id": DEFAULT_LONGRUN_TASK_ID,
        "active_stage": active_stage,
        "stages": [
            {
                "id": "seed_task_validation",
                "label": f"先验证种子任务 {DEFAULT_LONGRUN_TASK_ID}",
                "status": "completed" if seed_complete else "in_progress",
            },
            {
                "id": "dispatch_guard_surface",
                "label": "把守护摘要接到调度页可见区",
                "status": "completed" if guard_ready else "in_progress",
            },
            {
                "id": "generic_rollout",
                "label": "种子任务稳定后推广到通用长盯",
                "status": generic_status,
            },
        ],
    }


def build_resume_entry(snapshot: Optional[Dict[str, Any]], todo_chain: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    snap = _as_dict(snapshot)
    chain = _as_dict(todo_chain)
    items = _as_list(chain.get("items"))
    current = next((item for item in items if _clean_text(item.get("id")) == _clean_text(chain.get("current_todo_id"))), {})
    instructions = [
        "先读 pending inbox，再读 session bridge 与 dispatch_review_longrun 守护摘要。",
        "继续消费当前未完成的长 todo 段，不要重新规划整条长跑主链。",
    ]
    if bool(snap.get("checkpoint_blocking_review_pause")):
        instructions.append("若当前卡在人审，切到独立审校页处理，主调度页只负责确认回流。")
    if _clean_text(snap.get("recommended_action")):
        instructions.append(f"当前推荐动作：{_clean_text(snap.get('recommended_action'))}")
    return {
        "current_todo_id": _clean_text(chain.get("current_todo_id")),
        "current_todo_label": _clean_text(current.get("label")),
        "current_todo_status": _clean_text(current.get("status")),
        "instructions": instructions,
    }


def build_guard_summary(
    task_id: str,
    snapshot: Optional[Dict[str, Any]],
    todo_chain: Optional[Dict[str, Any]],
    lease: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    snap = _as_dict(snapshot)
    chain = _as_dict(todo_chain)
    lease_info = _as_dict(lease)
    lease_state = _clean_text(lease_info.get("state"))
    defect_key = classify_longrun_defect(snap)
    defect_meta = DEFECT_META.get(defect_key, DEFECT_META["none"])
    current_todo_id = _clean_text(chain.get("current_todo_id"))
    current_todo = next(
        (item for item in _as_list(chain.get("items")) if _clean_text(item.get("id")) == current_todo_id),
        {},
    )
    status = _clean_text(snap.get("lifecycle_status")).lower()
    if lease_state in LEASE_TERMINAL_STATES:
        # 租约终态：归档/未知等待接管。不再每周期吐同一条 error（78 天 error 循环的病根）。
        age_sec = lease_info.get("age_sec")
        age_text = f"{int(age_sec) / 86400:.1f} 天" if isinstance(age_sec, int) else "无法判定"
        baseline_kind = _clean_text(lease_info.get("observation_baseline_kind")) or "none"
        if lease_state == LEASE_STATE_STALE:
            title = "守护归档：长跑租约过期，等待接管"
            event_kind = "archived"
        else:
            title = "守护未知：长跑任务无观测证据，等待接管"
            event_kind = "unobserved"
        summary = (
            f"任务 {task_id} 已超过租约 TTL={lease_info.get('ttl_sec') or resolve_lease_ttl_sec()} 秒未获正观测"
            f"（最近证据 {age_text} 前，来源 {baseline_kind} / fetch_status={_clean_text(snap.get('fetch_status')) or '-'}）；"
            "本轮起归档为等待接管，不再每周期报错。"
        )
        tone = "unknown"
        needs_human_takeover = True
        recommended_action = (
            "等待人工接管：确认该 dispatch 任务是否仍然有效——有效则先恢复 8001 后重新激活，"
            "无效则关闭任务；禁止靠刷新心跳假装存活。"
        )
    elif snap.get("fetch_status") != "ok":
        title = "守护异常：本地调度服务暂不可达"
        summary = _clean_text(snap.get("error_message")) or "daemon 还无法从本地 8001 拉取调度-审校主链快照。"
        tone = "error"
        event_kind = "offline"
        needs_human_takeover = True
        recommended_action = "先确认本地 8001 服务是否可达，再继续长跑。"
    elif defect_key != "none":
        title = f"守护告警：{defect_meta['label']}"
        summary = defect_meta["summary"]
        tone = "error" if defect_key == "editing_domain_boundary_pollution" else "warning"
        event_kind = "defect"
        needs_human_takeover = True
        recommended_action = defect_meta["stop_loss"].strip()
    elif bool(snap.get("checkpoint_blocking_review_pause")):
        title = "守护提示：当前任务卡在人审"
        summary = "主链已命中 review block，等待独立审校页处理后再回调度页确认续跑。"
        tone = "warning"
        event_kind = "review_handoff"
        needs_human_takeover = True
        recommended_action = "切到独立审校页处理，并确认提交后仍停留在 review 域。"
    elif status in TERMINAL_STATUSES:
        title = "守护完成：当前主链已到终态"
        summary = f"任务 {task_id} 当前状态为 {status or '-'}，可结束单任务长盯或转入泛化阶段。"
        tone = "success" if status == "completed" else "warning"
        event_kind = "terminal"
        needs_human_takeover = False
        recommended_action = "确认是否将守护对象切换到下一条真实主任务。"
    else:
        title = "守护中：主链仍在推进"
        summary = f"当前 status={_clean_text(snap.get('lifecycle_status')) or '-'}，继续沿同一 dispatch_task_id 盯 execution / checkpoint / review。"
        tone = "info"
        event_kind = "monitoring"
        needs_human_takeover = False
        recommended_action = _clean_text(current_todo.get("detail")) or "继续消费当前长 todo 段。"
    event_signature = "|".join(
        [
            task_id,
            event_kind,
            defect_key,
            _clean_text(snap.get("lifecycle_status")),
            _clean_text(snap.get("review_task_id")),
            _clean_text(snap.get("execution_id")),
            current_todo_id,
        ]
    )
    return {
        "task_id": task_id,
        "updated_at": utc_now_iso(),
        "tone": tone,
        "title": title,
        "summary": summary,
        "recommended_action": recommended_action,
        "needs_human_takeover": needs_human_takeover,
        "defect_key": defect_key,
        "defect_label": defect_meta["label"],
        "event_kind": event_kind,
        "event_signature": event_signature,
        "lease_state": lease_state,
        "lease_reason": _clean_text(lease_info.get("reason")),
        "current_todo_id": current_todo_id,
        "current_todo_label": _clean_text(current_todo.get("label")),
        "current_todo_status": _clean_text(current_todo.get("status")),
    }


def merge_longrun_state(system_state: Optional[Dict[str, Any]], longrun_state: Dict[str, Any]) -> Dict[str, Any]:
    merged = deepcopy(system_state or {})
    merged[LONGRUN_STATE_KEY] = deepcopy(longrun_state)
    return merged


def build_longrun_view(
    system_state: Optional[Dict[str, Any]],
    *,
    task_id: str = "",
) -> Dict[str, Any]:
    state = read_longrun_state_from_system_state(system_state or {})
    current_task_id = _clean_text(task_id) or _clean_text(state.get("active_task_id")) or DEFAULT_LONGRUN_TASK_ID
    guard = _as_dict(state.get("guard_summary"))
    snapshot = _as_dict(state.get("task_snapshot"))
    chain = _as_dict(state.get("long_todo_chain"))
    if _clean_text(state.get("active_task_id")) != current_task_id:
        return {
            "ok": True,
            "task_id": current_task_id,
            "is_active_task": False,
            "active_task_id": _clean_text(state.get("active_task_id")),
            "message": "当前任务尚未成为守护主盯对象，等待前端激活后再显示实时摘要。",
            "guard_summary": {},
            "task_snapshot": {},
            "long_todo_chain": build_default_todo_chain(current_task_id),
            "resume_entry": {},
            "validation_rollout": _as_dict(state.get("validation_rollout")),
            "lease": _as_dict(state.get("lease")),
            "active_longrun_tasks": _as_list(state.get("active_longrun_tasks")),
        }
    return {
        "ok": True,
        "task_id": current_task_id,
        "is_active_task": True,
        "active_task_id": _clean_text(state.get("active_task_id")),
        "message": "",
        "guard_summary": guard,
        "task_snapshot": snapshot,
        "long_todo_chain": chain,
        "resume_entry": _as_dict(state.get("resume_entry")),
        "validation_rollout": _as_dict(state.get("validation_rollout")),
        "lease": _as_dict(state.get("lease")),
        "active_longrun_tasks": _as_list(state.get("active_longrun_tasks")),
    }
