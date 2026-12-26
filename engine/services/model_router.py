"""
模型路由器 — 任务类型 -> 最佳模型选择 + 降级链（MoE v4）

远端双脑（角色为规范名，具体模型由 config.sub_brain + 配置中心 config_id 单一真源解出）：
  副脑 — 见 `config.sub_brain.SUB_BRAIN_*`（现=qwen3.8-flash · 百炼；历史曾用 Qwen3.5-122B/zensign）
  小脑 — 见 `config.sub_brain.CEREBELLUM_*`（现=qwen3.8-flash · 百炼；历史曾用 Qwen3-Coder-Next 80B/9701）

豆包 — doubao-seed-2 (云端)；Opus — Cursor 内置（不在本路由器管辖）

降级链：副脑 → 豆包(云端) → Opus(Cursor兜底，需人工)
"""

import json
import time
import logging
import os
from pathlib import Path
from typing import Any, Optional

from config.sub_brain import (
    SUB_BRAIN_MODEL,
    SUB_BRAIN_SHORT_TAG,
    SUB_BRAIN_CONFIG_ID,
    SUB_BRAIN_TASK_BACKEND,
    SUB_BRAIN_UPGRADE_TARGET,
    CEREBELLUM_MODEL,
    CEREBELLUM_CONFIG_ID,
)
from services.model_usage_context import get_model_usage_correlation

logger = logging.getLogger(__name__)

_MODEL_HEALTH_PROBE_EVERY = 25
_model_health_probe_counter = 0
_CEREBELLUM_HEALTH_PATH = Path("data/governance/cerebellum_health.json")


def _tail_text_lines(path: Path, max_lines: int = 500) -> list[str]:
    if not path.exists():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    return lines[-max_lines:]


def _refresh_moe_layer_health_artifact() -> None:
    """从 unified 用量尾部聚合小脑/副脑成功率（节流，避免每次调用扫全文件）。"""
    global _model_health_probe_counter
    _model_health_probe_counter += 1
    if _model_health_probe_counter % _MODEL_HEALTH_PROBE_EVERY != 0:
        return
    lines = _tail_text_lines(MODEL_USAGE_UNIFIED_REL, max_lines=600)
    # 与 actual_layer 字符串一致（含 strong_brain_final 主脑语义层）
    buckets: dict[str, list[dict]] = {
        "cerebellum_high_freq": [],
        "cerebellum_code_local": [],
        "subbrain_coach": [],
        "strong_brain_final": [],
    }
    for line in lines:
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        al = str(e.get("actual_layer") or e.get("default_layer") or "")
        if al not in buckets:
            continue
        buckets[al].append(e)

    def _agg(rows: list[dict]) -> dict[str, Any]:
        if not rows:
            return {"n": 0, "success_rate": None, "avg_latency_ms": None, "last_error": ""}
        ok = sum(1 for r in rows if r.get("success") is True or str(r.get("status", "")).lower() == "success")
        lat = [float(r.get("latency_ms") or 0) for r in rows if float(r.get("latency_ms") or 0) > 0]
        errs = [str(r.get("error") or "") for r in rows if r.get("error")]
        return {
            "n": len(rows),
            "success_rate": round(ok / len(rows), 4),
            "avg_latency_ms": round(sum(lat) / len(lat), 2) if lat else None,
            "last_error": errs[-1][:200] if errs else "",
        }

    payload = {
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "model_usage_unified.jsonl_tail",
        "layers": {
            "cerebellum_high_freq": _agg(buckets["cerebellum_high_freq"]),
            "cerebellum_code_local": _agg(buckets["cerebellum_code_local"]),
            "subbrain_coach": _agg(buckets["subbrain_coach"]),
            "strong_brain_final": _agg(buckets["strong_brain_final"]),
        },
    }
    try:
        _CEREBELLUM_HEALTH_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CEREBELLUM_HEALTH_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


