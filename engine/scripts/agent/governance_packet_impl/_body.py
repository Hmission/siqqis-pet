# --- ADR-0230 P10+12: body from governance_packet.py (模式A) ---
"""
GovernancePacket — 6D 治理语言的程序化结构对象（Wave 66-1）

消费方：route / handoff / return / memory_bus / chain_logs
写入方：agent_router_perception → 自动从治理态势构建

修改前置条件:
- 新增字段前先确认 route/return/gate 与 `tests/platform/test_execution_stability_packet.py` 的兼容断言
- 硅炁读取侧只能消费现有 execution_stability SSOT，不在这里引入第二状态源

修改约束:
- `ExecutionStabilityPacket` 仍是稳定性主对象，具身体态只能作为其子结构扩展
- 新增字段必须保持 `to_summary_dict()` 向后兼容，旧消费者缺省读取不能报错
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import sys
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from siqqis_core.services.emotion_engine import (
    build_emotion_runtime_payload,
    compress_emotion_runtime_summary,
)
from siqqis_core.services.proprioceptive_engine import compute_pulse, derive_body_feeling, _read_mdc_freshness
from utils.settings_limb_badges import build_settings_badges_dict, count_limb_warn_error
from scripts.agent.continuity_contract import build_continuity_contract


def _project_root() -> Path:
    """Return the repository root after the ADR-0230 implementation split."""
    return _PROJECT_ROOT


def shanghai_today(moment: datetime | None = None) -> str:
    """体感"今日"口径单点：与模型用量侧同为上海日历日，禁再各用一套日界。"""
    from utils.model_usage_metrics import SHANGHAI

    point = moment or datetime.now(timezone.utc)
    if point.tzinfo is None:
        point = point.replace(tzinfo=timezone.utc)
    return point.astimezone(SHANGHAI).strftime("%Y-%m-%d")


def _compute_starmap_health_summary() -> Dict[str, Any]:
    """星图健康 · 路由接触面注入（L6 参与决策）。

    调 starmap_query._compute_starmap_digest(2, 2) 获取紧凑摘要 · 再压缩掉
    trend 细节，只保留核心决策字段。任何异常均降级为空 dict · 反射不阻主流程。

    锚:
      - 源: siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py._compute_starmap_digest
      - 文档: data/_governance/STAR_MAP_OPS_SSOT.md §11
      - ADR: ORDER-STARMAP-DECISION-001
    """
    try:
        import importlib.util

        sm_path = Path("siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py").resolve()
        if not sm_path.exists():
            return {}
        spec = importlib.util.spec_from_file_location("_starmap_query_packet", str(sm_path))
        if not spec or not spec.loader:
            return {}
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        if not hasattr(mod, "_compute_starmap_digest"):
            return {}
        digest = mod._compute_starmap_digest(top_actions=2, trend_last=2)
        if digest.get("score") is None:
            return {}
        # 路由接触面只消费 5 个核心字段 · 不要 trend 细节（避免 packet 膨胀）
        return {
            "score": digest.get("score"),
            "grade": digest.get("grade"),
            "fresh": bool(digest.get("fresh")),
            "orphans": digest.get("orphans"),
            "drifts": digest.get("drifts"),
            "top_next_actions": list(digest.get("top_next_actions") or [])[:2],
            "warnings": list(digest.get("warnings") or []),
        }
    except Exception:
        return {}


def _compose_framework_suggest_context(summary: Dict[str, Any]) -> str:
    """聚合真实任务语境供框架推荐；避免仅靠「稳定性一句话 human_brief」导致 suggested 永远为空。"""
    parts: list[str] = []
    tc = summary.get("task_context")
    if isinstance(tc, str) and tc.strip():
        parts.append(tc.strip())
    contract = summary.get("task_contract") or {}
    goal = contract.get("goal") if isinstance(contract, dict) else None
    if isinstance(goal, str) and goal.strip():
        parts.append(goal.strip())
    hb = summary.get("human_brief", "")
    if isinstance(hb, str) and hb.strip():
        parts.append(hb.strip())
    ft = summary.get("failure_taxonomy", "")
    if isinstance(ft, str) and ft.strip():
        parts.append(ft.strip())
    return " \n ".join(parts)[:8000]


def _compute_framework_hint_summary(context_text: str, trace_id: str = "") -> Dict[str, Any]:
    """思考框架建议摘要（可选字段，失败静默）。"""
    try:
        from scripts.thinking.thinking_framework_pulse import suggest_for_context

        context = str(context_text or "").strip()
        if not context:
            return {}
        suggestions = suggest_for_context(
            context,
            top_n=2,
            record=True,
            by="governance_packet",
            source="runtime_suggest",
            trace_id=trace_id,
            dedup_minutes=24 * 60,
        )
        if not suggestions:
            return {}
        return {
            "mode": "advisory",
            "hardening_ready": False,
            "runtime_lifecycle": "suggested",
            "context_excerpt": context[:120],
            "suggestions": suggestions,
        }
    except Exception:
        return {}


_STABILITY_RISK_LABELS = {
    "missing_session_context": "继续回忆未就绪",
    "capability_pressure:high": "能力压力偏高",
    "failure_taxonomy:observability": "观测链仍有噪声",
    "failure_taxonomy:deploy": "部署链存在不稳定信号",
    "failure_taxonomy:contract": "契约链存在断裂风险",
}

_STABILITY_ACTION_LABELS = {
    "request_explicit_execute_confirm": "先补明确执行确认",
    "run_governance_probe": "先跑治理探针确认风险",
    "load_session_context": "先补齐会话上下文",
    "review_memory_fallback": "先检查记忆回退原因",
    "tighten_task_contract": "先收紧任务契约",
    "schedule_recovery_consolidation": "先安排恢复收口",
    "review_old_wounds": "先复核旧伤与遗留风险",
    "prefer_verified_path": "优先走已验证路径",
    "revalidate_external_output": "先复核外部输出",
    "reduce_branching_factor": "先收窄分支再推进",
    "increase_checkpoint_density": "提高检查点密度",
    "continue_with_current_chain": "沿当前链继续推进",
}

_EXECUTION_FOCUS_KEYS = (
    "default_task_type",
    "default_task_layer",
    "current_hit_layer",
    "escalation_source",
    "escalation_target",
    "high_frequency_offload_hit",
    "actual_model_router",
    "actual_model_name",
    "strong_brain_semantics",
    "strong_brain_actual_call",
    "strong_brain_actual_model",
    "strong_brain_resolution",
)


def _humanize_stability_risk(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    mapped = _STABILITY_RISK_LABELS.get(text)
    if mapped:
        return mapped
    if text.startswith("confirm_lock:"):
        return "执行确认锁仍在"
    if text.startswith("drift_lock:"):
        return "漂移锁仍在"
    if text.startswith("memory_fallback:"):
        reason = text.split(":", 1)[1].strip() or "unknown"
        return f"记忆回退中（{reason[:24]}）"
    if text.startswith("bottleneck:"):
        detail = text.split(":", 1)[1].strip()
        return f"效率瓶颈：{detail[:32]}"
    if text.startswith("failure_taxonomy:"):
        label = text.split(":", 1)[1].strip()
        return f"主要风险：{label[:24]}"
    if text.startswith("capability_pressure:"):
        level = text.split(":", 1)[1].strip()
        return f"能力压力：{level[:24]}"
    return text[:40]


def _humanize_stability_action(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    mapped = _STABILITY_ACTION_LABELS.get(text)
    if mapped:
        return mapped
    return text.replace("_", " ")[:40]


def _humanize_capability_pressure(level: object) -> str:
    text = str(level or "").strip().lower()
    if text == "high":
        return "能力压力高"
    if text == "medium":
        return "能力压力中"
    if text == "low":
        return "能力压力低"
    return str(level or "").strip()


def _build_emotion_signal_labels(signals: List[str]) -> List[str]:
    labels: List[str] = []
    for item in signals:
        label = _humanize_stability_risk(item)
        cleaned = str(label or item or "").strip()
        if cleaned:
            labels.append(cleaned[:80])
    return labels


def extract_execution_focus(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    data = dict(payload or {})
    if isinstance(data.get("summary"), dict):
        merged = dict(data["summary"])
        merged.update(data)
        data = merged
    focus: Dict[str, Any] = {}
    for key in _EXECUTION_FOCUS_KEYS:
        if key == "high_frequency_offload_hit":
            continue
        if key == "strong_brain_actual_call":
            continue
        value = data.get(key)
        if isinstance(value, str):
            value = value.strip()
        if value not in (None, "", [], {}):
            focus[key] = value
    has_focus_signal = bool(focus)
    offload_hit = bool(data.get("high_frequency_offload_hit"))
    strong_brain_actual_call = bool(data.get("strong_brain_actual_call"))
    if has_focus_signal or offload_hit:
        focus["high_frequency_offload_hit"] = offload_hit
    if has_focus_signal or strong_brain_actual_call:
        focus["strong_brain_actual_call"] = strong_brain_actual_call
    return focus


@dataclass
class GovernanceDimension:
    id: str
    label: str
    severity: str = "info"
    evidence: str = ""


@dataclass
class GovernancePacket:
    chain: List[GovernanceDimension] = field(default_factory=list)
    cluster: List[GovernanceDimension] = field(default_factory=list)
    surface: List[GovernanceDimension] = field(default_factory=list)
    anchor: List[GovernanceDimension] = field(default_factory=list)
    state: List[GovernanceDimension] = field(default_factory=list)
    strategy: List[GovernanceDimension] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    trace_id: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "GovernancePacket":
        dims = {}
        for key in ("chain", "cluster", "surface", "anchor", "state", "strategy"):
            raw = data.get(key, [])
            dims[key] = [GovernanceDimension(**item) if isinstance(item, dict) else item for item in raw]
        return cls(
            **dims,
            timestamp=data.get("timestamp", time.time()),
            trace_id=data.get("trace_id"),
        )

    def dimension_count(self) -> int:
        return sum(len(getattr(self, k)) for k in ("chain", "cluster", "surface", "anchor", "state", "strategy"))

    def is_empty(self) -> bool:
        return self.dimension_count() == 0

    def to_summary_dict(self, top_k: int = 5) -> dict:
        """返回轻量摘要，供 route/return/handoff 返回体使用。"""
        dim_names = ("chain", "cluster", "surface", "anchor", "state", "strategy")
        dim_counts = {name: len(getattr(self, name)) for name in dim_names if getattr(self, name)}
        severity_counts = {"high": 0, "warning": 0, "info": 0}
        top_signals = []

        for name in dim_names:
            for item in getattr(self, name):
                severity = item.severity if item.severity in severity_counts else "info"
                severity_counts[severity] += 1
                if len(top_signals) < top_k:
                    top_signals.append(
                        {
                            "dimension": name,
                            "id": item.id,
                            "label": item.label,
                            "severity": item.severity,
                        }
                    )

        return {
            "trace_id": self.trace_id,
            "dimension_count": self.dimension_count(),
            "dimensions": dim_counts,
            "severity_counts": {k: v for k, v in severity_counts.items() if v},
            "top_signals": top_signals,
        }


def _trim_mainline_text(value: Any, *, max_len: int = 160) -> str:
    text = " ".join(str(value or "").split()).strip(" ;；，,")
    return text[:max_len]


def _normalize_mainline_items(value: Any, *, max_items: int = 4, max_len: int = 120) -> list[str]:
    if isinstance(value, list):
        raw_items = value
    elif isinstance(value, str):
        raw_items = [part for part in value.replace("\n", ";").split(";")]
    else:
        raw_items = []
    items: list[str] = []
    for raw_item in raw_items:
        cleaned = _trim_mainline_text(raw_item, max_len=max_len)
        if cleaned and cleaned not in items:
            items.append(cleaned)
        if len(items) >= max_items:
            break
    return items


def _build_compact_mainline_summary(
    *,
    goal: str = "",
    anchor: str = "",
    current_stage: str = "",
    current_phase: str = "",
    non_goals: list[str] | None = None,
) -> str:
    parts: list[str] = []
    if goal:
        parts.append(f"主线:{goal[:40]}")
    if anchor:
        parts.append(f"锚点:{anchor[:18]}")
    stage_label = current_stage or current_phase
    if stage_label:
        parts.append(f"阶段:{stage_label[:18]}")
    if non_goals:
        parts.append(f"不做:{str((non_goals or [''])[0])[:16]}")
    return " | ".join(parts)[:144]


def build_mainline_packet(
    *,
    trace_id: str = "",
    task_contract: dict | None = None,
    long_chain_state: dict | None = None,
    governance_6d: dict | None = None,
    chain_decision: dict | None = None,
    specialist_decision: dict | None = None,
) -> dict:
    """从现有治理对象汇聚主线出发包，不引入新的长期状态源。"""
    task_contract = dict(task_contract or {})
    long_chain_state = dict(long_chain_state or {})
    governance_6d = dict(governance_6d or {})
    chain_decision = dict(chain_decision or {})
    specialist_decision = dict(specialist_decision or {})

    parsed = dict(task_contract.get("parsed") or {})
    current_wave = dict(long_chain_state.get("current_wave") or {})
    transition_gate = dict(long_chain_state.get("transition_gate") or {})

    goal = _trim_mainline_text(parsed.get("goal"))
    success_criteria = _trim_mainline_text(parsed.get("success_criteria"))
    evidence = _trim_mainline_text(parsed.get("evidence"))
    non_goals = _normalize_mainline_items(parsed.get("non_goals"))
    risks = _normalize_mainline_items(parsed.get("risk"))
    anchor = _trim_mainline_text(governance_6d.get("anchor"))
    state_label = _trim_mainline_text(governance_6d.get("state") or current_wave.get("status"))
    strategy = _trim_mainline_text(governance_6d.get("strategy"))
    surface = _trim_mainline_text(governance_6d.get("surface") or chain_decision.get("task_shape"))
    current_stage = _trim_mainline_text(current_wave.get("stage") or long_chain_state.get("current_stage"))
    current_phase = _trim_mainline_text(long_chain_state.get("current_phase"))
    owner_agent = _trim_mainline_text(
        specialist_decision.get("owner") or long_chain_state.get("owner_agent"), max_len=80
    )
    recommended_next = _trim_mainline_text(
        specialist_decision.get("recommended_next") or long_chain_state.get("recommended_next"),
        max_len=80,
    )
    recommended_chain = _trim_mainline_text(chain_decision.get("recommended_chain"), max_len=80)
    continuation_decision = _trim_mainline_text(long_chain_state.get("continuation_decision"), max_len=80)
    stop_reason = _trim_mainline_text(transition_gate.get("stop_reason"), max_len=120)

    if not any(
        (
            goal,
            anchor,
            current_stage,
            current_phase,
            strategy,
            non_goals,
            risks,
            recommended_chain,
        )
    ):
        return {}

    packet = {
        "_type": "mainline_packet",
        "trace_id": trace_id,
        "goal": goal,
        "success_criteria": success_criteria,
        "evidence": evidence,
        "non_goals": non_goals,
        "risks": risks,
        "surface": surface,
        "anchor": anchor,
        "state": state_label,
        "strategy": strategy,
        "current_stage": current_stage,
        "current_phase": current_phase,
        "task_shape": _trim_mainline_text(chain_decision.get("task_shape"), max_len=80),
        "owner_agent": owner_agent,
        "recommended_chain": recommended_chain,
        "recommended_next": recommended_next,
        "continuation_decision": continuation_decision,
        "transition_status": _trim_mainline_text(transition_gate.get("status"), max_len=40),
        "stop_reason": stop_reason,
        "acceptance_ready": bool(task_contract.get("acceptance_ready")),
        "summary": _build_compact_mainline_summary(
            goal=goal,
            anchor=anchor,
            current_stage=current_stage,
            current_phase=current_phase,
            non_goals=non_goals,
        ),
    }
    return {key: value for key, value in packet.items() if value not in ("", [], {})}


@dataclass
class ExecutionStabilityPacket:
    trace_id: str = ""
    session_id: str = ""
    activation_id: str = ""
    phase: str = ""
    ts: float = field(default_factory=time.time)
    locks: Dict[str, Any] = field(default_factory=dict)
    model_gate: Dict[str, Any] = field(default_factory=dict)
    memory_route: Dict[str, Any] = field(default_factory=dict)
    drift: Dict[str, Any] = field(default_factory=dict)
    context_health: Dict[str, Any] = field(default_factory=dict)
    cost: Dict[str, Any] = field(default_factory=dict)
    validation: Dict[str, Any] = field(default_factory=dict)
    coordination: Dict[str, Any] = field(default_factory=dict)
    embodied: Dict[str, Any] = field(default_factory=dict)
    summary: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ExecutionStabilityPacket":
        return cls(
            trace_id=str(data.get("trace_id", "") or ""),
            session_id=str(data.get("session_id", "") or ""),
            activation_id=str(data.get("activation_id", "") or ""),
            phase=str(data.get("phase", "") or ""),
            ts=float(data.get("ts", time.time()) or time.time()),
            locks=dict(data.get("locks") or {}),
            model_gate=dict(data.get("model_gate") or {}),
            memory_route=dict(data.get("memory_route") or {}),
            drift=dict(data.get("drift") or {}),
            context_health=dict(data.get("context_health") or {}),
            cost=dict(data.get("cost") or {}),
            validation=dict(data.get("validation") or {}),
            coordination=dict(data.get("coordination") or {}),
            embodied=dict(data.get("embodied") or {}),
            summary=dict(data.get("summary") or {}),
        )

    def is_empty(self) -> bool:
        return not any(
            (
                self.locks,
                self.model_gate,
                self.memory_route,
                self.drift,
                self.context_health,
                self.cost,
                self.validation,
                self.coordination,
                self.embodied,
                self.summary,
            )
        )

    def to_summary_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "activation_id": self.activation_id,
            "phase": self.phase,
            "locks": {
                "confirm": bool((self.locks.get("confirm") or {}).get("active")),
                "drift": bool((self.locks.get("drift") or {}).get("active")),
                "sovereignty": bool((self.locks.get("sovereignty") or {}).get("active")),
            },
            "model_profile": self.model_gate.get("model_profile", ""),
            "execution_mode": self.model_gate.get("execution_mode", ""),
            "default_task_type": self.model_gate.get("default_task_type", ""),
            "default_task_layer": self.model_gate.get("default_task_layer", ""),
            "current_hit_layer": self.model_gate.get("current_hit_layer", ""),
            "escalation_source": self.model_gate.get("escalation_source", ""),
            "escalation_target": self.model_gate.get("escalation_target", ""),
            "high_frequency_offload_hit": bool(self.model_gate.get("high_frequency_offload_hit")),
            "actual_model_router": self.model_gate.get("actual_model_router", ""),
            "actual_model_name": self.model_gate.get("actual_model_name", ""),
            "strong_brain_semantics": self.model_gate.get("strong_brain_semantics", ""),
            "strong_brain_actual_call": bool(self.model_gate.get("strong_brain_actual_call")),
            "strong_brain_actual_model": self.model_gate.get("strong_brain_actual_model", ""),
            "strong_brain_resolution": self.model_gate.get("strong_brain_resolution", ""),
            "selected_mirror": self.memory_route.get("selected_mirror", ""),
            "validation_status": self.validation.get("status", ""),
            "task_shape": self.coordination.get("task_shape", ""),
            "chain_strategy": self.coordination.get("chain_strategy", ""),
            "recommended_chain": self.coordination.get("recommended_chain", ""),
            "owner_agent": self.coordination.get("owner_agent", ""),
            "long_chain_id": self.coordination.get("long_chain_id", ""),
            "current_wave_id": self.coordination.get("current_wave_id", ""),
            "current_wave_status": self.coordination.get("current_wave_status", ""),
            "transition_status": self.coordination.get("transition_status", ""),
            "closure_status": self.coordination.get("closure_status", ""),
            "continuation_decision": self.coordination.get("continuation_decision", ""),
            "stop_reason": self.coordination.get("stop_reason", ""),
            "exec_permission": self.summary.get("exec_permission", ""),
            "top_risks": list(self.summary.get("top_risks") or [])[:3],
            "top_risk_labels": list(self.summary.get("top_risk_labels") or [])[:3],
            "top_actions": list(self.summary.get("top_actions") or [])[:3],
            "top_action_labels": list(self.summary.get("top_action_labels") or [])[:3],
            "human_brief": self.summary.get("human_brief", ""),
            "failure_taxonomy": self.summary.get("failure_taxonomy", ""),
            "capability_pressure": self.summary.get("capability_pressure", ""),
            "capability_pressure_label": self.summary.get("capability_pressure_label", ""),
            "task_contract": dict(self.summary.get("task_contract") or {}),
            "context_health": {
                "session_context_needed": bool(self.context_health.get("session_context_needed")),
                "session_context_ready": bool(self.context_health.get("session_context_ready")),
                "continuity_ready": bool(self.context_health.get("continuity_ready")),
            },
            "embodied_posture": _compress_embodied_summary(self.embodied),
            "starmap_health": _compute_starmap_health_summary(),
            "framework_suggestion": _compute_framework_hint_summary(
                _compose_framework_suggest_context(self.summary),
                trace_id=str(self.trace_id or ""),
            ),
        }


_SPECIALIST_POSTURE_HINTS = {
    "hong-yan": ["scope_lock", "plan_first", "handoff_ready"],
    "hei-xiong-jing": ["backend_contract", "persistence_integrity", "narrow_write_scope"],
    "zhuo-mu-niao": ["evidence_first", "regression_hunting", "verification_dense"],
    "ye-xiao": ["rule_guard", "risk_scan", "deployment_watch"],
    "qing-she-ya-tou": ["data_flow", "engine_integrity", "wiring_precision"],
    "hu-mei-ren": ["ui_polish", "visual_consistency", "interaction_finish"],
    "liu-yi-fei": ["canvas_domain", "pin_precision", "state_sync"],
    "lao-gui": ["archive_truth", "doc_sync", "index_integrity"],
    "chuan-shan-jia": ["config_contract", "provider_alignment", "safe_rollout"],
    "nv-yao": ["fallback_analysis", "ambiguity_cover", "risk_estimation"],
    "di-ting": ["audit_listen", "evidence_capture", "trace_review"],
    "xie-zhi": ["compliance_check", "redline_watch", "bias_detection"],
}


def _derive_specialist_projection(specialist_id: str, coordination: Dict[str, Any]) -> Dict[str, Any]:
    posture_biases = list(_SPECIALIST_POSTURE_HINTS.get(specialist_id, ["generalist_support", "scope_control"]))
    return {
        "specialist_id": specialist_id or "unknown",
        "mode": str(coordination.get("mode", "") or "single_owner"),
        "posture_biases": posture_biases,
        "recommended_next": str(coordination.get("recommended_next", "") or ""),
    }


def _derive_emotion_posture(
    *,
    exec_permission: str,
    phase: str,
    signals: List[str],
    bottleneck: str,
    validation_status: str,
) -> Dict[str, Any]:
    if exec_permission == "blocked":
        label = "guarded_blocked"
        intensity = 0.92
    elif validation_status == "failed":
        label = "wounded_recovery_needed"
        intensity = 0.86
    elif bottleneck:
        label = "wounded_but_movable"
        intensity = 0.72
    elif phase == "route":
        label = "committed_guarded"
        intensity = 0.58
    else:
        label = "stable_committed"
        intensity = 0.42
    return {
        "label": label,
        "intensity": intensity,
        "signals": signals[:3],
    }


def _derive_recovery_status(
    *,
    exec_permission: str,
    validation_status: str,
    active_locks: List[str],
    bottleneck: str,
) -> Dict[str, Any]:
    needs_recovery = bool(active_locks) or validation_status in {"failed", "needs_review"} or bool(bottleneck)
    if active_locks:
        status = "blocked"
    elif validation_status == "failed":
        status = "failed_needs_repair"
    elif bottleneck:
        status = "degraded_but_available"
    else:
        status = "stable"
    return {
        "status": status,
        "exec_permission": exec_permission,
        "active_locks": active_locks,
        "needs_recovery": needs_recovery,
    }


def _derive_old_wounds(perception: Dict[str, Any], validation_status: str) -> Dict[str, Any]:
    wounds = []
    for pit in (perception.get("high_severity_pitfalls") or [])[:3]:
        pid = pit if isinstance(pit, str) else pit.get("id", "unknown")
        wounds.append({"id": str(pid), "severity": "high"})
    if validation_status == "failed":
        wounds.append({"id": "latest_return_failed", "severity": "high"})
    return {
        "open_count": len(wounds),
        "top": wounds[:3],
    }


def _derive_cerebellum_loop(model_gate: Dict[str, Any], cost: Dict[str, Any]) -> Dict[str, Any]:
    bottleneck = str(cost.get("bottleneck", "") or "")
    health = "degraded_but_available" if bottleneck else "stable"
    return {
        "health": health,
        "preferred_preprocessor": str(cost.get("preferred_preprocessor", "") or ""),
        "model_profile": str(model_gate.get("model_profile", "") or ""),
        "latency_hint": "watch_cost_bottleneck" if bottleneck else "steady",
        "evidence": bottleneck[:120],
    }


def build_individual_layer_compressed_for_gate(perception: Optional[dict] = None) -> Dict[str, Any]:
    """个体层压缩视图：供 gate fast perception 与 brief 携带（life_layer=individual）。

    优先消费 perception.execution_stability.latest.embodied_posture（与 governance_packet 同源）；
    无快照时从 latest 锁/权限推导最小字段，不引入第二事实源。
    """
    perception = dict(perception or {})
    stab = dict(perception.get("execution_stability") or {})
    latest = dict(stab.get("latest") or {})
    emb = latest.get("embodied_posture")
    if isinstance(emb, dict) and emb:
        out = {"life_layer": "individual", **emb}
        return out
    locks = dict(latest.get("locks") or {})
    active = [n for n in ("confirm", "drift", "sovereignty") if locks.get(n)]
    perm = str(latest.get("exec_permission", "") or "")
    risks = list(latest.get("top_risks") or [])
    if perm == "blocked":
        emotion_label = "guarded_blocked"
        intensity = 0.92
    elif risks:
        emotion_label = "wounded_but_movable"
        intensity = 0.72
    else:
        emotion_label = "stable_committed"
        intensity = 0.42
    return {
        "life_layer": "individual",
        "schema_version": "embodied-1.v1",
        "emotion_posture": {"label": emotion_label, "intensity": intensity},
        "recovery_status": {
            "status": "blocked" if active else "stable",
            "needs_recovery": bool(active) or bool(risks),
            "active_locks": active[:3],
        },
        "self_mirror": {
            "selected_mirror": str(latest.get("selected_mirror", "") or ""),
            "source": str(latest.get("selected_mirror_source", "") or "gate_minimal"),
        },
    }


def build_organization_layer_compressed_for_gate(perception: Optional[dict] = None) -> Dict[str, Any]:
    """组织层压缩视图：读 daemon 写入的 organization_layer.json（SSOT：SIQQIS_SOCIAL_CIVILIZATION_LIFEFORM_SSOT §3.2）。"""
    from pathlib import Path
    from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥补漏: parent.parent 层级差变体逃过扫描

    path = _KER() / "organization_layer.json"
    if path.exists():
        try:
            import json

            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("life_layer") == "organization":
                return {k: raw[k] for k in raw if not str(k).startswith("_")}
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "life_layer": "organization",
        "schema_version": "organization-1.v1",
        "specialist_states": {},
        "route_decision": "unwired",
        "detail": "organization_layer.json 待 daemon 写入",
    }


def _evolution_counts_for_pulse(base_dir: Path) -> tuple[int, int, int, list[str]]:
    """谱系待办、规则引擎 pending、近期 evolve 事件尾（5）。"""
    n_lineage = 0
    n_rules = 0
    n_ev = 0
    partial_sources: list[str] = []
    try:
        from scripts.agent.evolution_lineage import list_pending_lineage_brief

        n_lineage = len(list_pending_lineage_brief(limit=80))
    except Exception:
        partial_sources.append("lineage_pending")
    try:
        from siqqis_core.data_service import SiqqisCoreDataService

        n_rules = len(SiqqisCoreDataService().get_proposals(status="pending", limit=80))
    except Exception:
        partial_sources.append("rule_proposals")
    ev_path = base_dir / "data" / "governance" / "evolve_session_events.jsonl"
    try:
        if ev_path.exists():
            lines = [ln for ln in ev_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            n_ev = len(lines[-5:])
    except OSError:
        partial_sources.append("evolve_session_events")
    return n_lineage, n_rules, n_ev, partial_sources


def _growth_evidence_for_pulse(
    base_dir: Path,
    *,
    lineage_pending_count: int,
    active_proposals_count: int,
    recent_evolution_events: int,
    partial_sources: list[str],
) -> Dict[str, Any]:
    """装配本体感知成长证据。

    这里只读本地结构化痕迹；不可读必须标 partial，不能把读不到折成 0。

    g 维度数据供给合同（fix_anchor: proprioceptive_engine.py · H6 SSOT）：
    - deposition_count: recent_evolution_events（gate感知）+ lineage_today（king_evolution/lineage.jsonl今日条数）+ sop_walk_today（docs/sop/ 含"走过记录"的文件数）
    - correction_count: data/self_heal/ledger.jsonl 今日条数
    - reuse_count: sop_walk_today（SOP走过即视为复用）
    - integration_count: 三个集成文件是否存在（PROPRIOCEPTIVE_PULSE_ENGINE_SSOT / PROPRIOCEPTIVE_PULSE_SOP / settings_siqqis.html）
    - continuity_count: active_snapshot / subconscious.mdc / heartbeat.jsonl 三件套是否存在
    - debt_count: lineage_pending_count + active_proposals_count + rule_draft 文件数

    分数描述当前证据窗，不代表系统终身成长趋势。今日新增、近期验证与证据缺失分别装填。
    若要调整公式或阈值，走 ADR，fix_anchor: docs/platform/PROPRIOCEPTIVE_PULSE_ENGINE_SSOT.md
    """
    today = shanghai_today()
    evidence_partial = list(partial_sources or [])

    def _row_shanghai_date(raw: str) -> str | None:
        """行内首个 ISO 时间戳按上海日历日归一；仅日期或无时间戳时原样取日期。"""
        import re
        from utils.model_usage_metrics import SHANGHAI

        hit = re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?", raw)
        if not hit:
            bare = re.search(r"\d{4}-\d{2}-\d{2}", raw)
            return bare.group(0) if bare else None
        stamp = hit.group(0)
        tz = hit.group(1)
        parsed: datetime | None = None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
            try:
                parsed = datetime.strptime(stamp[:26] if "." in stamp else stamp.rstrip("Z"), fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return stamp[:10]
        offset = timezone.utc
        if tz and tz != "Z":
            sign = 1 if tz[0] == "+" else -1
            digits = tz[1:].replace(":", "")
            offset = timezone(sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0)))
        return parsed.replace(tzinfo=offset).astimezone(SHANGHAI).strftime("%Y-%m-%d")

    def _count_today_lines(path: Path) -> int:
        try:
            if not path.exists():
                return 0
            count = 0
            for ln in path.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                stamp = _row_shanghai_date(ln)
                if stamp == today or today in ln:
                    count += 1
            return count
        except OSError:
            evidence_partial.append(str(path.name))
            return 0

    from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥补漏
    lineage_path = _KER() / "lineage.jsonl"
    self_heal_ledger = base_dir / "data" / "self_heal" / "ledger.jsonl"
    sop_dir = base_dir / "docs" / "sop"
    rule_draft_dir = base_dir / "docs" / "proposals" / "rule_drafts"

    lineage_today = _count_today_lines(lineage_path)
    correction_today = _count_today_lines(self_heal_ledger)

    sop_walk_today = 0
    try:
        for sop in sop_dir.glob("*.md"):
            text = sop.read_text(encoding="utf-8")
            if today in text and "走过记录" in text:
                sop_walk_today += 1
    except OSError:
        evidence_partial.append("sop_walk_records")

    method_absorption_status = "unavailable"
    method_absorption_reason = "reader_unavailable"
    draft_debt = None
    method_debt = None
    covered_method_debt = None
    uncovered_adopted_methods = None
    try:
        from scripts.agent.method_absorption import method_debt_observation

        method_observation = method_debt_observation(rule_draft_dir=rule_draft_dir)
        method_absorption_status = str(method_observation.get("status") or "unavailable")
        method_absorption_reason = str(method_observation.get("reason") or "unknown")
        raw_draft_debt = method_observation.get("rule_draft_debt")
        draft_debt = int(raw_draft_debt) if raw_draft_debt is not None else None
        if method_absorption_status == "available":
            method_debt = int(method_observation.get("method_debt") or 0)
            covered_method_debt = int(method_observation.get("covered_method_debt") or 0)
            uncovered_adopted_methods = len(method_observation.get("uncovered_adopted_methods") or [])
        if method_absorption_status != "available":
            evidence_partial.append("method_absorption_events")
    except (OSError, ValueError, ImportError):
        evidence_partial.append("method_absorption_events")

    verified_counts = {"deposition": 0, "reuse": 0, "correction": 0, "integration": 0}
    verified_observation = {"status": "unavailable", "reason": "reader_unavailable"}
    try:
        from scripts.agent.verified_growth import (
            default_verified_growth_path,
            read_verified_growth_observation,
        )

        verified_observation = read_verified_growth_observation(default_verified_growth_path(), today)
        verified_counts = verified_observation["counts"]
        if verified_observation["status"] != "available":
            evidence_partial.append("verified_growth_events")
    except (OSError, ValueError, ImportError):
        evidence_partial.append("verified_growth_events")

    continuity = 0
    for rel in (
        "data/session_context/active_snapshot.md",
        ".cursor/rules/subconscious.mdc",
        "data/guardian/heartbeat.jsonl",
    ):
        if (base_dir / rel).exists():
            continuity += 1

    integration = 0
    for rel in (
        "docs/platform/PROPRIOCEPTIVE_PULSE_ENGINE_SSOT.md",
        "docs/sop/PROPRIOCEPTIVE_PULSE_SOP.md",
        "settings_center/web_ui/templates/settings_siqqis.html",
    ):
        if (base_dir / rel).exists():
            integration += 1

    return {
        "deposition_count": min(
            5,
            recent_evolution_events + lineage_today + sop_walk_today + verified_counts["deposition"],
        ),
        "reuse_count": min(5, sop_walk_today + verified_counts["reuse"]),
        "correction_count": min(5, correction_today + verified_counts["correction"]),
        "integration_count": min(5, integration + verified_counts["integration"]),
        "continuity_count": min(5, continuity),
        "debt_count": (
            max(
                0,
                int(lineage_pending_count or 0) + int(active_proposals_count or 0)
                + draft_debt + method_debt,
            )
            if method_absorption_status == "available" and draft_debt is not None and method_debt is not None
            else None
        ),
        "rule_draft_debt": draft_debt,
        "method_debt": method_debt,
        "covered_method_debt": covered_method_debt,
        "uncovered_adopted_methods": uncovered_adopted_methods,
        "method_absorption_status": method_absorption_status,
        "method_absorption_reason": method_absorption_reason,
        "partial": bool(evidence_partial),
        "partial_sources": evidence_partial[:8],
        "verified_growth_counts": verified_counts,
        "verified_event_count": int(verified_observation.get("event_count", 0)),
        "verified_growth_observation": verified_observation,
    }


def _compress_embodied_summary(embodied: Dict[str, Any]) -> Dict[str, Any]:
    if not embodied:
        return {}
    emotion = dict(embodied.get("emotion_posture") or {})
    mirror = dict(embodied.get("self_mirror") or {})
    recovery = dict(embodied.get("recovery_status") or {})
    wounds = dict(embodied.get("old_wounds") or {})
    loop = dict(embodied.get("cerebellum_loop") or {})
    specialist = dict(embodied.get("specialist_projection") or {})
    love_core = dict(embodied.get("love_core") or {})
    out = {
        "schema_version": str(embodied.get("schema_version", "") or "embodied-1.v1"),
        "love_core": {
            "state": str(love_core.get("state", "") or ""),
            "summary": str(love_core.get("summary", "") or "")[:60],
        },
        "emotion_posture": {
            "label": str(emotion.get("label", "") or ""),
            "intensity": float(emotion.get("intensity", 0.0) or 0.0),
        },
        "self_mirror": {
            "selected_mirror": str(mirror.get("selected_mirror", "") or ""),
            "source": str(mirror.get("source", "") or ""),
        },
        "recovery_status": {
            "status": str(recovery.get("status", "") or ""),
            "needs_recovery": bool(recovery.get("needs_recovery")),
            "active_locks": list(recovery.get("active_locks") or [])[:3],
        },
        "old_wounds": {
            "open_count": int(wounds.get("open_count", 0) or 0),
            "top": list(wounds.get("top") or [])[:1],
        },
        "cerebellum_loop": {
            "health": str(loop.get("health", "") or ""),
            "model_profile": str(loop.get("model_profile", "") or ""),
            "preferred_preprocessor": str(loop.get("preferred_preprocessor", "") or ""),
        },
        "specialist_projection": {
            "specialist_id": str(specialist.get("specialist_id", "") or ""),
            "mode": str(specialist.get("mode", "") or ""),
            "posture_biases": list(specialist.get("posture_biases") or [])[:2],
        },
        "continuity_brief": dict(embodied.get("continuity_brief") or {}),
        **compress_emotion_runtime_summary(embodied),
    }
    pp = embodied.get("proprioceptive_pulse") or {}
    if isinstance(pp, dict) and pp:
        out["proprioceptive_pulse"] = {
            **{key: float(pp[key]) if isinstance(pp.get(key), (int, float)) else None
               for key in ("v", "p", "l", "c", "t", "g", "s")},
            "body_feeling": str(pp.get("body_feeling", "") or "")[:30],
            "status_tone": str(pp.get("status_tone", "") or "")[:16],
            "partial": bool(pp.get("partial")),
            "growth_summary": str(pp.get("growth_summary", "") or "")[:60],
            "growth_tone": str(pp.get("growth_tone", "") or "")[:16],
        }
        for key in (
            "growth_components",
            "growth_partial_sources",
            "growth_verified_evidence",
            "growth_observation",
            "projection_freshness",
            "measurement_quality",
            "_defaults_used",
            "ts",
        ):
            if key in pp:
                out["proprioceptive_pulse"][key] = pp[key]
    return out


def build_embodied_posture(
    *,
    session_id: str,
    activation_id: str,
    trace_id: str,
    phase: str,
    state_snapshot: Dict[str, Any],
    perception: Dict[str, Any],
    model_gate: Dict[str, Any],
    memory_route: Dict[str, Any],
    cost: Dict[str, Any],
    coordination: Dict[str, Any],
    exec_permission: str,
    validation_status: str,
    signals: List[str],
    continuity_contract: Dict[str, Any],
) -> Dict[str, Any]:
    active_locks = [
        lock_name
        for lock_name in ("confirm", "drift", "sovereignty")
        if bool((state_snapshot.get(f"{lock_name}_lock") or {}).get("active"))
    ]
    specialist_id = str(state_snapshot.get("current_agent") or coordination.get("owner_agent") or "")
    bottleneck = str(cost.get("bottleneck", "") or "")
    signal_labels = _build_emotion_signal_labels(signals)
    emotion_runtime = build_emotion_runtime_payload(
        state_snapshot=state_snapshot,
        session_id=session_id,
        activation_id=activation_id,
        phase=phase,
        exec_permission=exec_permission,
        validation_status=validation_status,
        signals=signals,
        signal_labels=signal_labels,
        bottleneck=bottleneck,
        coordination=coordination,
        memory_route=memory_route,
        model_gate=model_gate,
        runtime_pressure={
            "failure_taxonomy": dict((continuity_contract or {}).get("failure_taxonomy") or {}),
            "capability_pressure": dict((continuity_contract or {}).get("capability_pressure") or {}),
            "task_contract": dict((continuity_contract or {}).get("task_contract") or {}),
        },
        source_ref=(trace_id or session_id or phase),
    )
    ow = _derive_old_wounds(perception, validation_status)
    emotion_state = dict(emotion_runtime.get("emotion_state") or {})
    dims = dict(emotion_state.get("dimensions") or {})
    base_dir = _project_root()
    sb = dict(perception.get("settings_badges") or {})
    if not sb:
        try:
            sb = build_settings_badges_dict(base_dir)
        except Exception:
            sb = {}
    try:
        w_badges, e_badges = count_limb_warn_error(sb)
    except Exception:
        w_badges, e_badges = 0, 0
    sit = dict(perception.get("situation") or {})
    try:
        alerts_extra = int(sit.get("alerts", 0) or 0)
    except (TypeError, ValueError):
        alerts_extra = 0
    active_alerts = len(perception.get("warnings") or []) + alerts_extra
    cap_pl = str(((continuity_contract or {}).get("capability_pressure") or {}).get("pressure_level", "") or "")
    lineage_n, rules_n, rev_n, growth_partial_sources = _evolution_counts_for_pulse(base_dir)
    growth_evidence = _growth_evidence_for_pulse(
        base_dir,
        lineage_pending_count=lineage_n,
        active_proposals_count=rules_n,
        recent_evolution_events=rev_n,
        partial_sources=growth_partial_sources,
    )
    cal_path = base_dir / "data" / "governance" / "confidence_calibration.jsonl"
    pulse_defaults_used: list[str] = []
    if perception.get("governance_score") is None:
        pulse_defaults_used.append("governance_score")
    if "inbox_pending" not in perception:
        pulse_defaults_used.append("inbox_pending")
    if not cap_pl:
        pulse_defaults_used.append("capability_pressure")
    if "fatigue" in dims and dims.get("fatigue") is not None:
        try:
            fatigue_f = float(dims.get("fatigue"))
        except (TypeError, ValueError):
            fatigue_f = 0.0
            pulse_defaults_used.append("fatigue")
    else:
        fatigue_f = 0.0
        pulse_defaults_used.append("fatigue")
    if int(emotion_state.get("sample_count", 0) or 0) <= 0:
        pulse_defaults_used.append("emotion_trust")
        trust_f: Optional[float] = None
    else:
        try:
            trust_f = float(dims.get("trust"))
        except (TypeError, ValueError):
            pulse_defaults_used.append("emotion_trust")
            trust_f = None

    confidence_override: float | None = None
    quality_overrides: Dict[str, Dict[str, Any]] = {}
    try:
        from scripts.agent.agent_confidence_loop import read_confidence_trust_observation

        observation = read_confidence_trust_observation()
        confidence = dict(observation.get("confidence") or {})
        trust = dict(observation.get("trust") or {})
        quality_overrides["c"] = {
            "status": str(confidence.get("status") or "unknown"),
            "measurement_kind": str(confidence.get("measurement_kind") or "historical"),
            "source": "agent_confidence_history",
            "sample_count": int(confidence.get("sample_count", 0) or 0),
            "last_sample_at": confidence.get("last_sample_at"),
        }
        quality_overrides["t"] = {
            "status": str(trust.get("status") or "unknown"),
            "measurement_kind": str(trust.get("measurement_kind") or "policy"),
            "source": "agent_self_trust_policy",
            "sample_count": int(trust.get("sample_count", 0) or 0),
        }
        if confidence.get("eligible_for_override"):
            confidence_override = float(confidence.get("value"))
        else:
            pulse_defaults_used.append("confidence_calibration")
        if trust.get("measurement_kind") != "policy" and trust.get("status") == "available":
            trust_f = float(trust.get("value"))
    except Exception:
        pulse_defaults_used.append("confidence_calibration")

    pulse = compute_pulse(
        governance_score=perception.get("governance_score"),
        active_alerts=active_alerts,
        old_wounds=ow,
        capability_pressure=cap_pl,
        inbox_pending=perception.get("inbox_pending", 0),
        fatigue=fatigue_f,
        calibration_path=cal_path,
        emotion_trust=trust_f,
        lineage_pending_count=lineage_n,
        active_proposals_count=rules_n,
        recent_evolution_events=rev_n,
        defaults_used=pulse_defaults_used or None,
        settings_badge_warn_count=w_badges,
        settings_badge_error_count=e_badges,
        growth_evidence=growth_evidence,
        quality_overrides=quality_overrides,
        mdc_stale_seconds=_read_mdc_freshness(),
    )
    if confidence_override is not None:
        pulse = dict(pulse)
        pulse["c"] = round(max(0.0, min(1.0, confidence_override)), 3)
        pulse["t"] = round(max(0.0, min(1.0, trust_f)), 3)
        pulse["body_feeling"] = derive_body_feeling(
            float(pulse.get("v", 0.5)),
            float(pulse.get("p", 0.5)),
            float(pulse.get("l", 0.5)),
            float(pulse["c"]),
            float(pulse["t"]),
            float(pulse.get("g", 0.5)),
            s=float(pulse.get("s", 1.0)),
            settings_limb_warns=w_badges + e_badges,
        )[:30]

    return {
        "schema_version": "embodied-1.v1",
        "love_core": {
            "state": "serve_dawang_long_term_success",
            "summary": "守大王长期成功、守真实、守系统持续演化",
            "source": "embodied_runtime_min",
        },
        "emotion_posture": emotion_runtime.get("emotion_posture")
        or _derive_emotion_posture(
            exec_permission=exec_permission,
            phase=phase,
            signals=signals,
            bottleneck=bottleneck,
            validation_status=validation_status,
        ),
        "self_mirror": {
            "selected_mirror": str(memory_route.get("selected_mirror", "") or "mirror_plain_cn"),
            "source": str(memory_route.get("selected_mirror_source", "gate") or "gate"),
            "subconscious_loaded": bool(memory_route.get("subconscious_loaded")),
        },
        "recovery_status": _derive_recovery_status(
            exec_permission=exec_permission,
            validation_status=validation_status,
            active_locks=active_locks,
            bottleneck=bottleneck,
        ),
        "old_wounds": ow,
        "cerebellum_loop": _derive_cerebellum_loop(model_gate, cost),
        "specialist_projection": _derive_specialist_projection(specialist_id, coordination),
        "emotion_state": emotion_runtime.get("emotion_state") or {},
        "situational_activation": emotion_runtime.get("situational_activation") or {},
        "emotion_bias": emotion_runtime.get("emotion_bias") or {},
        "emotion_policy": emotion_runtime.get("emotion_policy") or {},
        "latest_event": emotion_runtime.get("latest_event") or {},
        "emotion_subject_id": str(emotion_runtime.get("emotion_subject_id") or ""),
        "continuity_brief": {
            "primary_failure": str(
                ((continuity_contract or {}).get("failure_taxonomy") or {}).get("primary", "") or ""
            ),
            "pressure_level": str(
                ((continuity_contract or {}).get("capability_pressure") or {}).get("pressure_level", "") or ""
            ),
            "carry_forward_bias": list((continuity_contract or {}).get("carry_forward_bias") or [])[:3],
        },
        "proprioceptive_pulse": pulse,
    }


def build_governance_packet_from_perception(perception: dict, trace_id: str) -> GovernancePacket:
    """从 agent_router_perception 的输出自动构建 GovernancePacket。"""
    packet = GovernancePacket(trace_id=trace_id)

    gov_score = perception.get("governance_score", 100)
    if gov_score < 100:
        packet.surface.append(
            GovernanceDimension(
                id="gov_score_gap",
                label=f"治理分 {gov_score}/100",
                severity="warning" if gov_score < 90 else "info",
                evidence=f"governance_score={gov_score}",
            )
        )

    for pit in perception.get("high_severity_pitfalls", []):
        pid = pit if isinstance(pit, str) else pit.get("id", "unknown")
        packet.anchor.append(
            GovernanceDimension(
                id=pid,
                label=f"高危陷阱 {pid}",
                severity="high",
                evidence=str(pit),
            )
        )

    situation = perception.get("situation", {})
    weak = situation.get("weak_modules", [])
    for mod in weak:
        packet.cluster.append(
            GovernanceDimension(
                id=f"weak_{mod}",
                label=f"弱模块 {mod}",
                severity="warning",
            )
        )

    alerts = situation.get("alerts", 0)
    if alerts > 0:
        packet.state.append(
            GovernanceDimension(
                id="active_alerts",
                label=f"{alerts} 个活跃告警",
                severity="warning",
                evidence=f"alerts={alerts}",
            )
        )

    feedback = perception.get("feedback_risk", {})
    high_fb = feedback.get("high_priority_count", 0)
    if high_fb > 0:
        for issue in feedback.get("top_issues", [])[:3]:
            packet.strategy.append(
                GovernanceDimension(
                    id=f"fb_{issue.get('type', 'unknown')}",
                    label=issue.get("summary", "")[:80],
                    severity="high",
                )
            )

    chain_map_count = perception.get("chain_map_count", 0)
    if chain_map_count:
        packet.chain.append(
            GovernanceDimension(
                id="chain_map",
                label=f"{chain_map_count} 条系统链路",
                severity="info",
            )
        )

    _inject_diagnostic_signals(packet, perception)

    return packet


def _inject_diagnostic_signals(packet: GovernancePacket, perception: dict) -> None:
    """注入自诊断信号：解耦指标、日志健康、九链弱节点（P1.3 自诊断升级）。"""
    import json
    from pathlib import Path

    base = _project_root()

    try:
        decoupling_path = base / "data" / "governance" / "decoupling_metrics.json"
        if decoupling_path.exists():
            dm = json.loads(decoupling_path.read_text(encoding="utf-8"))
            overall = dm.get("overall_score")
            if overall is None:
                packet.state.append(
                    GovernanceDimension(
                        id="decoupling_gap",
                        label="解耦分缺测（文件无 overall_score）",
                        severity="info",
                        evidence=f"path={decoupling_path.name}, overall=None",
                    )
                )
            else:
                overall = float(overall)
                reverse_deps = dm.get("reverse_dependency_violations", [])
                if overall < 80:
                    packet.surface.append(
                        GovernanceDimension(
                            id="decoupling_gap",
                            label=f"解耦分 {overall}/100，{len(reverse_deps)} 条反向依赖",
                            severity="warning" if overall >= 60 else "high",
                            evidence=f"overall={overall}, violations={len(reverse_deps)}",
                        )
                    )
    except Exception:
        pass

    try:
        system_state_path = base / "data" / "agent_inbox" / "system_state.json"
        if system_state_path.exists():
            ss = json.loads(system_state_path.read_text(encoding="utf-8"))
            log_warnings = ss.get("log_warnings", [])
            stale_files = ss.get("stale_data_files", [])
            if log_warnings:
                packet.state.append(
                    GovernanceDimension(
                        id="log_health",
                        label=f"{len(log_warnings)} 个日志健康告警",
                        severity="warning",
                        evidence="; ".join(str(w)[:60] for w in log_warnings[:3]),
                    )
                )
            if stale_files:
                packet.state.append(
                    GovernanceDimension(
                        id="stale_data",
                        label=f"{len(stale_files)} 个陈旧数据文件",
                        severity="info",
                        evidence="; ".join(str(f)[:40] for f in stale_files[:3]),
                    )
                )
    except Exception:
        pass

    try:
        latest_check_path = base / "data" / "governance" / "latest_check.json"
        if latest_check_path.exists():
            lc = json.loads(latest_check_path.read_text(encoding="utf-8"))
            failed = lc.get("failed", 0)
            if failed > 0:
                checks = lc.get("checks", {})
                failed_names = [k for k, v in checks.items() if isinstance(v, dict) and v.get("status") == "fail"]
                packet.surface.append(
                    GovernanceDimension(
                        id="governance_check_failures",
                        label=f"治理检查 {failed} 项失败",
                        severity="warning" if failed <= 2 else "high",
                        evidence=", ".join(failed_names[:5]),
                    )
                )
    except Exception:
        pass


def _pick_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    return bool(value)


def _index_fresh(perception: dict, keyword: str) -> bool:
    warnings = [str(w).lower() for w in (perception.get("warnings") or [])]
    return not any(keyword in w for w in warnings)


def _session_context_needed(
    phase: str,
    chain_decision: Dict[str, Any],
    long_chain_state: Dict[str, Any],
    state_snapshot: Dict[str, Any],
) -> bool:
    if phase not in {"route", "return"}:
        return False
    if str(chain_decision.get("task_shape", "") or "") == "long":
        return True
    if long_chain_state.get("long_chain_id"):
        return True
    if state_snapshot.get("prior_trace_id") or state_snapshot.get("task_context"):
        return True
    return False


def _session_context_ready(memory_route: Dict[str, Any], state_snapshot: Dict[str, Any]) -> bool:
    if bool(memory_route.get("session_context_loaded")):
        return True
    if state_snapshot.get("prior_trace_id") or state_snapshot.get("task_context"):
        return True
    if state_snapshot.get("history"):
        return True
    return False


def build_execution_stability_packet(
    *,
    trace_id: str = "",
    session_id: str = "",
    activation_id: str = "",
    phase: str = "",
    state_snapshot: Optional[dict] = None,
    perception: Optional[dict] = None,
    model_gate: Optional[dict] = None,
    selected_mirror: str = "",
    selected_mirror_source: str = "gate",
    fallback_to_plain: bool = False,
    fallback_reason: str = "",
    subconscious_loaded: Optional[bool] = None,
    session_context_loaded: Optional[bool] = None,
    kg_hits_loaded: Optional[bool] = None,
    validation_status: str = "",
    validation_missing: Optional[List[str]] = None,
    has_governance_check: bool = False,
    has_return_hooks: bool = False,
    chain_decision: Optional[dict] = None,
    specialist_decision: Optional[dict] = None,
) -> ExecutionStabilityPacket:
    state_snapshot = state_snapshot or {}
    perception = perception or {}
    model_gate = dict(model_gate or {})
    if not model_gate:
        # 防止稳定性包缺失核心字段：当上游未透传 model_gate 时，至少提供最小契约。
        fallback_profile = (
            str(
                perception.get("cursor_model_identity") or state_snapshot.get("cursor_model_identity") or "unknown"
            ).strip()
            or "unknown"
        )
        model_gate = {
            "model_profile": fallback_profile,
            "memory_profile": "",
            "execution_mode": "guarded",
            "token_budget": 0,
            "source": "stability_fallback",
            "default_task_type": "subconscious_pack_draft",
            "default_task_layer": "subbrain_coach",
            "current_hit_layer": "subbrain_coach",
            "escalation_source": "",
            "escalation_target": "",
            "high_frequency_offload_hit": False,
            "actual_model_router": "",
            "actual_model_name": "",
            "strong_brain_semantics": "",
            "strong_brain_actual_call": False,
            "strong_brain_actual_model": "",
            "strong_brain_resolution": "",
        }
    else:
        model_gate.setdefault("execution_mode", "guarded")
        model_gate.setdefault("token_budget", 0)
        model_gate.setdefault("default_task_type", "")
        model_gate.setdefault("default_task_layer", "")
        model_gate.setdefault("current_hit_layer", "")
        model_gate.setdefault("escalation_source", "")
        model_gate.setdefault("escalation_target", "")
        model_gate.setdefault("high_frequency_offload_hit", False)
        model_gate.setdefault("actual_model_router", "")
        model_gate.setdefault("actual_model_name", "")
        model_gate.setdefault("strong_brain_semantics", "")
        model_gate.setdefault("strong_brain_actual_call", False)
        model_gate.setdefault("strong_brain_actual_model", "")
        model_gate.setdefault("strong_brain_resolution", "")

    confirm_lock = dict(state_snapshot.get("confirm_lock") or {})
    drift_lock = dict(state_snapshot.get("drift_lock") or {})
    sovereignty_lock = dict(state_snapshot.get("sovereignty_lock") or {})

    memory_route = {
        "selected_mirror": selected_mirror or state_snapshot.get("latest_selected_mirror", "") or "mirror_plain_cn",
        "selected_mirror_source": selected_mirror_source
        or state_snapshot.get("latest_selected_mirror_source", "gate")
        or "gate",
        "fallback_to_plain": bool(fallback_to_plain),
        "fallback_reason": fallback_reason or state_snapshot.get("latest_stability_fallback_reason", "") or "",
        "subconscious_loaded": _pick_bool(subconscious_loaded),
        "session_context_loaded": _pick_bool(session_context_loaded),
        "kg_hits_loaded": _pick_bool(kg_hits_loaded),
    }
    chain_decision = dict(chain_decision or {})
    specialist_decision = dict(specialist_decision or {})
    continuity_contract = build_continuity_contract(
        state_snapshot=state_snapshot,
        task_context=str(state_snapshot.get("task_context") or ""),
    )
    long_chain_state = dict((state_snapshot or {}).get("long_chain_state") or {})
    session_context_needed = _session_context_needed(phase, chain_decision, long_chain_state, state_snapshot)
    session_context_ready = _session_context_ready(memory_route, state_snapshot)

    risk_level = "low"
    signals: List[str] = []
    if drift_lock.get("active"):
        risk_level = "high"
        signals.append(f"drift_lock:{drift_lock.get('reason', 'risk_detected')}")
    if confirm_lock.get("active"):
        risk_level = "medium" if risk_level == "low" else risk_level
        signals.append(f"confirm_lock:{confirm_lock.get('reason', 'analysis_only')}")
    bottleneck = str((perception.get("efficiency") or {}).get("bottleneck", "") or "").strip()
    if bottleneck:
        signals.append(f"bottleneck:{bottleneck[:80]}")
    if memory_route["fallback_reason"]:
        signals.append(f"memory_fallback:{memory_route['fallback_reason']}")
    if session_context_needed and not session_context_ready:
        signals.append("missing_session_context")
    primary_failure = str((continuity_contract.get("failure_taxonomy") or {}).get("primary", "") or "").strip()
    if primary_failure:
        signals.append(f"failure_taxonomy:{primary_failure}")
    capability_pressure = dict(continuity_contract.get("capability_pressure") or {})
    if capability_pressure.get("pressure_level") == "high":
        signals.append("capability_pressure:high")

    context_health = {
        "session_memory_available": bool(state_snapshot.get("history") or state_snapshot.get("prior_trace_id")),
        "session_context_needed": session_context_needed,
        "session_context_ready": session_context_ready,
        "continuity_ready": bool(continuity_contract.get("recall_ready")),
        "recent_chain_log_available": bool(trace_id),
        "subconscious_fresh": memory_route["subconscious_loaded"],
        "kg_index_fresh": _index_fresh(perception, "knowledge_graph"),
        "doc_index_fresh": _index_fresh(perception, "doc_index"),
    }

    cost = {
        "token_budget": model_gate.get("token_budget", 0),
        "efficiency_overall": float((perception.get("efficiency") or {}).get("overall", 0.0) or 0.0),
        "bottleneck": bottleneck,
        "preferred_preprocessor": (
            "32b"
            if not drift_lock.get("active")
            else ("sub_brain" if model_gate.get("model_profile") == "opus" else "none")
        ),
    }

    validation_missing = list(validation_missing or [])
    validation = {
        "status": validation_status or "pending",
        "evidence_count": 0 if not has_return_hooks else 1,
        "has_governance_check": bool(has_governance_check),
        "has_return_hooks": bool(has_return_hooks),
        "missing": validation_missing,
    }
    _perc_stab = (
        str(
            perception.get("execution_stability_status")
            or (perception.get("execution_stability") or {}).get("status", "")
            or ""
        )
        .strip()
        .lower()
    )
    _stability_perception_fail = _perc_stab in ("fail", "failed", "error", "degraded")
    current_wave = dict(long_chain_state.get("current_wave") or {})
    transition_gate = dict(long_chain_state.get("transition_gate") or {})
    closure_contract = dict(long_chain_state.get("closure_contract") or {})
    coordination = {
        "task_shape": str(chain_decision.get("task_shape", "") or ""),
        "chain_reason": str(chain_decision.get("reason", "") or ""),
        "chain_strategy": str(chain_decision.get("chain_strategy", "") or ""),
        "recommended_chain": str(chain_decision.get("recommended_chain", "") or ""),
        "owner_agent": str(specialist_decision.get("owner", "") or ""),
        "recommended_next": str(specialist_decision.get("recommended_next", "") or ""),
        "mode": str(specialist_decision.get("mode", "") or ""),
        "long_chain_id": str(long_chain_state.get("long_chain_id", "") or ""),
        "current_wave_id": str(current_wave.get("wave_id", "") or ""),
        "current_wave_status": str(current_wave.get("status", "") or ""),
        "transition_status": str(transition_gate.get("status", "") or ""),
        "closure_status": str(closure_contract.get("status", "") or ""),
        "continuation_decision": str(long_chain_state.get("continuation_decision", "") or ""),
        "stop_reason": str(transition_gate.get("stop_reason", "") or ""),
        "failure_taxonomy": primary_failure,
        "task_contract_ready": bool((continuity_contract.get("task_contract") or {}).get("acceptance_ready")),
    }

    execution_mode = str(model_gate.get("execution_mode", "") or "")
    if confirm_lock.get("active") or drift_lock.get("active") or sovereignty_lock.get("active"):
        exec_permission = "blocked"
    elif execution_mode == "read_only":
        exec_permission = "read_only"
    else:
        exec_permission = "allow"

    embodied = build_embodied_posture(
        session_id=session_id,
        activation_id=activation_id,
        trace_id=trace_id,
        phase=phase,
        state_snapshot=state_snapshot,
        perception=perception,
        model_gate=model_gate,
        memory_route=memory_route,
        cost=cost,
        coordination=coordination,
        exec_permission=exec_permission,
        validation_status=validation.get("status", "pending"),
        signals=signals,
        continuity_contract=continuity_contract,
    )

    top_actions: List[str] = []
    if confirm_lock.get("active"):
        top_actions.append("request_explicit_execute_confirm")
    if drift_lock.get("active"):
        top_actions.append("run_governance_probe")
    if session_context_needed and not session_context_ready:
        top_actions.append("load_session_context")
    if memory_route["fallback_reason"]:
        top_actions.append("review_memory_fallback")
    if not (continuity_contract.get("task_contract") or {}).get("acceptance_ready", False):
        top_actions.append("tighten_task_contract")
    if embodied.get("recovery_status", {}).get("needs_recovery"):
        top_actions.append("schedule_recovery_consolidation")
    if embodied.get("old_wounds", {}).get("open_count", 0):
        top_actions.append("review_old_wounds")
    for bias in list((embodied.get("emotion_bias") or {}).get("biases") or [])[:2]:
        if isinstance(bias, str) and bias and bias not in top_actions:
            top_actions.append(bias)
    if not top_actions:
        top_actions.append("continue_with_current_chain")

    _vs = str(validation.get("status") or "").strip().lower()
    if exec_permission == "allow" and _vs in ("failed", "needs_review"):
        _hb = f"执行稳定性校验为「{_vs}」，建议先处置风险再继续。"
    elif exec_permission == "allow" and _stability_perception_fail:
        _hb = "稳定性侧评为未过线（perception.execution_stability_status），" "建议先对照 perception 与长链闸门再推进。"
    elif exec_permission != "allow":
        _hb = "当前仅允许侦查/分析，需先解除锁并补齐关键上下文。"
    elif phase in {"route", "return"}:
        _hb = "当前可继续执行，但建议优先使用低成本预处理链。"
    else:
        _hb = "当前稳定性正常，可按既有执行链推进。"

    summary = {
        "task_context": str(state_snapshot.get("task_context") or ""),
        "exec_permission": exec_permission,
        "top_risks": signals[:5],
        "top_risk_labels": [label for label in (_humanize_stability_risk(item) for item in signals[:5]) if label][:5],
        "top_actions": top_actions[:5],
        "top_action_labels": [
            label for label in (_humanize_stability_action(item) for item in top_actions[:5]) if label
        ][:5],
        "human_brief": _hb,
        "failure_taxonomy": primary_failure,
        "capability_pressure": str(capability_pressure.get("pressure_level", "") or ""),
        "capability_pressure_label": _humanize_capability_pressure(capability_pressure.get("pressure_level", "")),
        "task_contract": dict(continuity_contract.get("task_contract") or {}),
        "default_task_type": str(model_gate.get("default_task_type", "") or ""),
        "default_task_layer": str(model_gate.get("default_task_layer", "") or ""),
        "current_hit_layer": str(model_gate.get("current_hit_layer", "") or ""),
        "escalation_source": str(model_gate.get("escalation_source", "") or ""),
        "escalation_target": str(model_gate.get("escalation_target", "") or ""),
        "high_frequency_offload_hit": bool(model_gate.get("high_frequency_offload_hit")),
        "actual_model_router": str(model_gate.get("actual_model_router", "") or ""),
        "actual_model_name": str(model_gate.get("actual_model_name", "") or ""),
        "strong_brain_semantics": str(model_gate.get("strong_brain_semantics", "") or ""),
        "strong_brain_actual_call": bool(model_gate.get("strong_brain_actual_call")),
        "strong_brain_actual_model": str(model_gate.get("strong_brain_actual_model", "") or ""),
        "strong_brain_resolution": str(model_gate.get("strong_brain_resolution", "") or ""),
    }

    return ExecutionStabilityPacket(
        trace_id=trace_id,
        session_id=session_id,
        activation_id=activation_id,
        phase=phase,
        locks={
            "confirm": confirm_lock,
            "drift": drift_lock,
            "sovereignty": sovereignty_lock,
        },
        model_gate=model_gate,
        memory_route=memory_route,
        drift={
            "risk_level": risk_level,
            "signals": signals[:8],
            "degraded_to_read_only": exec_permission != "allow",
            "needs_governance_probe": bool(drift_lock.get("active")),
        },
        context_health=context_health,
        cost=cost,
        validation=validation,
        coordination=coordination,
        embodied=embodied,
        summary=summary,
    )
