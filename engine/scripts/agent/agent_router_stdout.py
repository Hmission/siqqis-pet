"""Router stdout sovereignty helpers.

SIQQIS_CORE keeps full gate/return packets on disk while Cursor stdout receives a
small operational brief by default.
"""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from scripts.agent.agent_router_state import BASE_DIR, HOST, SESSION_RUNTIME_DIR, get_session_detail_path, get_session_runtime_dir

try:
    from scripts.agent.agent_router_browser_lease import inject_browser_lease
except Exception:

    def inject_browser_lease(packet: Any, owner_session: str | None = None) -> None:  # type: ignore
        return None


def _reap_browser_slots_before_lease() -> None:
    """Run reap before browser_lease injection to clear zombie slots.

    Gate/return 每次调用 emit_router_stdout 时自动触发，不阻塞主流程。
    若 pool 模块不可用（无 config/无依赖）则静默跳过。
    """
    try:
        from scripts.browser.browser_session_pool import reap_command
        result = reap_command()
        if result.get("ok") and result.get("reaped"):
            _reap_events.append(result["reaped"])
    except Exception:
        pass


FULL_STDOUT_ENV = "SIQQIS_ROUTER_STDOUT_FULL"
COMPACT_STDOUT_ENV = "SIQQIS_ROUTER_STDOUT_COMPACT"
_FAILED_STDOUT_STATUSES = frozenset({"failed", "error", "fail", "blocked", "denied", "rejected"})

# 模块级累计槽，非线程安全但 gate/return 串行调用，足够用于日志
_reap_events: list[list[dict]] = []


def _relpath(path: Path) -> str:
    try:
        return str(path.relative_to(BASE_DIR))
    except Exception:
        return str(path)


def _compact_value(value: Any, *, limit: int = 180) -> Any:
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, dict):
        return {str(k): _compact_value(v, limit=limit) for k, v in value.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_compact_value(v, limit=limit) for v in value[:8]]
    return value


def persist_full_packet(
    kind: str,
    packet: dict,
    *,
    session_id: str | None = None,
    trace_id: str | None = None,
) -> str | None:
    """Persist the full packet and return a repo-relative path."""
    try:
        sid = session_id or str(packet.get("session_id") or "")
        tid = trace_id or str(packet.get("trace_id") or "")
        path = get_session_detail_path(
            f"{kind}_full_packet",
            session_id=sid or None,
            trace_id=tid or None,
        )
        path.write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding="utf-8")
        return _relpath(path)
    except Exception:
        return None


def _build_gate_brief(packet: dict) -> dict:
    keys = [
        "gate",
        "session_id",
        "current_activation_id",
        "agent",
        "name",
        "agent_self",
        "current_agent",
        "current_agent_name",
        "current_agent_self",
        "governance_stage",
        "_display",
        "announcement",
        "hint",
        "gate_context_mode",
        "stale_recovered",
        "stale_recovery_preview",
        "must_route_to",
        "parallel_slots",
        "chain_info",
        "next_in_chain",
        "next_in_chain_advisory_only",
    ]
    out = {k: _compact_value(packet.get(k)) for k in keys if packet.get(k) not in (None, "", [], {})}
    for key in (
        "brief",
        "execution_guard",
        "next_action",
        "router_suggestion",
        "session_init",
        "session_contract",
        "browser_lease",
    ):
        value = packet.get(key)
        if value not in (None, "", [], {}):
            out[key] = _compact_value(value)
    # ── L0: KG骨架注入（gate brief 常驻）──
    _perception = packet.get("perception")
    if isinstance(_perception, dict):
        _ks = _perception.get("kg_skeleton")
        if _ks:
            out["kg_skeleton"] = _ks
        # §3 P0: kg_skeleton_loaded 显式标记
        if _perception.get("kg_skeleton_loaded"):
            out["kg_skeleton_loaded"] = True
        # L5: KG 查询提示
        _kqh = _perception.get("kg_query_hints")
        if isinstance(_kqh, dict) and _kqh:
            out["kg_query_hints"] = _kqh
    obs = packet.get("observability_identity")
    if isinstance(obs, dict):
        out["observability_identity"] = {
            k: _compact_value(obs.get(k))
            for k in ("control_plane", "gate_posture", "session_id", "specialist", "task_digest")
            if obs.get(k) not in (None, "", [], {})
        }
    return out


