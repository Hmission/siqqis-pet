"""长短链判型与协作决策辅助模块。

从 agent_router_commands.py 拆出，承接任务形态判定、链路策略、长链状态与协作下一跳计算，
用于降低主命令文件体积并保持 route/gate/return 的既有契约不变。
"""

from __future__ import annotations

import json
import re

from scripts.agent.agent_router_registry import AGENT_REGISTRY
from scripts.agent.agent_router_state import BASE_DIR, now
from scripts.agent.continuity_contract import build_task_context_contract, load_capability_pressure
from scripts.agent.failure_taxonomy import classify_failure_taxonomy


__siqqis_core_manifest__ = {   'dimension': 'decision',
    'description': '长短链判型与协作决策：任务形态判定、链路策略、长链状态与协作下一跳计算',
    'capabilities': [   {   'id': 'chain_shape_decision',
                            'type': 'module',
                            'tier': 'core',
                            'description': '从 agent_router_commands 拆出的决策辅助面：判任务形态/选链路策略/算协作下一跳，保持 '
                                           'route/gate/return 契约不变',
                            'health_probe': {   'method': 'file_exists',
                                                'target': 'scripts/agent/agent_router_chain_decisions.py'},
                            'upstream': [   'scripts/agent/agent_router_registry.py',
                                            'scripts/agent/agent_router_state.py',
                                            'scripts/agent/continuity_contract.py',
                                            'scripts/agent/failure_taxonomy.py'],
                            'downstream': ['scripts/agent/agent_router_commands.py'],
                            'observability_surface': {   'siqqis_panel': None,
                                                         'api_endpoint': None,
                                                         'rationale_if_none': '决策辅助模块 · 无独立面板 · '
                                                                              '决策结果经 agent_router '
                                                                              '的 route/gate/return '
                                                                              '落 session_runtime 与 '
                                                                              'chain_logs 可观测'}}]}


def _context_requires_code_write(task_context: str | None, agent_id: str | None) -> bool:
    text = str(task_context or "").lower()
    maintenance_keywords = (
        "清理",
        "收尾",
        "治理",
        "归档",
        "回收",
        "清空",
        "整理",
        "cleanup",
        "clean up",
        "autoclean",
        "stash",
        "暂存",
        "rebase",
        "merge",
    )
    code_keywords = (
        "修",
        "改",
        "实现",
        "开发",
        "重构",
        "bug",
        "debug",
        "fix",
        "refactor",
        "api",
        "endpoint",
        "python",
        "js",
        "ts",
        "tsx",
        "commit",
        "git",
        "测试",
        "test",
    )
    non_code_keywords = (
        "文档",
        "规划",
        "方案",
        "评审",
        "复盘",
        "简报",
        "分析",
        "对齐",
        "总结",
        "讨论",
    )
    if text:
        # 优先把治理/清理意图识别为非业务改码，避免单窗 develop 清理时被误踢入 worktree。
        if any(k in text for k in maintenance_keywords):
            return False
        if any(k in text for k in code_keywords):
            return True
        if any(k in text for k in non_code_keywords):
            return False

    agent = AGENT_REGISTRY.get(agent_id or "", {})
    summary = str(agent.get("summary", ""))
    if "不写业务代码" in summary or "只做规划和调度" in summary:
        return False
    return True


def _is_analysis_only_intent(text: str | None) -> bool:
    t = str(text or "").lower()
    if not t:
        return False
    keys = (
        "只分析",
        "只要分析",
        "不要执行",
        "不要开发",
        "先分析",
        "等我确认",
        "简报",
        "只简报",
        "read only",
        "analysis only",
        "no execute",
        "no coding",
    )
    return any(k in t for k in keys)


def _is_confirm_release_intent(text: str | None) -> bool:
    t = str(text or "").lower()
    if not t:
        return False
    keys = (
        "执行",
        "确认执行",
        "开始执行",
        "可以开发",
        "开始开发",
        "do",
        "go ahead",
        "proceed",
        "implement now",
    )
    return any(k in t for k in keys)


def _is_write_execution_intent(text: str | None, agent_id: str | None) -> bool:
    t = str(text or "")
    if _context_requires_code_write(t, agent_id):
        return True
    lower = t.lower()
    keys = ("fix", "implement", "refactor", "改代码", "修复", "开发", "实现")
    return any(k in lower for k in keys)


_TASK_SHAPE_DISCOVER_KEYS = (
    "新链路",
    "发现链路",
    "创建链路",
    "双路",
    "两路",
    "新能力",
    "能力升级",
    "discover chain",
    "new chain",
    "dual chain",
    "new capability",
)
_TASK_SHAPE_REUSE_KEYS = (
    "复用",
    "沿用",
    "调用现有链路",
    "走现有链路",
    "既有链路",
    "reuse",
    "reuse chain",
    "existing chain",
)
_TASK_SHAPE_LONG_KEYS = (
    "规划",
    "方案",
    "架构",
    "多步",
    "多波次",
    "升级",
    "拆解",
    "长链",
    "跨域",
    "全局",
    "系统级",
    "里程碑",
    "契约",
    "生长",
    "plan",
    "design",
)
_AUDIT_ONLY_AGENT_IDS = {"di-ting", "xie-zhi"}
_CHAIN_MAP_FILE = BASE_DIR / "docs" / "platform" / "SYSTEM_CHAIN_MAP.md"
_CAPABILITY_MANIFEST_FILE = BASE_DIR / "config" / "capability_manifest.json"
_CHAIN_CATALOG_CACHE = {"mtime": None, "data": []}
_CAPABILITY_CATALOG_CACHE = {"mtime": None, "data": []}