TASK_LAYER_CEREBELLUM_HIGH_FREQ = "cerebellum_high_freq"
TASK_LAYER_CEREBELLUM_CODE_LOCAL = "cerebellum_code_local"
TASK_LAYER_SUBBRAIN_COACH = "subbrain_coach"
TASK_LAYER_STRONG_BRAIN_FINAL = "strong_brain_final"

TASK_LAYER_MODEL_ALIAS = {
    TASK_LAYER_CEREBELLUM_HIGH_FREQ: "sub_brain",
    TASK_LAYER_CEREBELLUM_CODE_LOCAL: "sub_brain",
    TASK_LAYER_SUBBRAIN_COACH: "sub_brain",
    TASK_LAYER_STRONG_BRAIN_FINAL: "sub_brain",
}

_TASK_LAYER_RANK = {
    TASK_LAYER_CEREBELLUM_HIGH_FREQ: 1,
    TASK_LAYER_CEREBELLUM_CODE_LOCAL: 1,
    TASK_LAYER_SUBBRAIN_COACH: 2,
    TASK_LAYER_STRONG_BRAIN_FINAL: 3,
}

__siqqis_core_manifest__ = {
    "dimension": "dual_brain",
    "capabilities": [
        {
            "id": "model_routing_engine",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "file_fresh", "target": "data/model_usage_unified.jsonl", "threshold_hours": 24},
            "upstream": ["api_gateway/config/__init__.py"],
            "downstream": ["data/model_usage_unified.jsonl"],
        },
        {
            "id": "log_routing_decision",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "file_nonempty", "target": "data/model_usage_unified.jsonl"},
            "upstream": [],
            "downstream": ["data/model_usage_unified.jsonl"],
            "upstream": ["config/sub_brain.py", "services/local_llm_client.py", "services/model_usage_context.py"],
        },
    ],
}

ROUTING_TABLE = {
    "intent_classify": {"primary": "sub_brain", "tier": "instant", "layer": TASK_LAYER_SUBBRAIN_COACH, "fallback_chain": ["sub_brain"]},
    "daily_analysis": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "deep_reasoning": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "code_analysis": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "visual_qc": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "chat": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "summarization": {"primary": "sub_brain", "tier": "light", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "governance": {"primary": "sub_brain", "tier": "light", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "file_reading": {"primary": "sub_brain", "tier": "light", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "doc_scan": {"primary": "sub_brain", "tier": "light", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "deep_analysis": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "opus_preprocessing": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "code_review": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "shadow": {"primary": "sub_brain", "tier": "light", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "tts_assist": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
    },
    "heartbeat_summary": {
        "primary": "sub_brain",
        "tier": "instant",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
        "fallback_chain": ["sub_brain"],
    },
    "self_posture_snapshot": {
        "primary": "sub_brain",
        "tier": "instant",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
        "fallback_chain": ["sub_brain"],
    },
    "subconscious_pack_draft": {
        "primary": "sub_brain",
        "tier": "instant",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
        "fallback_chain": ["sub_brain"],
    },
    "light_anomaly_cluster": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
    },
    "recovery_suggestion_draft": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
    },
    "local_code_risk_hint": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_CODE_LOCAL,
        "high_frequency_offload": True,
    },
    "daily_or_stage_retro": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "pattern_integration": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "small_brain_upgrade_proposal": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "rule_candidate_generation": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "long_context_preprocess": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "failure_reason_analysis": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "final_architecture_verdict": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_STRONG_BRAIN_FINAL},
    "redline_final_decision": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_STRONG_BRAIN_FINAL},
    "multi_module_conflict_review": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_STRONG_BRAIN_FINAL},
    "local_vllm": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
    },
    "local_sub_brain": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "local_degradation": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    # 史料工坊 · 文档处理任务族（ADR-0041 v0.2 · 2026-04-24）
    # 见 docs/adr/ADR-0041-shiliao-backend-on-siqqis_core-router.md §决策 2
    "document_ocr_printed": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
    },
    "document_ocr_handwriting": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "document_ocr_historical": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "document_layout_parse": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "document_structure_extract": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "document_evidence_stamp": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
    },
    "document_review_hint": {
        "primary": "sub_brain",
        "tier": "light",
        "layer": TASK_LAYER_CEREBELLUM_HIGH_FREQ,
        "high_frequency_offload": True,
    },
    "document_citation_check": {"primary": "sub_brain", "tier": "heavy", "layer": TASK_LAYER_SUBBRAIN_COACH},
    "document_ner_extract": {"primary": "sub_brain", "tier": "standard", "layer": TASK_LAYER_SUBBRAIN_COACH},
}

