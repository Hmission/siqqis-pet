"""Shared sovereignty checks for mutating agent-router commands."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SovereigntyResolution:
    ok: bool
    entry: dict[str, Any] | None = None
    agent_id: str | None = None
    error: dict[str, Any] | None = None


def _active_agents(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [entry for entry in state.get("active_agents", []) if isinstance(entry, dict)]


def _entry_agent_id(entry: dict[str, Any] | None) -> str | None:
    if not entry:
        return None
    return entry.get("id") or entry.get("agent_id")


def _terminal_entry(state: dict[str, Any], activation_id: str | None) -> dict[str, Any] | None:
    if not activation_id:
        return None
    terminal = state.get("terminal_activations") or {}
    entry = terminal.get(activation_id)
    return entry if isinstance(entry, dict) else None


def _find_activation_entry(state: dict[str, Any], activation_id: str | None) -> dict[str, Any] | None:
    if not activation_id:
        return None
    for entry in _active_agents(state):
        if entry.get("activation_id") == activation_id:
            return entry
    return None


def _find_session_agents(state: dict[str, Any], session_id: str) -> list[dict[str, Any]]:
    return [entry for entry in _active_agents(state) if entry.get("owner_session") == session_id]


def _reject(
    command: str,
    code: str,
    error: str,
    *,
    hint: str | None = None,
    **extra: Any,
) -> SovereigntyResolution:
    payload: dict[str, Any] = {
        "ok": False,
        "action": command,
        "code": code,
        "error": error,
    }
    if hint:
        payload["hint"] = hint
    payload.update({key: value for key, value in extra.items() if value is not None})
    # ADR-0402 U5：主权拒绝必须出声留痕（共桶期 activation 被回收→return 不可达曾静默）。
    # 单出口留痕，不覆写他窗；审计自身失败不得阻断拒绝。
    try:
        import json as _json
        import time as _time
        from pathlib import Path as _Path
        _log = _Path(__file__).resolve().parents[2] / "logs" / "sovereignty_reject_audit.jsonl"
        _log.parent.mkdir(parents=True, exist_ok=True)
        with _log.open("a", encoding="utf-8") as _fh:
            _fh.write(_json.dumps({"ts": _time.strftime("%Y-%m-%dT%H:%M:%S%z"), **payload}, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
    return SovereigntyResolution(ok=False, error=payload)


def resolve_mutation_target(
    state: dict[str, Any],
    *,
    session_id: str,
    command: str,
    activation_id: str | None = None,
    agent_id: str | None = None,
    no_target_ok: bool = False,
) -> SovereigntyResolution:
    """Resolve the activation a mutating command is allowed to touch.

    The contract is activation-first: an explicit activation wins; otherwise the
    current session must have exactly one active activation. Derived views and
    legacy focus fields may not pick a write target.

    R1 Entry Filter: scope active_agents to the current session only before any
    resolution logic. Foreign agents are invisible to this invocation; they never
    trigger ownership errors — they simply don't exist from this session's view.
    """
    # R1: Scope down to own-session agents to prevent cross-session interference.
    state["active_agents"] = [e for e in state.get("active_agents", []) if e.get("owner_session") == session_id]

    if activation_id:
        terminal = _terminal_entry(state, activation_id)
        if terminal:
            return _reject(
                command,
                "stale_activation_already_terminal",
                f"⛔ 旧 activation 已终态：{activation_id} 不能再次 {command}",
                hint="请先 gate/status 获取当前 active_activation_ids，再操作仍在岗的 activation",
                activation_id=activation_id,
                terminal=terminal,
            )
        entry = _find_activation_entry(state, activation_id)
        if not entry:
            return _reject(
                command,
                "activation_not_active",
                f"⛔ 未找到 activation_id={activation_id} 的活跃实例",
                hint="请先用 gate/status 查看当前会话 active_activation_ids",
                activation_id=activation_id,
            )
        owner = entry.get("owner_session")
        if owner != session_id:
            return _reject(
                command,
                "activation_owner_mismatch",
                f"⛔ 主权校验失败：activation({activation_id}) 属于其他窗口，当前窗口无权 {command}",
                hint="只能操作本窗口拥有的 activation",
                activation_id=activation_id,
            )
        return SovereigntyResolution(ok=True, entry=entry, agent_id=_entry_agent_id(entry))

    my_agents = _find_session_agents(state, session_id)
    if agent_id:
        matches = [entry for entry in my_agents if _entry_agent_id(entry) == agent_id]
        if len(matches) == 1:
            return SovereigntyResolution(ok=True, entry=matches[0], agent_id=agent_id)
        if len(matches) > 1:
            return _reject(
                command,
                "activation_ambiguous",
                f"⛔ 当前 session 存在多个 {agent_id} 活跃实例，{command} 目标不明确",
                hint="请使用 --activation-id 指定实例",
                active_activation_ids=[entry.get("activation_id") for entry in matches],
            )
        foreign = [
            entry
            for entry in _active_agents(state)
            if _entry_agent_id(entry) == agent_id and entry.get("owner_session") != session_id
        ]
        if foreign:
            return _reject(
                command,
                "activation_owner_mismatch",
                f"⛔ 主权校验失败：{agent_id} 属于其他窗口，当前窗口无权 {command}",
                hint="请改用本窗口 activation_id 或当前会话专工",
            )
        if no_target_ok:
            return SovereigntyResolution(ok=True, entry=None, agent_id=None)
        return _reject(
            command,
            "activation_not_active",
            f"⛔ 当前 session 没有 {agent_id} 的活跃实例",
            hint="请先 route 专工，或用 status 查看当前 activation",
        )

    if len(my_agents) == 1:
        entry = my_agents[0]
        return SovereigntyResolution(ok=True, entry=entry, agent_id=_entry_agent_id(entry))
    if len(my_agents) > 1:
        return _reject(
            command,
            "activation_ambiguous",
            f"⛔ 当前窗口存在多个活跃实例，{command} 目标不明确",
            hint="请使用 --activation-id 指定实例",
            active_activation_ids=[entry.get("activation_id") for entry in my_agents],
        )
    if no_target_ok:
        return SovereigntyResolution(ok=True, entry=None, agent_id=None)
    return _reject(
        command,
        "activation_not_active",
        "⛔ 当前窗口无活跃智能体，无法执行该操作",
        hint="请先 route 专工，或用 gate/status 查看当前会话状态",
    )


def mark_activation_terminal(
    state: dict[str, Any],
    *,
    entry: dict[str, Any] | None,
    session_id: str,
    status: str,
    command: str,
    timestamp: str,
) -> None:
    """Record a closed activation so stale commands can fail loudly."""
    activation_id = (entry or {}).get("activation_id")
    if not activation_id:
        return
    terminal = state.setdefault("terminal_activations", {})
    terminal[activation_id] = {
        "activation_id": activation_id,
        "agent_id": _entry_agent_id(entry),
        "trace_id": (entry or {}).get("trace_id"),
        "owner_session": (entry or {}).get("owner_session") or session_id,
        "status": status,
        "command": command,
        "closed_at": timestamp,
    }
    if len(terminal) > 200:
        for key in list(terminal.keys())[:-200]:
            terminal.pop(key, None)