def _build_return_brief(packet: dict) -> dict:
    keys = [
        "ok",
        "action",
        "trace_id",
        "returned_from",
        "returned_activation_id",
        "returned_from_name",
        "status",
        "source",
        "duration_seconds",
        "has_governance",
        "skip_governance",
        "_display",
        "suggested_next_agent",
        "suggested_next_agent_name",
        "next_in_chain",
        "next_in_chain_advisory_only",
        "chain_info",
        "governance_background",
        "governance_deferred",
        "next_governance_agent",
        "progress_pointer",
        "detail_file",
    ]
    out = {k: _compact_value(packet.get(k)) for k in keys if packet.get(k) not in (None, "", [], {})}
    for key in (
        "brief",
        "return_closure",
        "validation_packet",
        "repo_hygiene_packet",
        "git_packet",
        "memory_bus",
        "execution_guard",
        "next_action",
        "router_suggestion",
        "session_memory",
        "risk_assessment",
        "auto_claim",
        "auto_release",
        "browser_lease",
        "return_learning",
    ):
        value = packet.get(key)
        if value not in (None, "", [], {}):
            out[key] = _compact_value(value)
    return out


def compact_router_stdout_enabled(*, verbose: bool = False) -> bool:
    """CLI/env compact affects stdout only; explicit full output takes precedence."""
    return not verbose and os.environ.get(FULL_STDOUT_ENV) != "1" and os.environ.get(COMPACT_STDOUT_ENV) == "1"


def _router_packet_failed(packet: dict) -> bool:
    """Share the no-clipping failure boundary between compact selection and output mode."""
    return bool(packet.get("ok") is False or str(packet.get("status") or "").lower() in _FAILED_STDOUT_STATUSES or packet.get("error"))


def _collect_compact_diagnostics(value: Any, path: str, out: list[dict]) -> None:
    """Keep omitted warnings and failure branches verbatim, including nested ones."""
    if isinstance(value, dict):
        if _router_packet_failed(value) or value.get("blocking") is True or str(value.get("status") or "").lower() in ("needs_review", "warn", "warning"):
            out.append({"path": path, "value": deepcopy(value)})
            return
        for key, item in value.items():
            item_path = f"{path}.{key}"
            if any(word in str(key).lower() for word in ("warning", "error", "failure", "exception")) and item not in (None, "", [], {}):
                out.append({"path": item_path, "value": deepcopy(item)})
            else:
                _collect_compact_diagnostics(item, item_path, out)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _collect_compact_diagnostics(item, f"{path}[{index}]", out)


def build_compact_router_packet(kind: str, packet: dict) -> dict:
    """Operational stdout view for gate/route/return, never a lifecycle mutation."""
    if _router_packet_failed(packet):
        return deepcopy(packet)
    keys = {
        "ok", "action", "gate", "status", "session_id", "trace_id", "activation_id", "current_activation_id",
        "agent", "agent_id", "returned_from", "returned_activation_id", "governance_stage", "_display",
        "skill_path", "skill_source", "execution_guard", "session_init", "session_contract", "routing_authority",
        "recon_evidence", "recon_gate", "recon_commands", "token_guard", "return_closure", "validation_packet",
        "return_learning", "next_action", "must_route_to", "auto_claim", "auto_release", "browser_lease",
        "detail_file", "full_packet_file", "parallel_remaining", "parallel_slots", "task_handle",
    }
    out = {key: deepcopy(value) for key, value in packet.items() if key in keys and value not in (None, "", [], {})}
    handle = packet.get("task_handle")
    if isinstance(handle, dict):
        out["task_handle"] = {
            key: deepcopy(handle[key]) for key in ("activation", "sovereignty", "execution")
            if handle.get(key) not in (None, "", [], {})
        }
    brief = packet.get("brief")
    if isinstance(brief, dict):
        permissions = {key: deepcopy(brief[key]) for key in ("exec_permission", "human_brief", "auto_brief") if key in brief}
        if permissions:
            out["brief"] = permissions
    diagnostics: list[dict] = []
    for key, value in packet.items():
        if key in out and key != "task_handle":
            continue
        if any(word in str(key).lower() for word in ("warning", "error", "failure", "exception")) and value not in (None, "", [], {}):
            diagnostics.append({"path": key, "value": deepcopy(value)})
        else:
            _collect_compact_diagnostics(value, key, diagnostics)
    if diagnostics:
        out["diagnostics"] = diagnostics
    return out