DEGRADATION_CHAIN = ["sub_brain", "doubao-seed-2"]

MODEL_NAME_MAP = {
    "qwen3-32b": "qwen3:32b",
    "qwen25-coder-32b": CEREBELLUM_MODEL,
    "sub_brain": SUB_BRAIN_MODEL,
    "doubao-seed-2": "doubao-seed-2-250615",
    "qwen3-235b": SUB_BRAIN_MODEL,
}


def _sub_brain_router_model() -> str:
    """副脑任务的当前实际承接模型；五一临时可切小脑，节后切 DeepSeekV4。"""
    if SUB_BRAIN_TASK_BACKEND in {
        "cerebellum",
        "small_brain",
        "qwen3_80b",
        "qwen3-coder-next",
        "qwennext",
        "qwen_next",
    }:
        return CEREBELLUM_MODEL
    return SUB_BRAIN_MODEL


def _sub_brain_router_config_id() -> str:
    if SUB_BRAIN_TASK_BACKEND in {
        "cerebellum",
        "small_brain",
        "qwen3_80b",
        "qwen3-coder-next",
        "qwennext",
        "qwen_next",
    }:
        return CEREBELLUM_CONFIG_ID
    return SUB_BRAIN_CONFIG_ID


CONFIG_ID_MAP: dict[str, str] = {
    "sub_brain": _sub_brain_router_config_id(),
    "qwen3-32b": CEREBELLUM_CONFIG_ID,
    "qwen25-coder-32b": CEREBELLUM_CONFIG_ID,
    "doubao-seed-2": "doubao_1771347312056",
}


def resolve_config_id(router_name: str) -> str | None:
    """将路由器内部名称映射为 API Gateway config_id，找不到则 None。"""
    if router_name == "sub_brain":
        return _sub_brain_router_config_id()
    return CONFIG_ID_MAP.get(router_name)


_config_path = Path("config/model_routing.json")
_custom_table: Optional[dict] = None


def _load_custom_table() -> dict:
    global _custom_table
    if _custom_table is not None:
        return _custom_table
    if _config_path.exists():
        try:
            _custom_table = json.loads(_config_path.read_text(encoding="utf-8"))
            return _custom_table
        except Exception:
            pass
    _custom_table = {}
    return _custom_table


def resolve_model_name(router_name: str) -> str:
    """将路由器内部名称映射为实际调用名称。"""
    if router_name == "sub_brain":
        return _sub_brain_router_model()
    return MODEL_NAME_MAP.get(router_name, router_name)


def resolve_model_alias(model_or_layer: str) -> str:
    """兼容任务层级别名输入，返回实际路由器模型名。"""
    alias = TASK_LAYER_MODEL_ALIAS.get(model_or_layer, model_or_layer)
    return resolve_model_name(alias)


def _normalize_route_entry(task_type: str, entry: dict[str, Any]) -> dict[str, Any]:
    primary = str(entry.get("primary") or "sub_brain")
    layer = str(entry.get("layer") or TASK_LAYER_SUBBRAIN_COACH)
    result = {
        "primary": primary,
        "tier": str(entry.get("tier") or "standard"),
        "layer": layer,
        "high_frequency_offload": bool(entry.get("high_frequency_offload", layer.startswith("cerebellum_"))),
        "task_type": task_type,
    }
    # 保留 per-task-type fallback_chain（若存在）
    if "fallback_chain" in entry:
        result["fallback_chain"] = list(entry["fallback_chain"])
    return result


