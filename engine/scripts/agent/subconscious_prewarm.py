"""
潜意识预热器：把守护进程心跳接到启动核刷新。

修改前置条件:
- 理解 `scripts/agent/agent_router_state.py` 中 session/activation 的归属规则
- 理解 `scripts/agent/subconscious_loader.py` 的 run_full_pipeline 注入语义

修改约束:
- 只做启动核预热与状态写盘，不能创建新的路由/执行副作用
- 无活跃会话时只能走 clean inject 的守夜态，不能伪造活跃任务
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import contextlib
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from utils.env_bootstrap import bootstrap

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        bootstrap()
except Exception:
    pass

from scripts.agent.agent_router_state import read_state
from scripts.agent.night_watch import build_night_watch_context
from scripts.agent.subconscious_loader import run_full_pipeline

RUNTIME_FILE = _KER() / "subconscious_runtime.json"
DEFAULT_AGENT_ID = "ye-xiao"
DEFAULT_IDLE_SESSION = "daemon-heartbeat"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromtimestamp(0, tz=timezone.utc)


def _pick_target_context(state: Dict[str, Any], requested_session: str = "") -> Dict[str, str]:
    active_agents = [entry for entry in list(state.get("active_agents") or []) if isinstance(entry, dict)]
    session_views = dict(state.get("session_views") or {})
    control_plane = dict(state.get("control_plane") or {})

    def _pick_for_session(session_id: str) -> Optional[Dict[str, str]]:
        entries = [entry for entry in active_agents if str(entry.get("owner_session", "") or "").strip() == session_id]
        if not entries:
            return None
        current_activation_id = str(((session_views.get(session_id) or {}).get("current_activation_id")) or "")
        entries.sort(
            key=lambda entry: (
                str(entry.get("activation_id", "") or "") == current_activation_id,
                _parse_iso(entry.get("last_heartbeat") or entry.get("routed_at")),
            ),
            reverse=True,
        )
        chosen = entries[0]
        return {
            "session_id": session_id,
            "agent_id": str(chosen.get("agent_id", "") or DEFAULT_AGENT_ID),
            "activation_id": str(chosen.get("activation_id", "") or ""),
            "trace_id": str(chosen.get("trace_id", "") or ""),
            "phase": str(chosen.get("phase", "") or ""),
            "source": "requested_session" if requested_session and session_id == requested_session else "session_owner",
        }

    if requested_session:
        picked = _pick_for_session(requested_session)
        if picked:
            return picked

    control_owner = str(control_plane.get("control_owner", "") or "").strip()
    if control_owner:
        picked = _pick_for_session(control_owner)
        if picked:
            return picked

    if not active_agents:
        return {}

    active_agents.sort(
        key=lambda entry: _parse_iso(entry.get("last_heartbeat") or entry.get("routed_at")),
        reverse=True,
    )
    chosen = active_agents[0]
    return {
        "session_id": str(chosen.get("owner_session", "") or ""),
        "agent_id": str(chosen.get("agent_id", "") or DEFAULT_AGENT_ID),
        "activation_id": str(chosen.get("activation_id", "") or ""),
        "trace_id": str(chosen.get("trace_id", "") or ""),
        "phase": str(chosen.get("phase", "") or ""),
        "source": "latest_active_agent",
    }


def _build_task_hint(target: Dict[str, str], state: Dict[str, Any], reason: str = "") -> str:
    long_chain_state = dict(state.get("long_chain_state") or {})
    summary = str(long_chain_state.get("task_summary", "") or "").strip()
    phase = str(target.get("phase", "") or long_chain_state.get("current_phase", "") or "").strip()
    reason_text = str(reason or "").strip()
    if summary:
        body = summary[:48]
    elif phase:
        body = f"{phase}_heartbeat"
    else:
        body = "heartbeat_prewarm"
    if reason_text:
        return f"{reason_text}:{body}"
    return body


def _write_runtime_snapshot(payload: Dict[str, Any]) -> None:
    RUNTIME_FILE.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run_once(session_id: str = "", reason: str = "heartbeat", idle_clean: bool = True) -> Dict[str, Any]:
    state = read_state() or {}
    target = _pick_target_context(state, requested_session=session_id)
    updated_at = _now_iso()
    night_watch = build_night_watch_context(
        state,
        session_id=(target.get("session_id", "") if target else session_id),
        has_active_target=bool(target),
        reason=reason,
    )

    if target:
        task_hint = _build_task_hint(target, state, reason=reason)
        pack = run_full_pipeline(
            agent_id=target["agent_id"],
            session_id=target["session_id"],
            task_hint=task_hint,
            inject=True,
            clean_inject=False,
            alarm_memory=night_watch.get("alarm_memory"),
            sleep_handoff=night_watch.get("sleep_handoff"),
        )
        result = {
            "ok": bool(pack.get("ok")),
            "mode": "active",
            "updated_at": updated_at,
            "session_id": target["session_id"],
            "agent_id": target["agent_id"],
            "activation_id": target.get("activation_id", ""),
            "trace_id": target.get("trace_id", ""),
            "task_hint": task_hint,
            "cache_hit": bool(pack.get("cache_hit")),
            "selected_mirror": str(pack.get("selected_mirror", "") or ""),
            "selected_mirror_source": str(pack.get("selected_mirror_source", "") or ""),
            "signals": list((pack.get("subconscious_embodied_pack") or {}).get("signals") or [])[:4],
            "self_mirror_brief": dict(pack.get("self_mirror_brief") or {}),
            "night_watch": night_watch,
            "error": str(pack.get("error", "") or ""),
        }
        _write_runtime_snapshot(result)
        return result

    if not idle_clean:
        result = {
            "ok": True,
            "mode": "idle_skip",
            "updated_at": updated_at,
            "session_id": "",
            "agent_id": "",
            "night_watch": night_watch,
            "error": "",
        }
        _write_runtime_snapshot(result)
        return result

    pack = run_full_pipeline(
        agent_id=DEFAULT_AGENT_ID,
        session_id=session_id or DEFAULT_IDLE_SESSION,
        task_hint="守夜待命",
        inject=True,
        clean_inject=True,
        alarm_memory=night_watch.get("alarm_memory"),
        sleep_handoff=night_watch.get("sleep_handoff"),
    )
    result = {
        "ok": bool(pack.get("ok")),
        "mode": "idle_clean",
        "updated_at": updated_at,
        "session_id": session_id or DEFAULT_IDLE_SESSION,
        "agent_id": DEFAULT_AGENT_ID,
        "task_hint": "守夜待命",
        "cache_hit": bool(pack.get("cache_hit")),
        "selected_mirror": str(pack.get("selected_mirror", "") or ""),
        "selected_mirror_source": str(pack.get("selected_mirror_source", "") or ""),
        "signals": list((pack.get("subconscious_embodied_pack") or {}).get("signals") or [])[:4],
        "self_mirror_brief": dict(pack.get("self_mirror_brief") or {}),
        "night_watch": night_watch,
        "error": str(pack.get("error", "") or ""),
    }
    _write_runtime_snapshot(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="潜意识预热器")
    parser.add_argument("--session", default="", help="优先预热指定 session")
    parser.add_argument("--reason", default="heartbeat", help="预热原因")
    parser.add_argument("--no-idle-clean", action="store_true", help="无活跃会话时跳过 clean inject")
    args = parser.parse_args()

    result = run_once(
        session_id=args.session,
        reason=args.reason,
        idle_clean=not args.no_idle_clean,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
