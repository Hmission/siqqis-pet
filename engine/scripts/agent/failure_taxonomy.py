"""Failure taxonomy helpers for recurring SIQQIS_CORE execution regressions.

Normalize repeated failure narratives into a compact machine-readable taxonomy
that can drive route/planner/emotion/governance behavior.
"""

from __future__ import annotations

from collections import Counter
import re
from typing import Any, Iterable

__siqqis_core_manifest__ = {
    "dimension": "verification",
    "capabilities": [
        {
            "id": "failure_taxonomy_engine",
            "type": "module",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/failure_taxonomy.py"},
            "upstream": ["docs/workflow_studio/PLANA_V2_CHAIN_RUN_LOG.md"],
            "downstream": ["scripts/agent/governance_packet.py", "scripts/agent/continuity_contract.py"],
        }
    ],
}


_CATEGORY_RULES: dict[str, tuple[str, ...]] = {
    "contract": (
        "contract",
        "契约",
        "portmapping",
        "port mapping",
        "jsonin",
        "payloadin",
        "模态",
        "引脚",
        "wiring",
        "pin",
        "missing_payload",
        "review_missing_payload",
    ),
    "executor": (
        "executor",
        "执行器",
        "human_qc",
        "api_image",
        "node executor",
        "review_board",
        "review_task",
        "final_artifacts",
        "video_center",
        "task_split",
    ),
    "flatten": (
        "flatten",
        "resume",
        "checkpoint",
        "fanout",
        "is_exit",
        "is_entry",
        "continue_next",
        "auto_continue",
        "merge_blocking_review_resume_output",
    ),
    "scheduling": (
        "scheduling",
        "step_index",
        "step_0220",
        "anchor",
        "plan guard",
        "plan_len",
        "checkpoint 源",
        "different source",
        "错位",
    ),
    "deploy": (
        "deploy",
        "重载",
        "reload",
        "gateway",
        "网关",
        "server unhealthy",
        "service unhealthy",
        "unhealthy",
        "版本不一致",
    ),
    "browser_bridge": (
        "browser",
        "review board",
        "video center",
        "editing board",
        "frontend",
        "dom",
        "network",
        "pending-disk-tasks",
        "task not found",
        "浏览器",
        "前端",
    ),
    "observability": (
        "断链",
        "停滞",
        "漏斗",
        "审计轨迹",
        "chain_logs",
        "内核数据",
        "共性问题",
        "全面排查",
        "硅炁",
        "6d",
        "6维",
        "metrics",
        "heartbeat",
        "freshness",
    ),
}

_SPECIALIST_HINTS: dict[str, list[str]] = {
    "contract": ["qing-she-ya-tou:data_flow", "liu-yi-fei:pin_precision"],
    "executor": ["hei-xiong-jing:backend_contract", "zhuo-mu-niao:regression_hunting"],
    "flatten": ["hong-yan:plan_first", "qing-she-ya-tou:wiring_precision"],
    "scheduling": ["hong-yan:scope_lock", "nv-yao:risk_estimation"],
    "deploy": ["ye-xiao:risk_scan", "chuan-shan-jia:safe_rollout"],
    "browser_bridge": ["zhuo-mu-niao:evidence_first", "hu-mei-ren:interaction_finish"],
    "observability": ["zhuo-mu-niao:kernel_freshness", "hei-xiong-jing:telemetry_contract"],
}

_BIAS_HINTS: dict[str, list[str]] = {
    "contract": ["increase_checkpoint_density", "prefer_verified_path"],
    "executor": ["revalidate_external_output", "verification_dense"],
    "flatten": ["switch_path_not_goal", "increase_checkpoint_density"],
    "scheduling": ["scope_lock", "prefer_verified_path"],
    "deploy": ["ask_human_earlier", "safe_rollout"],
    "browser_bridge": ["evidence_first", "revalidate_external_output"],
    "observability": ["prefer_verified_path", "evidence_first"],
}


def _normalize_texts(texts: Iterable[Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for item in texts:
        raw = " ".join(str(item or "").split())
        if not raw:
            continue
        out.append((raw.lower(), raw))
    return out


def _compact_failure_evidence_text(text: str, *, max_len: int = 180) -> str:
    raw = " ".join(str(text or "").split()).strip()
    if not raw:
        return ""
    try:
        from scripts.agent.continuity_contract import build_task_context_contract

        parsed = dict((build_task_context_contract(raw) or {}).get("parsed") or {})
    except Exception:
        parsed = {}

    parts: list[str] = []
    goal = str(parsed.get("goal") or "").strip()
    if goal:
        parts.append(f"目标:{goal[:72]}")
    success = str(parsed.get("success_criteria") or "").strip()
    if success:
        parts.append(f"验收:{success[:56]}")
    non_goals = list(parsed.get("non_goals") or [])
    if non_goals:
        parts.append(f"不做:{str(non_goals[0])[:24]}")
    risks = list(parsed.get("risk") or [])
    if risks:
        parts.append(f"风险:{str(risks[0])[:24]}")
    if parts:
        return " | ".join(parts)[:max_len]
    compacted = re.sub(r"\s+", " ", raw).strip(" ,;；")
    return compacted[: max_len - 1] + "…" if len(compacted) > max_len else compacted


def classify_failure_taxonomy(texts: Iterable[Any]) -> dict[str, Any]:
    normalized = _normalize_texts(texts)
    counts: Counter[str] = Counter()
    evidence: dict[str, list[str]] = {}
    for match_text, raw_text in normalized:
        evidence_text = _compact_failure_evidence_text(raw_text)
        matched = False
        for label, rules in _CATEGORY_RULES.items():
            if any(rule in match_text for rule in rules):
                counts[label] += 1
                if evidence_text:
                    evidence.setdefault(label, []).append(evidence_text)
                matched = True
        if not matched and any(token in match_text for token in ("error", "失败", "阻塞", "warning", "warn")):
            counts["unknown"] += 1
            if evidence_text:
                evidence.setdefault("unknown", []).append(evidence_text)
    primary = counts.most_common(1)[0][0] if counts else ""
    return {
        "labels": [label for label, _count in counts.most_common()],
        "counts": dict(counts),
        "primary": primary,
        "evidence": {key: values[:3] for key, values in evidence.items()},
    }


def derive_carry_forward_bias(labels: Iterable[str], *, pressure_level: str = "") -> list[str]:
    ordered: list[str] = []
    for label in labels:
        for bias in _BIAS_HINTS.get(str(label), []):
            if bias not in ordered:
                ordered.append(bias)
    if pressure_level == "high":
        for bias in ("prefer_verified_path", "reduce_branching_factor"):
            if bias not in ordered:
                ordered.append(bias)
    return ordered[:6]


def derive_specialist_default_updates(labels: Iterable[str]) -> list[str]:
    ordered: list[str] = []
    for label in labels:
        for hint in _SPECIALIST_HINTS.get(str(label), []):
            if hint not in ordered:
                ordered.append(hint)
    return ordered[:6]