def infer_actual_layer(chosen_model: str, default_layer: str = "") -> str:
    model = (chosen_model or "").lower()
    if not model:
        return default_layer or TASK_LAYER_SUBBRAIN_COACH
    if "claude" in model or "opus" in model or "gpt-5" in model:
        return TASK_LAYER_STRONG_BRAIN_FINAL
    if "gemini" in model or "doubao" in model:
        return TASK_LAYER_SUBBRAIN_COACH
    if "122b" in model or "235b" in model or ("gptq" in model and "qwen" in model):
        return TASK_LAYER_SUBBRAIN_COACH
    if "qwen3-coder-next" in model or "qwennext" in model:
        return default_layer or TASK_LAYER_CEREBELLUM_HIGH_FREQ
    if "coder" in model and "32b" in model:
        return default_layer or TASK_LAYER_CEREBELLUM_CODE_LOCAL
    if "32b" in model or "qwen3:32b" in model or "qwen/qwen3-32b" in model:
        return default_layer or TASK_LAYER_CEREBELLUM_HIGH_FREQ
    return default_layer or TASK_LAYER_SUBBRAIN_COACH


def _strong_brain_semantics(
    *,
    default_layer: str,
    actual_layer: str,
    chosen_model: str,
    escalation_target: str,
) -> dict[str, Any]:
    strong_involved = any(
        layer == TASK_LAYER_STRONG_BRAIN_FINAL for layer in (default_layer, actual_layer, escalation_target)
    )
    if not strong_involved:
        return {
            "strong_brain_semantics": "",
            "strong_brain_actual_call": False,
            "strong_brain_actual_model": "",
            "strong_brain_resolution": "",
        }
    actual_strong_call = actual_layer == TASK_LAYER_STRONG_BRAIN_FINAL
    if actual_strong_call:
        semantic = "actual_strong_model_call"
        resolution = "当前命中已是强模型实际调用"
    elif escalation_target == TASK_LAYER_STRONG_BRAIN_FINAL:
        semantic = "escalation_target_only"
        resolution = "当前仅声明升级目标为强模型，真实调用仍停留在非强模型层"
    else:
        semantic = "layer_semantics_only"
        resolution = "当前仅声明最终裁决层语义，真实调用仍停留在非强模型层"
    return {
        "strong_brain_semantics": semantic,
        "strong_brain_actual_call": actual_strong_call,
        "strong_brain_actual_model": chosen_model if actual_strong_call else "",
        "strong_brain_resolution": resolution,
    }


def resolve_task_layer(task_type: str) -> str:
    return str(route(task_type).get("default_layer") or TASK_LAYER_SUBBRAIN_COACH)


def build_task_layer_contract(
    task_type: str,
    *,
    chosen_model: str = "",
    escalated: Optional[bool] = None,
    escalation_target: str = "",
    escalation_source: str = "",
) -> dict[str, Any]:
    route_info = route(task_type)
    default_layer = str(route_info.get("default_layer") or TASK_LAYER_SUBBRAIN_COACH)
    actual_layer = infer_actual_layer(chosen_model, default_layer=default_layer)
    rank_default = _TASK_LAYER_RANK.get(default_layer, 0)
    rank_actual = _TASK_LAYER_RANK.get(actual_layer, 0)
    inferred_escalated = rank_actual > rank_default
    resolved_escalated = inferred_escalated if escalated is None else bool(escalated)
    resolved_target = escalation_target or (actual_layer if resolved_escalated else "")
    resolved_source = escalation_source or (default_layer if resolved_escalated else "")
    semantics = _strong_brain_semantics(
        default_layer=default_layer,
        actual_layer=actual_layer,
        chosen_model=chosen_model,
        escalation_target=resolved_target,
    )
    return {
        "default_layer": default_layer,
        "actual_layer": actual_layer,
        "escalated": resolved_escalated,
        "escalation_source": resolved_source,
        "escalation_target": resolved_target,
        "high_frequency_offload": bool(route_info.get("high_frequency_offload")),
        "actual_model_router": str(chosen_model or route_info.get("model") or ""),
        "actual_model_name": resolve_model_name(chosen_model or str(route_info.get("model") or "")),
        **semantics,
    }


