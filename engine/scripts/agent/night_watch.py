"""
夜巡时钟与闹钟记忆生成器。

修改前置条件:
- 理解 `state.long_chain_state` 的 `continuation_decision / closure_contract` 语义
- 理解 `scripts/agent/subconscious_loader.py` 的启动核只应注入极小出发信息

修改约束:
- 夜巡包只描述“何时再醒/为何再醒/是否长睡”，不能替代 route/return 真相对象
- 闭环后必须优先输出 `sleep_forever_until_manual_wake`，不能继续消耗夜巡槽位
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

DEFAULT_SLOT_INTERVAL_MINUTES = 90
DEFAULT_SLOT_BUDGET = "low_token"
DEFAULT_TOOL_BIAS = "32b_first|122b_on_demand"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_dt(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        return _now()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return _now()


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _pick_session_id(state: Dict[str, Any], session_id: str = "") -> str:
    explicit = str(session_id or "").strip()
    if explicit:
        return explicit
    control_owner = str(((state.get("control_plane") or {}).get("control_owner")) or "").strip()
    if control_owner:
        return control_owner
    session_views = dict(state.get("session_views") or {})
    if session_views:
        return sorted(session_views.keys())[0]
    return ""


def build_night_watch_context(
    state: Dict[str, Any],
    *,
    session_id: str = "",
    has_active_target: bool = False,
    reason: str = "",
) -> Dict[str, Any]:
    session_id = _pick_session_id(state, session_id=session_id)
    long_chain_state = dict(state.get("long_chain_state") or {})
    current_wave = dict(long_chain_state.get("current_wave") or {})
    transition_gate = dict(long_chain_state.get("transition_gate") or {})
    closure_contract = dict(long_chain_state.get("closure_contract") or {})
    continuation_decision = str(long_chain_state.get("continuation_decision", "") or "").strip()
    task_summary = str(long_chain_state.get("task_summary", "") or "").strip()
    recommended_next = str(long_chain_state.get("recommended_next", "") or "").strip()
    stop_reason = str(transition_gate.get("stop_reason", "") or "").strip()
    blocker = str(transition_gate.get("blocker", "") or "").strip()
    updated_at = _safe_dt(long_chain_state.get("updated_at") or current_wave.get("updated_at"))
    next_wake_at = updated_at + timedelta(minutes=DEFAULT_SLOT_INTERVAL_MINUTES)
    wake_reason = str(reason or "night_watch").strip() or "night_watch"

    if closure_contract.get("done") or continuation_decision == "close_chain":
        sleep_mode = "sleep_forever_until_manual_wake"
        mission = "本夜目标已闭环，保持长睡直到大王再次唤醒。"
        carry_over = "chain_closed"
        next_if_done = "sleep_forever_until_manual_wake"
        next_if_blocked = "manual_wake_only"
        needs_next_do = False
        next_wake = ""
        summary = "本夜已闭环，不再消耗后续 do。"
    elif continuation_decision in {"rework_current_wave", "stop_and_wait"}:
        sleep_mode = "scheduled_sleep"
        mission = task_summary or "继续当前波次收口或排障。"
        carry_over = blocker or stop_reason or "current_wave_not_closed"
        next_if_done = "sleep_forever_until_manual_wake"
        next_if_blocked = "use_recovery_slot"
        needs_next_do = True
        next_wake = _iso(next_wake_at)
        summary = "当前波次未闭环，保留下一次 do 作为补救/续接槽。"
    elif has_active_target or continuation_decision in {"continue_current_wave", "advance_next_wave"}:
        sleep_mode = "scheduled_sleep"
        mission = task_summary or "按当前长链继续推进。"
        carry_over = recommended_next or "continue_current_wave"
        next_if_done = "sleep_forever_until_manual_wake"
        next_if_blocked = "use_recovery_slot"
        needs_next_do = True
        next_wake = _iso(next_wake_at)
        summary = "当前仍在夜巡主线中，下一轮 do 仅在到点时消耗。"
    else:
        sleep_mode = "daemon_only"
        mission = "无活跃长链，仅保留守夜心跳。"
        carry_over = "idle_guard"
        next_if_done = "manual_wake_only"
        next_if_blocked = "manual_wake_only"
        needs_next_do = False
        next_wake = ""
        summary = "前台意识休眠，仅保留后台守夜。"

    alarm_memory = {
        "_type": "alarm_memory",
        "wake_reason": wake_reason,
        "wake_at": next_wake or "manual_only",
        "mission": mission[:80],
        "carry_over": carry_over[:80],
        "budget": DEFAULT_SLOT_BUDGET,
        "tool_bias": DEFAULT_TOOL_BIAS,
        "done_if": "closure_contract.done=true",
        "next_if_done": next_if_done,
        "next_if_blocked": next_if_blocked,
    }
    sleep_handoff = {
        "_type": "sleep_handoff",
        "state": sleep_mode,
        "summary": summary,
        "continue_policy": "done->sleep_forever | blocked->next_slot | idle->daemon_only",
        "next_wake_at": next_wake or "manual_only",
        "consume_next_do": needs_next_do,
    }
    return {
        "session_id": session_id,
        "status": (
            "closed"
            if sleep_mode == "sleep_forever_until_manual_wake"
            else ("sleeping" if sleep_mode == "scheduled_sleep" else "idle")
        ),
        "sleep_mode": sleep_mode,
        "needs_next_do": needs_next_do,
        "slot_interval_minutes": DEFAULT_SLOT_INTERVAL_MINUTES,
        "next_wake_at": next_wake,
        "alarm_memory": alarm_memory,
        "sleep_handoff": sleep_handoff,
        "source": {
            "continuation_decision": continuation_decision,
            "closure_status": str(closure_contract.get("status", "") or ""),
            "wave_status": str(current_wave.get("status", "") or ""),
        },
    }