def _split_match_terms(*parts: str) -> list[str]:
    tokens: list[str] = []
    seen = set()
    raw = " ".join(str(part or "") for part in parts)
    for token in re.findall(r"[A-Za-z0-9_\-./]+|[\u4e00-\u9fff]{2,}", raw.lower()):
        for piece in re.split(r"[_\-/.:]+", token):
            piece = piece.strip()
            if len(piece) < 2:
                continue
            if piece in {"chain", "wave", "scripts", "agent", "data", "core"}:
                continue
            if piece in seen:
                continue
            seen.add(piece)
            tokens.append(piece)
    return tokens[:20]


def _load_system_chain_catalog() -> list[dict]:
    try:
        mtime = _CHAIN_MAP_FILE.stat().st_mtime
    except OSError:
        return []
    if _CHAIN_CATALOG_CACHE["mtime"] == mtime:
        return list(_CHAIN_CATALOG_CACHE["data"])
    try:
        content = _CHAIN_MAP_FILE.read_text(encoding="utf-8")
    except OSError:
        return []

    lines = content.splitlines()
    entries: list[dict] = []
    current: dict | None = None
    heading_re = re.compile(r"^###\s+((?:DC|BC|EC|MC|CC|AC|GOV|PATROL|M0)\S*)\s*[：:—-]\s*(.+)$")

    for line in lines:
        stripped = line.strip()
        match = heading_re.match(stripped)
        if match:
            if current:
                current["terms"] = _split_match_terms(
                    current["chain_id"], current["title"], " ".join(current["snippets"])
                )
                entries.append(current)
            current = {
                "chain_id": match.group(1),
                "title": match.group(2).strip(),
                "snippets": [],
            }
            continue
        if current and stripped.startswith("- **") and len(current["snippets"]) < 6:
            current["snippets"].append(stripped)

    if current:
        current["terms"] = _split_match_terms(current["chain_id"], current["title"], " ".join(current["snippets"]))
        entries.append(current)

    _CHAIN_CATALOG_CACHE["mtime"] = mtime
    _CHAIN_CATALOG_CACHE["data"] = entries
    return list(entries)