def route(task_type: str) -> dict:
    """根据任务类型返回推荐模型。

    Returns:
        {"model": "sub_brain", "tier": "standard", "source": "routing_table",
         "actual_model": SUB_BRAIN_MODEL}
    """
    custom = _load_custom_table()
    raw_entry = custom.get(task_type) or ROUTING_TABLE.get(task_type) or ROUTING_TABLE.get("chat") or {}
    entry = _normalize_route_entry(task_type, raw_entry)
    primary = entry["primary"]
    return {
        "model": primary,
        "actual_model": resolve_model_name(primary),
        "tier": entry.get("tier", "standard"),
        "layer": entry.get("layer", TASK_LAYER_SUBBRAIN_COACH),
        "default_layer": entry.get("layer", TASK_LAYER_SUBBRAIN_COACH),
        "high_frequency_offload": bool(entry.get("high_frequency_offload")),
        "sub_brain_task_backend": SUB_BRAIN_TASK_BACKEND,
        "sub_brain_upgrade_target": SUB_BRAIN_UPGRADE_TARGET,
        "source": "custom" if task_type in custom else "default",
    }


def get_degradation_chain(current_model: str) -> list:
    """从当前模型开始，返回剩余的降级链。"""
    try:
        idx = DEGRADATION_CHAIN.index(current_model)
        return DEGRADATION_CHAIN[idx + 1 :]
    except ValueError:
        return DEGRADATION_CHAIN[-2:]


def get_routing_table() -> dict:
    """返回合并后的完整路由表（供API展示）。"""
    custom = _load_custom_table()
    merged = dict(ROUTING_TABLE)
    merged.update(custom)
    return {task_type: _normalize_route_entry(task_type, entry) for task_type, entry in merged.items()}


def route_request(task_type: str) -> dict:
    """向后兼容旧接口名称。"""
    return route(task_type)


MODEL_USAGE_UNIFIED_REL = Path("data/model_usage_unified.jsonl")
HOST_SESSION_LEDGER_REL = Path("data/session_runtime/host_session_ledger.jsonl")
CIRCUIT_STATE_PATH = Path("data/governance/model_circuit_state.json")

# 断路器：与 DEGRADATION_CHAIN 槽位一致。
_CIRCUIT_NEVER_OPEN = frozenset()
_CIRCUIT_FAIL_THRESHOLD = 5
_CIRCUIT_COOLDOWN_SEC = {
    "sub_brain": 180,
    "doubao-seed-2": 300,
    "primary": 300,
}


def _default_circuit_entry() -> dict[str, Any]:
    return {
        "state": "closed",
        "fail_streak": 0,
        "opened_at": None,
        "cooldown_until": None,
    }


def _load_circuit_state() -> dict[str, Any]:
    if not CIRCUIT_STATE_PATH.exists():
        return {"providers": {}, "updated_at": None}
    try:
        data = json.loads(CIRCUIT_STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "providers" in data:
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"providers": {}, "updated_at": None}


def _save_circuit_state(data: dict[str, Any]) -> None:
    CIRCUIT_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    CIRCUIT_STATE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def model_display_to_router_slot(display: str) -> str:
    """将用量/API 返回的模型名字映射到 DEGRADATION_CHAIN 槽位。"""
    d = (display or "").lower()
    for slot in DEGRADATION_CHAIN:
        alias = resolve_model_name(slot).lower()
        if alias and (alias in d or d in alias):
            return slot
        if slot.replace("_", "-") in d or slot in d:
            return slot
    if "122" in d or "235" in d or "gptq" in d or "qwen3-coder-next" in d or "qwennext" in d:
        return "sub_brain"
    if "doubao" in d:
        return "doubao-seed-2"
    if "coder" in d or "2.5-coder" in d or "32b" in d or "qwen3" in d:
        return "sub_brain"
    return "sub_brain"


