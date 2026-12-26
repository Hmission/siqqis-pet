# D-FORMAT:v1
"""
将 SIQQIS_CORE 主权快照 [build_sovereignty_payload] 投影为 Glass Bridge 可消费的 L0/L1/L2 形状（草案）。

跨仓库：OneTakeMVP Bridge 可 HTTP 拉本端或订阅扩展；协议字段与
`docs/research/rayneo_x_wiki/X3P_8001_GLASS_BRIDGE_WS_MESSAGES.schema.json` 对齐迭代。

不做：设备租约/审计（属 8001 Bridge）；不做 WebSocket 下推（属 Bridge 服务）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def project_sovereignty_to_glass_l012(sovereignty: Dict[str, Any]) -> Dict[str, Any]:
    """
    输入：[build_sovereignty_payload] 的 dict。
    输出：{ "l0": {type state.l0 形状...}, "l1": {...}, "l2": {...} }，供 Bridge 或联调存根。
    """
    focus = sovereignty.get("focus") or {}
    router = sovereignty.get("router") or {}
    schema = sovereignty.get("schema_version") or "sov-2.v1"

    trace = focus.get("current_trace_id") or ""
    act = focus.get("current_activation_id") or ""
    health = "green"
    if not trace and not act:
        health = "gray"

    headline = "SIQQIS_CORE 主权已同步"
    if trace:
        headline = f"追踪 {str(trace)[:10]}…"
    if act:
        headline = f"激活 {str(act)[:10]}…"

    gov_hint = ""
    if isinstance(router, dict):
        gov_hint = str(router.get("label") or router.get("current_trace_id") or "")[:120]

    l0: Dict[str, Any] = {
        "type": "state.l0",
        "health": health,
        "headline": headline,
        "updated_at": _utc_now_iso(),
        "voice_active": False,
        "cmd_window_deadline_ms": 0,
        "host_state": "CO_ATTENDING",
        "hud": {
            "host_state": "CO_ATTENDING",
            "sovereignty_schema": schema,
        },
        "governance_brief": gov_hint,
    }

    l1: Dict[str, Any] = {
        "type": "state.l1",
        "cards": [
            {
                "id": "sov_focus",
                "title": "焦点会话",
                "summary": f"session={focus.get('resolved_session_id') or '—'}",
                "severity": "gray",
            },
            {
                "id": "sov_trace",
                "title": "当前 trace",
                "summary": str(trace)[:200] if trace else "—",
                "severity": "gray",
            },
        ],
    }

    agents = focus.get("active_agents") or []
    topic = "主权态"
    detail = f"schema={schema}"
    if isinstance(agents, list) and agents:
        a0 = agents[0] if isinstance(agents[0], dict) else {}
        topic = str(a0.get("agent_id") or a0.get("id") or "agent")
        detail = f"phase={a0.get('phase', '—')}"

    l2: Dict[str, Any] = {
        "type": "state.l2",
        "topic": topic,
        "reason": "kernel_orrery 投影",
        "detail": detail,
        "actions": [{"id": "noop", "label": "了解"}],
    }

    return {
        "l0": l0,
        "l1": l1,
        "l2": l2,
        "projection": {"source": "glass_state_projection.v0", "generated_at": l0["updated_at"]},
    }


def glass_projection_envelope(
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """供 HTTP 层调用：先拉主权再投影。"""
    from siqqis_core.services.kernel_orrery_service import build_sovereignty_payload

    sov = build_sovereignty_payload(session_id=session_id)
    return project_sovereignty_to_glass_l012(sov)