def _load_capability_catalog() -> list[dict]:
    try:
        mtime = _CAPABILITY_MANIFEST_FILE.stat().st_mtime
    except OSError:
        return []
    if _CAPABILITY_CATALOG_CACHE["mtime"] == mtime:
        return list(_CAPABILITY_CATALOG_CACHE["data"])
    try:
        manifest = json.loads(_CAPABILITY_MANIFEST_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []

    entries: list[dict] = []
    for dimension_id, dimension in (manifest.get("dimensions") or {}).items():
        dimension_name = str(dimension.get("name", "") or dimension_id)
        for capability in dimension.get("capabilities") or []:
            file_path = str(capability.get("file", "") or "").replace("\\", "/")
            cap_id = str(capability.get("id", "") or "")
            entry = {
                "capability_id": cap_id,
                "dimension": dimension_id,
                "dimension_name": dimension_name,
                "file": file_path,
                "type": str(capability.get("type", "") or ""),
                "tier": str(capability.get("tier", "") or ""),
                "terms": _split_match_terms(
                    dimension_id,
                    dimension_name,
                    cap_id,
                    file_path,
                    capability.get("type", ""),
                    " ".join(capability.get("upstream") or []),
                    " ".join(capability.get("downstream") or []),
                ),
            }
            entries.append(entry)

    _CAPABILITY_CATALOG_CACHE["mtime"] = mtime
    _CAPABILITY_CATALOG_CACHE["data"] = entries
    return list(entries)


def _score_catalog_matches(task_context: str | None, entries: list[dict], *, limit: int = 3) -> list[dict]:
    text = str(task_context or "").lower()
    if not text:
        return []
    matches: list[dict] = []
    for entry in entries:
        terms = [term for term in (entry.get("terms") or []) if term and term in text]
        if not terms:
            continue
        match = dict(entry)
        match["matched_terms"] = terms[:5]
        match["score"] = len(terms)
        matches.append(match)
    matches.sort(
        key=lambda item: (-int(item.get("score", 0)), len(str(item.get("title", item.get("capability_id", "")))))
    )
    return matches[:limit]


def _default_specialists_for_chain(chain_id: str) -> list[str]:
    if chain_id.startswith("DC-"):
        return ["qing-she-ya-tou", "hei-xiong-jing"]
    if chain_id.startswith("EC-"):
        return ["zhuo-mu-niao", "hei-xiong-jing"]
    if chain_id.startswith("CC-"):
        return ["chuan-shan-jia", "hei-xiong-jing"]
    if chain_id.startswith("GOV-"):
        return ["ye-xiao", "lao-gui", "xie-zhi"]
    if chain_id.startswith("AC-"):
        return ["hong-yan", "qing-she-ya-tou"]
    if chain_id.startswith("BC-"):
        return ["hong-yan", "hei-xiong-jing", "qing-she-ya-tou"]
    if chain_id.startswith("MC-"):
        return ["zhuo-mu-niao", "hong-yan"]
    if chain_id.startswith("M0."):
        return ["hong-yan", "lao-gui"]
    return []


def _recommend_specialists_from_chain_matches(
    chain_matches: list[dict],
    *,
    current_agent: str | None = None,
    limit: int = 4,
) -> list[str]:
    ranked: list[tuple[str, int]] = []
    seen: set[str] = set()
    for match in chain_matches:
        chain_id = str(match.get("chain_id", "") or "")
        title = str(match.get("title", "") or "")
        snippets = " ".join(match.get("snippets") or [])
        hit_text = " ".join([chain_id, title, snippets])
        dynamic_hits = _collect_agent_keyword_hits(hit_text, limit=6)
        ordered = [item["agent_id"] for item in dynamic_hits] + _default_specialists_for_chain(chain_id)
        score = int(match.get("score", 0) or 0)
        for idx, agent_id in enumerate(ordered):
            if agent_id == current_agent:
                continue
            bonus = max(score - idx, 1)
            ranked.append((agent_id, bonus))
    totals: dict[str, int] = {}
    for agent_id, score in ranked:
        totals[agent_id] = totals.get(agent_id, 0) + score
    ordered_totals = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    candidates: list[str] = []
    for agent_id, _score in ordered_totals:
        if agent_id in seen:
            continue
        seen.add(agent_id)
        candidates.append(agent_id)
        if len(candidates) >= limit:
            break
    return candidates


def _build_collaboration_actions(
    current_agent: str | None,
    chain_decision: dict | None,
    specialist_decision: dict | None,
) -> list[dict]:
    chain_decision = dict(chain_decision or {})
    specialist_decision = dict(specialist_decision or {})
    recommended_chain = str(chain_decision.get("recommended_chain", "") or "")
    chain_execution_mode = str(chain_decision.get("chain_execution_mode", "") or "")
    chain_strategy = str(chain_decision.get("chain_strategy", "") or "")
    bridge_reason = str(chain_decision.get("bridge_reason", "") or "")
    recommended_next = str(specialist_decision.get("recommended_next", "") or "")
    candidates = [
        aid for aid in (specialist_decision.get("next_specialist_candidates") or []) if aid and aid != current_agent
    ]
    collaborators = [aid for aid in (specialist_decision.get("collaborators") or []) if aid and aid != current_agent]

    actions: list[dict] = []

    def _advisory_tool(kind: str) -> str:
        if kind in {"route", "handoff"}:
            return "router_route_suggestion"
        return "continue_or_return"

    def _append_action(kind: str, target_agent: str | None, reason: str, priority: str) -> None:
        tool = _advisory_tool(kind)
        args: dict[str, str] = {}
        if kind == "route":
            if target_agent:
                args = {"agent_id": target_agent}
        elif kind == "handoff":
            if target_agent:
                args = {"agent_id": target_agent}
        elif kind == "continue":
            if current_agent:
                args = {"agent_id": current_agent}
        target_name = AGENT_REGISTRY.get(target_agent or "", {}).get("name", target_agent or "")
        actions.append(
            {
                "kind": kind,
                "tool": tool,
                "priority": priority,
                "target_agent": target_agent or "",
                "target_name": target_name,
                "args": args,
                "reason": reason,
                "chain_id": recommended_chain,
                "chain_execution_mode": chain_execution_mode,
                "chain_strategy": chain_strategy,
                "advisory_only": kind in {"route", "handoff"},
                "requires_explicit_route": kind in {"route", "handoff"},
            }
        )

    if recommended_next:
        base_reason = f"按 {recommended_chain} 推荐下一跳" if recommended_chain else "按当前协作判型推荐下一跳"
        reason = f"{base_reason} | bridge: {bridge_reason}" if bridge_reason else base_reason
        _append_action("handoff" if current_agent else "route", recommended_next, reason, "primary")

    fallback_pool = []
    for agent_id in candidates + collaborators:
        if agent_id != recommended_next and agent_id not in fallback_pool:
            fallback_pool.append(agent_id)
    for agent_id in fallback_pool[:2]:
        base_reason = f"{recommended_chain or '当前链路'} 备选专工"
        reason = f"{base_reason} | bridge: {bridge_reason}" if bridge_reason else base_reason
        _append_action("handoff" if current_agent else "route", agent_id, reason, "fallback")

    if not actions and current_agent:
        _append_action("continue", current_agent, "当前主责专工继续推进", "primary")
    elif not actions:
        _append_action("route", "", "根据当前判型选择专工并路由", "primary")
    return actions


def _pick_next_action_from_collaboration(
    collaboration_actions: list[dict] | None,
    *,
    fallback: dict | None = None,
) -> dict:
    actions = list(collaboration_actions or [])
    primary = next((item for item in actions if item.get("priority") == "primary"), None)
    if not primary:
        return dict(fallback or {})
    result = {
        "tool": primary.get("tool", ""),
        "hint": primary.get("reason", ""),
    }
    target_agent = str(primary.get("target_agent", "") or "")
    args = dict(primary.get("args") or {})
    if args:
        result["args"] = args
    elif primary.get("tool") == "continue_or_return" and target_agent:
        result["agent_id"] = target_agent
    elif primary.get("tool") == "router_route_suggestion" and target_agent:
        result["args"] = {"agent_id": target_agent}
    if primary.get("advisory_only"):
        result["advisory_only"] = True
        result["requires_explicit_route"] = bool(primary.get("requires_explicit_route"))
    return result


def _pick_next_action_from_long_chain(
    long_chain_state: dict | None,
    *,
    fallback: dict | None = None,
) -> dict:
    long_chain_state = dict(long_chain_state or {})
    transition_gate = dict(long_chain_state.get("transition_gate") or {})
    current_wave = dict(long_chain_state.get("current_wave") or {})
    closure_contract = dict(long_chain_state.get("closure_contract") or {})
    continuation_decision = str(long_chain_state.get("continuation_decision", "") or "")

    transition_status = str(transition_gate.get("status", "") or "")
    next_target_agent = str(transition_gate.get("next_target_agent", "") or "")
    next_action_tool = str(transition_gate.get("next_action_tool", "") or "")
    blocker = str(transition_gate.get("blocker", "") or "")
    owner_agent = str(current_wave.get("owner_agent", "") or long_chain_state.get("owner_agent", "") or "")
    closure_status = str(closure_contract.get("status", "") or "")

    if continuation_decision in {"advance_next_wave", "close_chain"} and transition_status == "ready":
        if next_target_agent:
            return {
                "tool": "router_route_suggestion",
                "args": {"agent_id": next_target_agent},
                "hint": f"当前波已通过，建议由硅炁 route 到下一波专工 {next_target_agent}",
                "advisory_only": True,
                "requires_explicit_route": True,
            }
        if closure_status == "closed":
            return (
                {
                    "tool": "continue_or_return",
                    "hint": "当前长链已闭环，可收口 return 或开启新任务",
                    "args": {"agent_id": owner_agent},
                }
                if owner_agent
                else {
                    "tool": "continue_or_return",
                    "hint": "当前长链已闭环，可收口 return 或开启新任务",
                }
            )

    if continuation_decision in {"rework_current_wave", "stop_and_wait"} or transition_status == "blocked":
        hint = f"当前波未通过，先处理阻断: {blocker}" if blocker else "当前波未通过，先回到本波修复"
        if owner_agent:
            return {
                "tool": "continue_or_return",
                "args": {"agent_id": owner_agent},
                "hint": hint,
            }
        return {"tool": "continue_or_return", "hint": hint}

    return dict(fallback or {})


def _long_chain_stage_for_phase(phase: str, *, validation_status: str = "", return_status: str = "") -> str:
    if phase == "gate":
        return "gate_check"
    if phase == "route":
        return "route_execute"
    if phase == "return":
        if validation_status == "passed" and return_status == "success":
            return "verify_close"
        if return_status in {"failed", "partial"}:
            return "verify_rework"
        return "return_review"
    return "observe"


def _normalize_long_chain_next_action_tool(next_action: dict | None) -> str:
    tool = str((next_action or {}).get("tool", "") or "")
    if tool in {"agent_route", "agent_handoff"}:
        return "router_route_suggestion"
    return tool


def _build_long_chain_state(
    *,
    state: dict,
    session_id: str,
    phase: str,
    trace_id: str = "",
    activation_id: str = "",
    task_context: str | None = None,
    chain_decision: dict | None = None,
    specialist_decision: dict | None = None,
    next_action: dict | None = None,
    return_status: str = "",
    validation_status: str = "",
    next_agent: str = "",
) -> dict:
    chain_decision = dict(chain_decision or {})
    specialist_decision = dict(specialist_decision or {})
    next_action = dict(next_action or {})
    existing = dict(state.get("long_chain_state") or {})
    existing_wave = dict(existing.get("current_wave") or {})

    effective_trace_id = str(trace_id or existing.get("trace_id", "") or state.get("trace_id", "") or "")
    long_chain_id = str(existing.get("long_chain_id") or f"LC-01:{session_id}:{(effective_trace_id or 'pending')[:8]}")
    stage = _long_chain_stage_for_phase(
        phase,
        validation_status=validation_status,
        return_status=return_status,
    )

    wave_index = int(existing.get("wave_index") or 0)
    if phase == "route":
        if activation_id and activation_id != str(existing_wave.get("activation_id", "") or ""):
            wave_index += 1
        elif wave_index <= 0:
            wave_index = 1
    elif wave_index <= 0 and activation_id:
        wave_index = 1

    wave_id = str(existing_wave.get("wave_id") or "")
    if wave_index > 0:
        wave_id = f"wave-{wave_index:03d}"

    owner_agent = str(specialist_decision.get("owner", "") or existing.get("owner_agent", "") or "")
    recommended_next = str(
        next_agent or specialist_decision.get("recommended_next", "") or existing.get("recommended_next", "") or ""
    )
    recommended_chain = str(chain_decision.get("recommended_chain", "") or existing.get("recommended_chain", "") or "")
    chain_strategy = str(chain_decision.get("chain_strategy", "") or existing.get("chain_strategy", "") or "")
    task_shape = str(chain_decision.get("task_shape", "") or existing.get("task_shape", "") or "")
    task_summary = str(task_context or existing.get("task_summary", "") or "").strip()
    confirm_lock = dict(state.get("confirm_lock") or {})
    drift_lock = dict(state.get("drift_lock") or {})
    governance_pending = dict(state.get("governance_pending") or {})

    if phase == "return":
        if return_status == "success" and validation_status == "passed":
            wave_status = "passed"
        elif return_status in {"failed", "partial"}:
            wave_status = "needs_rework"
        else:
            wave_status = "returned"
    else:
        wave_status = "running" if owner_agent or activation_id else "pending"

    transition_ready = phase == "return" and return_status == "success" and validation_status == "passed"
    transition_blocker = ""
    if phase == "return":
        if validation_status not in {"", "passed"}:
            transition_blocker = f"validation:{validation_status}"
        elif return_status in {"failed", "partial"}:
            transition_blocker = f"return:{return_status}"

    if phase == "return" and not next_agent and transition_ready:
        closure_status = "closed"
    elif phase == "return" and transition_blocker:
        closure_status = "rework_required"
    else:
        closure_status = "open"

    hard_stop_lines: list[str] = []
    if bool(confirm_lock.get("active")):
        hard_stop_lines.append("confirm_lock_active")
    if bool(drift_lock.get("active")):
        hard_stop_lines.append("drift_lock_active")
    if governance_pending.get("required"):
        hard_stop_lines.append("governance_pending")
    if transition_blocker:
        hard_stop_lines.append(transition_blocker)

    if closure_status == "closed":
        continuation_decision = "close_chain"
    elif transition_ready and next_agent and not hard_stop_lines:
        continuation_decision = "advance_next_wave"
    elif transition_blocker:
        continuation_decision = "rework_current_wave"
    elif hard_stop_lines:
        continuation_decision = "stop_and_wait"
    else:
        continuation_decision = "continue_current_wave"
    stop_reason = hard_stop_lines[0] if hard_stop_lines else ""
    can_auto_continue = continuation_decision == "advance_next_wave"
    next_action_tool = _normalize_long_chain_next_action_tool(next_action)

    current_wave = {
        "wave_id": wave_id,
        "index": wave_index,
        "activation_id": activation_id or str(existing_wave.get("activation_id", "") or ""),
        "owner_agent": owner_agent,
        "phase": phase,
        "stage": stage,
        "status": wave_status,
        "task_shape": task_shape,
        "chain_strategy": chain_strategy,
        "recommended_chain": recommended_chain,
        "recommended_next": recommended_next,
        "next_action_tool": next_action_tool,
        "started_at": str(existing_wave.get("started_at", "") or now()),
        "updated_at": now(),
    }

    return {
        "master_chain_id": "LC-01",
        "long_chain_id": long_chain_id,
        "trace_id": effective_trace_id,
        "status": "closed" if closure_status == "closed" else "active",
        "task_shape": task_shape,
        "chain_strategy": chain_strategy,
        "recommended_chain": recommended_chain,
        "owner_agent": owner_agent,
        "recommended_next": recommended_next,
        "task_summary": task_summary[:160],
        "current_stage": stage,
        "current_phase": phase,
        "wave_index": wave_index,
        "continuation_decision": continuation_decision,
        "current_wave": current_wave,
        "transition_gate": {
            "status": "ready" if transition_ready else ("blocked" if transition_blocker else "holding"),
            "ready_for_next_wave": transition_ready,
            "can_auto_continue": can_auto_continue,
            "blocker": transition_blocker,
            "hard_stop_lines": hard_stop_lines,
            "stop_reason": stop_reason,
            "next_action_tool": next_action_tool,
            "next_target_agent": recommended_next,
            "updated_at": now(),
        },
        "closure_contract": {
            "status": closure_status,
            "done": closure_status == "closed",
            "return_status": return_status or "",
            "validation_status": validation_status or "",
            "requires_rework": bool(transition_blocker),
            "updated_at": now(),
        },
        "updated_at": now(),
    }


def _infer_chain_strategy(
    task_context: str | None,
    *,
    task_shape: str,
    matched_agents: list[str] | None = None,
) -> dict:
    text = str(task_context or "").strip()
    lower = text.lower()
    chain_matches = _score_catalog_matches(text, _load_system_chain_catalog(), limit=3)
    capability_matches = _score_catalog_matches(text, _load_capability_catalog(), limit=4)
    capability_pressure = load_capability_pressure()
    matched_agents = list(matched_agents or [])

    if task_shape == "blocked":
        strategy = "blocked"
        reason = "execution_blocked"
    elif any(key in lower for key in _TASK_SHAPE_DISCOVER_KEYS):
        strategy = "discover_new_chain"
        reason = "explicit_discovery_intent"
    elif any(key in lower for key in _TASK_SHAPE_REUSE_KEYS):
        strategy = "reuse_existing_chain" if chain_matches else "discover_new_chain"
        reason = "explicit_reuse_intent" if chain_matches else "reuse_requested_but_chain_missing"
    elif chain_matches:
        strategy = "reuse_existing_chain"
        reason = "system_chain_match_found"
    elif capability_matches and (task_shape == "long" or len(matched_agents) >= 2):
        strategy = "discover_new_chain"
        reason = "capability_present_but_chain_missing"
    elif capability_pressure.get("pressure_level") == "high":
        strategy = "discover_new_chain"
        reason = "capability_pressure_high"
    else:
        strategy = "undetermined"
        reason = "no_formal_chain_match"

    recommended_chain = ""
    if chain_matches:
        recommended_chain = str(chain_matches[0].get("chain_id", "") or "")
    next_specialists = _recommend_specialists_from_chain_matches(chain_matches)
    if strategy == "reuse_existing_chain":
        execution_mode = "direct_route" if task_shape in {"short", "reuse"} else "planner_guided_reuse"
    elif strategy == "discover_new_chain":
        execution_mode = "analysis_then_plan"
    elif strategy == "blocked":
        execution_mode = "blocked"
    else:
        execution_mode = "observe_then_route"

    return {
        "chain_strategy": strategy,
        "strategy_reason": reason,
        "recommended_chain": recommended_chain,
        "chain_execution_mode": execution_mode,
        "next_specialist_candidates": next_specialists,
        "existing_chain_matches": [
            {
                "chain_id": item.get("chain_id", ""),
                "title": item.get("title", ""),
                "score": item.get("score", 0),
                "matched_terms": item.get("matched_terms", []),
                "snippets": item.get("snippets", [])[:3],
            }
            for item in chain_matches
        ],
        "capability_matches": [
            {
                "capability_id": item.get("capability_id", ""),
                "dimension": item.get("dimension", ""),
                "file": item.get("file", ""),
                "score": item.get("score", 0),
                "matched_terms": item.get("matched_terms", []),
            }
            for item in capability_matches
        ],
        "capability_pressure": capability_pressure,
        "reuse_chain": strategy == "reuse_existing_chain",
        "discover_chain": strategy == "discover_new_chain",
    }


_INTENT_VOCAB_CACHE: dict | None = None
_INTENT_VOCAB_MTIME: float | None = None

# 子串匹配时允许短于 3 字的触发词（专有名词，误触相对低）
_INTENT_REFLEX_SHORT_TRIGGERS_OK = frozenset({"天眼"})


def _intent_reflex_negated_at(text: str, hit_pos: int) -> bool:
    """命中位置左侧紧邻窗口内是否像否定语气（不要/别/勿…），则跳过该次命中。"""
    before = text[max(0, hit_pos - 10) : hit_pos]
    if before.endswith("别"):
        return True
    return any(before.endswith(m) for m in ("不要", "勿", "无需", "不想", "不用", "不必", "甭", "莫"))


def _load_intent_vocabulary() -> dict:
    global _INTENT_VOCAB_CACHE, _INTENT_VOCAB_MTIME
    path = BASE_DIR / "config" / "intent_vocabulary.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _INTENT_VOCAB_CACHE is not None and _INTENT_VOCAB_MTIME == mtime:
        return _INTENT_VOCAB_CACHE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}
    _INTENT_VOCAB_CACHE = raw if isinstance(raw, dict) else {}
    _INTENT_VOCAB_MTIME = mtime
    return _INTENT_VOCAB_CACHE