def get_degradation_chain_for_display(failed_model_display: str) -> list[str]:
    """从失败的主调用模型名解析槽位，返回后续降级链（与 get_degradation_chain 语义对齐）。"""
    slot = model_display_to_router_slot(failed_model_display)
    try:
        idx = DEGRADATION_CHAIN.index(slot)
    except ValueError:
        return list(DEGRADATION_CHAIN)
    return DEGRADATION_CHAIN[idx + 1 :]


def circuit_is_open(router_slot: str) -> bool:
    if router_slot in _CIRCUIT_NEVER_OPEN:
        return False
    st = _load_circuit_state()
    prov = st.get("providers", {}).get(router_slot) or _default_circuit_entry()
    state = prov.get("state") or "closed"
    if state != "open":
        return False
    cool = prov.get("cooldown_until")
    if not cool:
        return True
    try:
        # ISO Z
        from datetime import datetime, timezone

        t = datetime.fromisoformat(str(cool).replace("Z", "+00:00"))
        if datetime.now(timezone.utc) >= t:
            return False
    except Exception:
        pass
    return True


def circuit_mark_half_open_expired() -> None:
    """将已过冷却的 open 转为 half_open（惰性迁移）。"""
    st = _load_circuit_state()
    provs = st.setdefault("providers", {})
    changed = False
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    for slot, ent in list(provs.items()):
        if slot in _CIRCUIT_NEVER_OPEN:
            continue
        if ent.get("state") != "open":
            continue
        cool = ent.get("cooldown_until")
        if not cool:
            continue
        try:
            t = datetime.fromisoformat(str(cool).replace("Z", "+00:00"))
        except Exception:
            continue
        if now >= t:
            ent["state"] = "half_open"
            ent["cooldown_until"] = None
            provs[slot] = ent
            changed = True
    if changed:
        _save_circuit_state(st)