def emit_compact_router_stdout(kind: str, packet: dict, *, full_path: str | None = None) -> None:
    """Shared output-only exit: route calls directly; gate/return pass their persisted path."""
    full_path = full_path or persist_full_packet(kind, packet)
    if not full_path:
        out = deepcopy(packet)
        out["stdout_mode"] = "full"
        out["stdout_warning"] = "full_packet_persist_failed; compact omitted no fields"
    else:
        out = build_compact_router_packet(kind, packet)
        out["stdout_mode"] = "full" if _router_packet_failed(packet) else "compact"
        out["full_packet_file"] = full_path
    print(json.dumps(out, ensure_ascii=False, separators=(",", ":")), flush=True)


def emit_router_stdout(kind: str, packet: dict, *, verbose: bool = False, indent: int | None = None) -> None:
    """Print either the full packet or a brief packet while preserving the full file."""
    # W2 · BROWSER_MCP_LEASE_SOP §三：浏览器槽位状态注入（gate/return 出口最后一公里）
    # · packet 在此处被原样写盘并构建 brief，注入须发生在 deepcopy 之前以使两份均带 browser_lease。
    # · helper 自身吞所有异常 + setdefault None，保证 router 主流程零阻塞。
    if kind in ("gate", "return"):
        try:
            _reap_browser_slots_before_lease()
        except Exception:
            pass
        try:
            inject_browser_lease(packet)
        except Exception:
            pass
    # ADR-0200 Phase 8b: Router 生命周期 state_compass 注入（6D D5 态维度闭环）
    try:
        from services.execution_engine.state_compass import build_state_compass
        if kind == "gate":
            packet["state_compass"] = build_state_compass("idle").to_dict()
        elif kind == "route":
            _aid = packet.get("agent_id") or packet.get("current_agent", "unknown")
            packet["state_compass"] = build_state_compass("agent_active", {"agent_id": _aid}).to_dict()
        elif kind == "return":
            _rs = packet.get("status", "unknown")
            packet["state_compass"] = build_state_compass(
                "completed" if _rs == "success" else "failed",
                {"return_status": _rs},
            ).to_dict()
    except Exception:
        pass  # 观测不为 SPOF
    full_packet = deepcopy(packet)
    full_path = persist_full_packet(kind, full_packet)

    # ── 非 Cursor 宿主独立窗口锚点（qoder/dsh） ──────────
    # 每个窗口写自己的 per-session 目录，不碰共享文件，杜绝多窗口竞态。
    # session_anchor.json → 漏斗记忆总线可消费的轻量索引。
    # gate_full_packet.json 已在 persist_full_packet 写入同一目录。
    if kind == "gate" and HOST in ("qoder", "dsh"):
        try:
            sid = packet.get("session_id") or packet.get("session_contract", {}).get("resolved_session_id")
            if sid:
                import datetime as _dt
                # Qoder bash runs in BASE_DIR (local), but get_session_runtime_dir
                # resolves to NAS UNC path (_DATA_ROOT). When these diverge (e.g.
                # SIQQIS_STORAGE_ROOT is a UNC share not mapped to the same drive),
                # Qoder cannot read the anchor. Use BASE_DIR-relative path for
                # Qoder-specific artifacts so the bash shell can always see them.
                from scripts.agent.agent_router_state import BASE_DIR as _base
                runtime_dir = _base / "data" / "session_runtime" / str(sid)
                runtime_dir.mkdir(parents=True, exist_ok=True)
                # ADR-0200 v2.0: 跨窗口可见性增强
                from scripts.agent.session_registry import (
                    resolve_qoder_task_id,
                    get_session_title,
                    _now_utc_iso,
                )
                qoder_task_id = resolve_qoder_task_id(str(sid)) if HOST == "qoder" else ""
                tab_name = get_session_title(qoder_task_id) if qoder_task_id else ""
                anchor = {
                    "session_id": str(sid),
                    "host": HOST,
                    "gate_ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                    "last_active_ts": _now_utc_iso(),
                    "status": "active",
                    "qoder_task_id": qoder_task_id,
                    "tab_name": tab_name,
                    "task_label": "",
                    "trace_id": packet.get("trace_id"),
                    "agent_id": packet.get("agent"),
                    "agent_name": packet.get("name"),
                    "schema_version": "2.0",
                }
                if HOST == "dsh":
                    anchor["dsh_session_id"] = os.environ.get("DSH_SESSION_ID", "")
                anchor_file = runtime_dir / "session_anchor.json"
                anchor_file.write_text(
                    json.dumps(anchor, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        except Exception:
            pass

    # ── ADR-0200: route/return anchor writeback ──────────
    # 回写 agent_id / task_label / status 到已有 anchor，保持跨窗口可见性保鲜。
    if kind in ("route", "return") and HOST in ("qoder", "dsh"):
        try:
            from scripts.agent.session_registry import update_anchor, _now_utc_iso
            sid = os.environ.get("DWS_SESSION", "")
            if sid:
                if kind == "route":
                    update_anchor(sid, {
                        "agent_id": packet.get("agent", ""),
                        "agent_name": packet.get("name", ""),
                        "task_label": (packet.get("context") or "")[:80],
                        "last_active_ts": _now_utc_iso(),
                        "status": "active",
                    })
                else:  # return
                    update_anchor(sid, {
                        "last_active_ts": _now_utc_iso(),
                        "status": "idle",
                    })
        except Exception:
            pass

    full_stdout = verbose or os.environ.get(FULL_STDOUT_ENV) == "1"
    if full_stdout:
        if full_path:
            full_packet.setdefault("full_packet_file", full_path)
        print(json.dumps(full_packet, ensure_ascii=False, indent=indent), flush=True)
        return

    if compact_router_stdout_enabled(verbose=verbose):
        emit_compact_router_stdout(kind, packet, full_path=full_path)
        return

    if kind == "return":
        brief = _build_return_brief(packet)
    else:
        brief = _build_gate_brief(packet)

    # ── KG Semantic Lens 上下文注入 ────────────────────────
    # 当 gate/route 已绑定 agent 时，将其知识图谱语义透镜注入 brief。
    # LLM 据此了解当前专工的适用关系家族和权重偏置。
    if kind == "gate" and packet.get("agent"):
        try:
            from scripts.search.agent_lens_map import get_lens, get_effective_families

            agent_id = packet.get("agent")
            lens = get_lens(agent_id)
            if lens:
                brief["kg_lens"] = _compact_value({
                    "agent_id": agent_id,
                    "effective_families": get_effective_families(lens),
                    "weight_bias": lens.get("weight_bias", {}),
                })
        except Exception:
            pass

    # ── ADR-0200: 跨窗口可见性注入 ──────────────────────
    # gate 时将同级窗口列表注入 brief，让 agent 开工即知全局。
    if kind == "gate" and HOST in ("qoder", "dsh"):
        try:
            from scripts.agent.session_registry import get_cross_window_dict
            current_sid = packet.get("session_id") or packet.get("session_contract", {}).get("resolved_session_id", "")
            cross = get_cross_window_dict(str(current_sid))
            if cross.get("total_peers", 0) > 0:
                brief["cross_window"] = cross
        except Exception:
            pass

    brief["stdout_mode"] = "brief"
    if full_path:
        brief["full_packet_file"] = full_path
        brief["full_packet_hint"] = f"Use {FULL_STDOUT_ENV}=1 or --verbose for full stdout."
    entrypoints = packet.get("detail_entrypoints")
    if isinstance(entrypoints, dict) and entrypoints:
        brief["detail_entrypoints"] = _compact_value(entrypoints)
    print(json.dumps(brief, ensure_ascii=False, indent=indent), flush=True)