def match_intent_reflex(text: str | None) -> dict | None:
    """确定性关键词 → 意图反射（不经 LLM）。命中时供 gate JSON 的 intent_reflex 字段使用。

    规则：触发词默认至少 3 字（除白名单短词）；同一触发词多次出现时取首次**未被否定**的命中。
    """
    t = str(text or "").strip()
    if not t:
        return None
    vocab = _load_intent_vocabulary()
    for r in list(vocab.get("reflexes") or []):
        if not isinstance(r, dict):
            continue
        for tr in list(r.get("triggers") or []):
            ts = str(tr).strip()
            if not ts:
                continue
            if len(ts) < 3 and ts not in _INTENT_REFLEX_SHORT_TRIGGERS_OK:
                continue
            start = 0
            while True:
                idx = t.find(ts, start)
                if idx < 0:
                    break
                if not _intent_reflex_negated_at(t, idx):
                    return {
                        "id": str(r.get("id", "") or ""),
                        "action": str(r.get("action", "") or ""),
                        "description": str(r.get("description", "") or ""),
                        "tool_hint": str(r.get("tool_hint", "") or ""),
                        "matched_trigger": ts,
                    }
                start = idx + 1
    return None


def _collect_agent_keyword_hits(task_context: str | None, limit: int = 6) -> list[dict]:
    text = str(task_context or "").lower()
    if not text:
        return []
    hits = []
    for _agent_id, info in AGENT_REGISTRY.items():
        keywords = info.get("keywords") or []
        score = sum(1 for kw in keywords if str(kw).lower() in text)
        if score <= 0:
            continue
        hits.append(
            {
                "agent_id": _agent_id,
                "score": score,
                "name": info.get("name", _agent_id),
            }
        )
    hits.sort(key=lambda item: (-item["score"], item["agent_id"]))
    return hits[:limit]