def circuit_record_failure(router_slot: str) -> None:
    if router_slot in _CIRCUIT_NEVER_OPEN:
        st = _load_circuit_state()
        provs = st.setdefault("providers", {})
        ent = provs.get(router_slot) or _default_circuit_entry()
        ent["fail_streak"] = int(ent.get("fail_streak") or 0) + 1
        ent["last_fail_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        provs[router_slot] = ent
        _save_circuit_state(st)
        return

    st = _load_circuit_state()
    provs = st.setdefault("providers", {})
    ent = provs.get(router_slot) or _default_circuit_entry()
    streak = int(ent.get("fail_streak") or 0) + 1
    ent["fail_streak"] = streak
    ent["last_fail_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    state = ent.get("state") or "closed"
    if state == "half_open":
        ent["state"] = "open"
        cool = _CIRCUIT_COOLDOWN_SEC.get(router_slot, 300)
        ent["opened_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        ent["cooldown_until"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + cool))
    elif streak >= _CIRCUIT_FAIL_THRESHOLD:
        ent["state"] = "open"
        cool = _CIRCUIT_COOLDOWN_SEC.get(router_slot, 300)
        ent["opened_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        ent["cooldown_until"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + cool))
    provs[router_slot] = ent
    _save_circuit_state(st)


def circuit_record_success(router_slot: str) -> None:
    st = _load_circuit_state()
    provs = st.setdefault("providers", {})
    ent = provs.get(router_slot) or _default_circuit_entry()
    ent["state"] = "closed"
    ent["fail_streak"] = 0
    ent["opened_at"] = None
    ent["cooldown_until"] = None
    ent["last_ok_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    provs[router_slot] = ent
    _save_circuit_state(st)


def filter_degradation_chain(chain: list[str]) -> list[str]:
    """跳过断路器打开的槽位（never_open 永不被过滤）。"""
    circuit_mark_half_open_expired()
    out: list[str] = []
    for slot in chain:
        if circuit_is_open(slot):
            logger.warning("circuit open: skipping %s", slot)
            continue
        out.append(slot)
    return out


def get_adaptive_degradation_chain(task_type: str, current_model_display: str = "") -> list[str]:
    """Per-task-type 自适应降级链 → 模型槽位解析 → 断路器过滤。

    优先级：
    1. per-task-type fallback_chain（ROUTING_TABLE 或自定义路由表）
    2. 全局 DEGRADATION_CHAIN 兜底

    始终经过断路器过滤（filter_degradation_chain）。
    """
    custom = _load_custom_table()
    raw_entry = custom.get(task_type) or ROUTING_TABLE.get(task_type) or {}
    entry = _normalize_route_entry(task_type, raw_entry)

    chain = list(entry.get("fallback_chain") or DEGRADATION_CHAIN)

    if current_model_display:
        slot = model_display_to_router_slot(current_model_display)
        try:
            idx = chain.index(slot)
            chain = chain[idx + 1:]
        except ValueError:
            pass

    return filter_degradation_chain(chain)


def probe_circuits_half_open() -> dict[str, Any]:
    """守护进程：对 half_open 槽位发轻量 ping（副脑 / 32B 视槽位而定）。"""
    circuit_mark_half_open_expired()
    st = _load_circuit_state()
    provs = st.get("providers") or {}
    results: dict[str, Any] = {}
    try:
        from services.local_llm_client import call_sub_brain_sync, call_vllm_general_sync
    except Exception as e:
        return {"ok": False, "error": str(e)}

    for slot, ent in provs.items():
        if ent.get("state") != "half_open":
            continue
        if slot in _CIRCUIT_NEVER_OPEN:
            continue
        if slot == "sub_brain":
            r = call_sub_brain_sync("ping", system_prompt="Reply ok.", max_tokens=8, temperature=0.0)
        elif slot == "doubao-seed-2":
            # 云端不强制探活，半开状态由下次真实调用结果更新
            results[slot] = "skip_cloud_probe"
            continue
        else:
            r = call_vllm_general_sync("ping", system_prompt="Reply ok.", max_tokens=8, temperature=0.0)
        if r.ok:
            circuit_record_success(slot)
            results[slot] = "closed"
        else:
            results[slot] = "still_half_open"
    return {"ok": True, "results": results}


def get_circuit_state_snapshot() -> dict[str, Any]:
    """九链/面板可读。"""
    return _load_circuit_state()


def resolve_runtime_host(
    *,
    ledger_path: Path | None = None,
    session_id: str | None = None,
) -> str | None:
    """宿主身份单点解析：env `SIQQIS_HOST` > 本窗会话账本登记 > None。

    无证据即返回 None，禁止回落默认桶——否则 host 维度会把"不知道"统计成某个具体宿主。
    """
    env_host = str(os.environ.get("SIQQIS_HOST", "")).strip()
    if env_host:
        return env_host
    sid = str(session_id or os.environ.get("DWS_SESSION", "")).strip()
    if not sid:
        return None
    path = ledger_path or HOST_SESSION_LEDGER_REL
    try:
        if not path.exists():
            return None
        host: str | None = None
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            if str(row.get("env_dws") or "").strip() != sid:
                continue
            candidate = str(row.get("host") or "").strip()
            if candidate:
                host = candidate
        return host
    except OSError:
        return None


def build_model_usage_identity(entry: dict, *, ledger_path: Path | None = None) -> dict:
    """补全 session/host 归属；host 无从考证时显式 host_missing，供观测面标缺测。"""
    payload = dict(entry)
    session_id = str(
        payload.get("dws_session")
        or payload.get("session_id")
        or os.environ.get("DWS_SESSION", "")
    ).strip()
    host = str(payload.get("host") or payload.get("siqqis_core_host") or "").strip()
    if not host:
        host = resolve_runtime_host(ledger_path=ledger_path, session_id=session_id or None) or ""
    if session_id:
        payload["dws_session"] = session_id
        payload["session_id"] = session_id
    if host:
        payload["host"] = host
        payload["host_missing"] = False
    else:
        payload["host"] = None
        payload["host_missing"] = True
    return payload


def _append_model_usage_unified_entry(entry: dict) -> None:
    """唯一追加写入 `MODEL_USAGE_UNIFIED_REL` 的实现入口；其它模块禁止对该路径 append。"""
    log_path = MODEL_USAGE_UNIFIED_REL
    log_path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_model_usage_identity(entry)
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.warning("model_router log failed: %s", e)


def _infer_provider(chosen_model: str) -> str:
    model = (chosen_model or "").lower()
    if not model:
        return "unknown"
    if "doubao" in model:
        return "doubao"
    if "qwen" in model or "coder" in model or "sub_brain" in model or "32b" in model:
        return "vllm"
    if "ollama" in model:
        return "ollama"
    if "claude" in model:
        return "claude"
    if "gemini" in model:
        return "gemini"
    return chosen_model or "unknown"


def log_routing_decision(
    task_type: str,
    chosen_model: str,
    latency_ms: float = 0,
    success: bool = True,
    tokens: int = 0,
    provider: str | None = None,
    source: str | None = None,
    route: str | None = None,
    error: str | None = None,
    status: str | None = None,
    extra: dict | None = None,
):
    """记录路由决策到统一日志（供智能链面板展示）。

    extra 可含 chain_health_eligible=False：守护/潜意识等探针写入时排除在九链智能链错误率分母外。
    """
    normalized_provider = provider or _infer_provider(chosen_model)
    normalized_source = source or "model_router"
    normalized_route = route or task_type
    normalized_status = status or ("success" if success else "error")
    extra = dict(extra or {})
    layer_contract = build_task_layer_contract(
        task_type,
        chosen_model=chosen_model,
        escalated=extra.get("escalated"),
        escalation_target=str(extra.get("escalation_target", "") or ""),
        escalation_source=str(extra.get("escalation_source", "") or ""),
    )
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    entry = {
        "ts": timestamp,
        "timestamp": timestamp,
        "task_type": task_type,
        "model": chosen_model,
        "provider": normalized_provider,
        "source": normalized_source,
        "route": normalized_route,
        "latency_ms": latency_ms,
        "tokens": tokens,
        "total_tokens": tokens,
        "success": success,
        "status": normalized_status,
        "error": error,
        "routed_by": "model_router_v4",
        "default_layer": layer_contract["default_layer"],
        "actual_layer": str(extra.get("actual_layer") or layer_contract["actual_layer"]),
        "escalated": bool(extra.get("escalated")) if "escalated" in extra else layer_contract["escalated"],
        "escalation_source": str(extra.get("escalation_source") or layer_contract["escalation_source"]),
        "escalation_target": str(extra.get("escalation_target") or layer_contract["escalation_target"]),
        "high_frequency_offload": bool(
            extra.get("high_frequency_offload")
            if "high_frequency_offload" in extra
            else layer_contract["high_frequency_offload"]
        ),
        "actual_model_router": str(extra.get("actual_model_router") or layer_contract["actual_model_router"]),
        "actual_model_name": str(extra.get("actual_model_name") or layer_contract["actual_model_name"]),
        "strong_brain_semantics": str(extra.get("strong_brain_semantics") or layer_contract["strong_brain_semantics"]),
        "strong_brain_actual_call": (
            bool(extra.get("strong_brain_actual_call"))
            if "strong_brain_actual_call" in extra
            else bool(layer_contract["strong_brain_actual_call"])
        ),
        "strong_brain_actual_model": str(
            extra.get("strong_brain_actual_model") or layer_contract["strong_brain_actual_model"]
        ),
        "strong_brain_resolution": str(
            extra.get("strong_brain_resolution") or layer_contract["strong_brain_resolution"]
        ),
    }
    for _k, _v in get_model_usage_correlation().items():
        entry[_k] = _v
    if extra:
        entry.update({k: v for k, v in extra.items() if v is not None})
    _append_model_usage_unified_entry(entry)
    _refresh_moe_layer_health_artifact()