def _infer_task_shape(
    task_context: str | None,
    *,
    agent_id: str | None = None,
    chain: list[str] | None = None,
    confirm_lock: dict | None = None,
    drift_lock: dict | None = None,
) -> dict:
    text = str(task_context or "").strip()
    lower = text.lower()
    task_contract = build_task_context_contract(text)
    failure_taxonomy = classify_failure_taxonomy([text])
    keyword_hits = _collect_agent_keyword_hits(text)
    matched_agents = [item["agent_id"] for item in keyword_hits]
    domain_hits = [aid for aid in matched_agents if aid not in _AUDIT_ONLY_AGENT_IDS]

    if bool((confirm_lock or {}).get("active")) and _is_write_execution_intent(text, agent_id):
        task_shape = "blocked"
        reason = "confirm_lock_active"
    elif bool((drift_lock or {}).get("active")) and _is_write_execution_intent(text, agent_id):
        task_shape = "blocked"
        reason = "drift_lock_active"
    elif any(key in lower for key in _TASK_SHAPE_DISCOVER_KEYS):
        task_shape = "discover"
        reason = "explicit_discovery_intent"
    elif any(key in lower for key in _TASK_SHAPE_REUSE_KEYS):
        task_shape = "reuse"
        reason = "explicit_reuse_intent"
    elif chain:
        task_shape = "long"
        reason = "chain_queue_present"
    elif agent_id == "hong-yan":
        task_shape = "long"
        reason = "planner_agent"
    elif len(domain_hits) >= 2:
        task_shape = "long"
        reason = "cross_domain_keyword_hits"
    elif agent_id == "nv-yao" and text:
        task_shape = "long"
        reason = "analysis_agent_default"
    elif _is_analysis_only_intent(text) or any(key in lower for key in _TASK_SHAPE_LONG_KEYS):
        task_shape = "long"
        reason = "planning_or_analysis_intent"
    else:
        task_shape = "short"
        reason = "single_owner_direct_execution"

    chain_strategy = _infer_chain_strategy(
        text,
        task_shape=task_shape,
        matched_agents=matched_agents,
    )

    return {
        "task_shape": task_shape,
        "reason": reason,
        "matched_agents": matched_agents[:4],
        "keyword_hits": keyword_hits[:4],
        "long_chain": task_shape in {"long", "discover"},
        "short_chain": task_shape in {"short", "reuse"},
        "reuse_chain": bool(chain_strategy.get("reuse_chain")),
        "discover_chain": bool(chain_strategy.get("discover_chain")),
        "chain_strategy": chain_strategy.get("chain_strategy", ""),
        "strategy_reason": chain_strategy.get("strategy_reason", ""),
        "recommended_chain": chain_strategy.get("recommended_chain", ""),
        "chain_execution_mode": chain_strategy.get("chain_execution_mode", ""),
        "next_specialist_candidates": chain_strategy.get("next_specialist_candidates", []),
        "existing_chain_matches": chain_strategy.get("existing_chain_matches", []),
        "capability_matches": chain_strategy.get("capability_matches", []),
        "capability_pressure": chain_strategy.get("capability_pressure", {}),
        "task_contract": task_contract,
        "failure_taxonomy": failure_taxonomy,
    }


def _infer_specialist_decision(
    agent_id: str | None,
    chain_decision: dict | None,
) -> dict:
    chain_decision = dict(chain_decision or {})
    task_shape = str(chain_decision.get("task_shape", "") or "")
    chain_strategy = str(chain_decision.get("chain_strategy", "") or "")
    matched_agents = [aid for aid in (chain_decision.get("matched_agents") or []) if aid != agent_id]
    domain_matches = [aid for aid in matched_agents if aid not in _AUDIT_ONLY_AGENT_IDS and aid != "nv-yao"]
    bridge_preferred_agents = [
        aid for aid in (chain_decision.get("bridge_preferred_agents") or []) if aid and aid != agent_id
    ]
    capability_pressure = dict(chain_decision.get("capability_pressure") or {})
    failure_taxonomy = dict(chain_decision.get("failure_taxonomy") or {})

    def _prefer_bridge_agents(options: list[str] | None) -> list[str]:
        ordered: list[str] = []
        for aid in bridge_preferred_agents + [item for item in (options or []) if item and item != agent_id]:
            if aid not in ordered:
                ordered.append(aid)
        return ordered

    decision = {
        "owner": agent_id or "",
        "collaborators": [],
        "audit_only": ["di-ting", "xie-zhi"],
        "recommended_next": "",
        "next_specialist_candidates": list(chain_decision.get("next_specialist_candidates") or [])[:4],
        "recommended_chain": str(chain_decision.get("recommended_chain", "") or ""),
        "chain_execution_mode": str(chain_decision.get("chain_execution_mode", "") or ""),
        "collaboration_actions": [],
        "mode": "single_owner_direct",
        "reason": "single_owner_direct",
    }

    if not agent_id:
        decision["mode"] = "await_route"
        decision["reason"] = "agent_not_selected"
        candidates = [aid for aid in (chain_decision.get("next_specialist_candidates") or []) if aid]
        if candidates:
            decision["recommended_next"] = candidates[0]
            decision["collaborators"] = list(dict.fromkeys(candidates[:3] + ["hong-yan"]))
        else:
            # 无显式主责且无候选：默认啄木鸟（debug/排查/取证）；泛分析仍可显式 route nv-yao。
            decision["recommended_next"] = "zhuo-mu-niao"
            decision["collaborators"] = ["hong-yan", "nv-yao"]
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if agent_id in _AUDIT_ONLY_AGENT_IDS:
        decision["mode"] = "audit_reader_only"
        decision["reason"] = "audit_agents_are_read_only"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if str(failure_taxonomy.get("primary") or "") == "observability":
        preferred = _prefer_bridge_agents(["zhuo-mu-niao", "hei-xiong-jing", "ye-xiao"])
        decision["collaborators"] = preferred[:3]
        decision["recommended_next"] = preferred[0] if preferred else "zhuo-mu-niao"
        decision["mode"] = "failure_taxonomy_guided"
        decision["reason"] = "failure_primary_observability"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if task_shape == "discover" or chain_strategy == "discover_new_chain":
        if agent_id == "nv-yao":
            decision["collaborators"] = ["hong-yan"]
            decision["recommended_next"] = "hong-yan"
            decision["mode"] = "analysis_then_plan"
            decision["reason"] = "discover_requires_analysis_then_plan"
        elif agent_id == "hong-yan":
            collaborators = ["nv-yao"] + domain_matches[:3]
            decision["collaborators"] = list(dict.fromkeys([aid for aid in collaborators if aid != agent_id]))
            decision["mode"] = "planner_orchestrated_discovery"
            decision["reason"] = "planner_owns_discovery"
        else:
            decision["collaborators"] = ["zhuo-mu-niao", "hong-yan", "nv-yao"]
            decision["recommended_next"] = "zhuo-mu-niao"
            decision["mode"] = "domain_requested_but_requires_discovery"
            decision["reason"] = "discover_should_escalate_to_analysis"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if capability_pressure.get("pressure_level") == "high":
        # Reuse-chain handoff should honor the already-ranked domain candidates first.
        if task_shape == "reuse" or chain_strategy == "reuse_existing_chain":
            preferred = _prefer_bridge_agents(chain_decision.get("next_specialist_candidates") or [])
            if preferred:
                decision["collaborators"] = preferred[:3]
                decision["recommended_next"] = preferred[0]
                decision["mode"] = "pressure_guided_reuse_existing_chain"
                decision["reason"] = "capability_pressure_high_reuse_existing_chain"
                decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
                return decision
        preferred = _prefer_bridge_agents(["hong-yan", "ye-xiao", "zhuo-mu-niao"])
        decision["collaborators"] = preferred[:3]
        decision["recommended_next"] = preferred[0] if preferred else "hong-yan"
        decision["mode"] = "pressure_guided_collab"
        decision["reason"] = "capability_pressure_high"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if str(failure_taxonomy.get("primary") or "") in {"deploy", "browser_bridge"}:
        preferred = _prefer_bridge_agents(["ye-xiao", "zhuo-mu-niao", "hu-mei-ren"])
        decision["collaborators"] = preferred[:3]
        decision["recommended_next"] = preferred[0] if preferred else ""
        decision["mode"] = "failure_taxonomy_guided"
        decision["reason"] = f"failure_primary_{failure_taxonomy.get('primary')}"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if task_shape == "reuse" or chain_strategy == "reuse_existing_chain":
        candidates = _prefer_bridge_agents(chain_decision.get("next_specialist_candidates") or [])
        if candidates:
            decision["recommended_next"] = candidates[0]
            decision["collaborators"] = candidates[:3]
        decision["mode"] = "single_owner_reuse_existing_chain"
        decision["reason"] = "reuse_existing_chain_first"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if task_shape == "long":
        if agent_id == "hong-yan":
            decision["collaborators"] = domain_matches[:3]
            decision["mode"] = "planner_orchestrated_long_chain"
            decision["reason"] = "planner_owns_long_chain"
        elif agent_id == "nv-yao":
            decision["collaborators"] = ["hong-yan"]
            decision["recommended_next"] = "hong-yan"
            decision["mode"] = "analysis_then_plan"
            decision["reason"] = "analysis_requires_planner"
        else:
            preferred = _prefer_bridge_agents(["hong-yan"])
            decision["collaborators"] = preferred[:3]
            decision["recommended_next"] = preferred[0] if preferred else "hong-yan"
            decision["mode"] = "domain_with_planner_collab"
            decision["reason"] = "cross_domain_requires_planner"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    if agent_id in {"lao-gui", "ye-xiao"}:
        decision["mode"] = "governance_specialist_direct"
        decision["reason"] = "governance_specialist_direct"
        decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
        return decision

    decision["collaboration_actions"] = _build_collaboration_actions(agent_id, chain_decision, decision)
    decision["mode"] = "single_owner_direct"
    decision["reason"] = "single_owner_direct"
    return decision


__all__ = [
    "_build_long_chain_state",
    "_infer_specialist_decision",
    "_infer_task_shape",
    "_is_analysis_only_intent",
    "_is_confirm_release_intent",
    "_is_write_execution_intent",
    "_pick_next_action_from_collaboration",
    "_pick_next_action_from_long_chain",
    "match_intent_reflex",
]
