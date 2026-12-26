"""
efficiency_tracker.py — SIQQIS_CORE 效率记分卡（EFF-02）

三维采集（成本/效率/质量）→ 瓶颈识别 → 优化建议 → JSON 输出。
零 LLM 消耗，纯文件读取 + 计算。

用法：
  python scripts/governance/efficiency_tracker.py           # 输出记分卡
  python scripts/governance/efficiency_tracker.py --detail  # 含明细

成本维数据源（LC-TOKEN-COST-01 波次 3，对齐 SIQQIS_TOKEN_COST_CHAIN_SSOT）：
  EFFICIENCY_COST_USAGE_SOURCE — unified（默认）| legacy
    unified：token/调用次数来自 data/model_usage_unified.jsonl
    legacy：与历史一致，仅读 data/model_usage.jsonl
  EFFICIENCY_COST_LEGACY_USD_SUPPLEMENT — 1（默认）| 0
    在 unified 模式下，estimated_cost_usd 仍从近窗 model_usage.jsonl 汇总（网关门写入成本字段）；
    设为 0 则美元成本仅统计 unified 行内自带字段（常为 0）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from services.model_usage_context import usage_log_entry_prompt_completion


__siqqis_core_manifest__ = {   'dimension': 'efficiency',
    'description': 'SIQQIS_CORE 效率记分卡（EFF-02）：成本/效率/质量三维采集 → 瓶颈识别 → 优化建议，零 LLM 纯文件读取计算',
    'capabilities': [   {   'id': 'efficiency_scorecard',
                            'type': 'script',
                            'tier': 'core',
                            'description': '三维采集算记分卡并识别瓶颈给优化建议；成本维对齐 SIQQIS_TOKEN_COST_CHAIN_SSOT',
                            'health_probe': {   'method': 'file_exists',
                                                'target': 'scripts/governance/efficiency_tracker.py'},
                            'upstream': [   'data/model_usage_unified.jsonl',
                                            'data/governance/thinking_quality.json'],
                            'downstream': ['data/governance/efficiency_scorecard.json'],
                            'observability_surface': {   'siqqis_panel': None,
                                                         'api_endpoint': None,
                                                         'rationale_if_none': '离线记分卡脚本 · 无独立面板 · '
                                                                              '产物 '
                                                                              'efficiency_scorecard.json '
                                                                              '供治理与复盘消费'}}]}

DATA_DIR = BASE_DIR / "data"
GOV_DIR = DATA_DIR / "governance"
SCORECARD_PATH = GOV_DIR / "efficiency_scorecard.json"
ACCEPTANCE_REPORT_PATH = GOV_DIR / "small_brain_acceptance_report.json"
UPGRADE_ALIGNMENT_REPORT_PATH = GOV_DIR / "small_brain_upgrade_alignment_report.json"
ACCEPTANCE_BASELINE_PATH = GOV_DIR / "small_brain_acceptance_anchor.json"
CHAIN_LOGS_DIR = DATA_DIR / "chain_logs"
PIPELINE_MONITOR_DIR = DATA_DIR / "pipeline_monitor"
MODEL_USAGE_LEGACY_PATH = DATA_DIR / "model_usage.jsonl"
MODEL_USAGE_UNIFIED_PATH = DATA_DIR / "model_usage_unified.jsonl"
# 历史别名：旧代码/外部脚本可能引用 MODEL_USAGE_PATH
MODEL_USAGE_PATH = MODEL_USAGE_LEGACY_PATH
MOE_LOG_PATH = DATA_DIR / "moe_execution_log.jsonl"
MATURITY_PATH = GOV_DIR / "711_maturity_scores.json"
THINKING_QUALITY_PATH = GOV_DIR / "thinking_quality.json"
ACCEPTANCE_BASELINE_CUTOFF_ENV = "SMALL_BRAIN_ACCEPTANCE_BASELINE_CUTOFF_ISO"

# 样本门槛（与 docs/platform/EFFICIENCY_SCORECARD_REBASE_AND_OPTIMIZATION_SOP.md 一致）
MOE_MIN_SAMPLES_FOR_LOCAL_RATE_PENALTY = 30
CHAIN_MIN_SAMPLES_FOR_ROUTE_BALANCE_PENALTY = 20
# chain_logs 与 model_usage 不同源：样本过少时 tokens/链、一次成功率无统计意义，避免误报
CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES = CHAIN_MIN_SAMPLES_FOR_ROUTE_BALANCE_PENALTY
EFFICIENCY_TARGET_OVERALL = 85
EFFICIENCY_TARGET_DIMENSION = 85
EFFICIENCY_RED_OVERALL = 70
EFFICIENCY_RED_DIMENSION = 60
TOKENS_PER_CHAIN_TARGET = 5000
FIRST_PASS_RATE_TARGET_PCT = 80
THINKING_QUALITY_TARGET = 75
ROUTE_BALANCE_TARGET_PCT = 40

ACCEPTANCE_TASK_BUCKETS = {
    "heartbeat_summary": "高频心跳类",
    "self_posture_snapshot": "姿态压缩类",
    "subconscious_pack_draft": "潜意识摘要类",
    "local_code_risk_hint": "局部代码预判类",
    "recovery_suggestion_draft": "恢复建议类",
    "daily_or_stage_retro": "阶段复盘类",
}

_BUCKET_TASK_TYPES: Dict[str, List[str]] = {}
for _task_type, _bucket in ACCEPTANCE_TASK_BUCKETS.items():
    _BUCKET_TASK_TYPES.setdefault(_bucket, []).append(_task_type)

UPGRADE_DIMENSION_DIMENSIONS = (
    ("双脑协同", "dual_brain", "个体层/组织层", "簇"),
    ("记忆总线", "memory_bus", "社会层", "链"),
    ("治理", "governance", "组织层/文明层", "锚"),
    ("效率", "efficiency", "组织层", "面"),
    ("决策", "decision", "个体层", "策"),
    ("自编程", "self_programming", "文明层", "态"),
    ("恢复", "recovery", "个体层/组织层", "态"),
)


def _eff_cost_usage_source() -> str:
    v = (os.environ.get("EFFICIENCY_COST_USAGE_SOURCE") or "unified").strip().lower()
    return v if v in ("unified", "legacy") else "unified"


def _eff_legacy_usd_supplement() -> bool:
    v = (os.environ.get("EFFICIENCY_COST_LEGACY_USD_SUPPLEMENT") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")


def _moe_fallback_breakdown(entries: List[dict]) -> Dict[str, Any]:
    """近窗内触发强读兜底（opus_intervened）的条数，按 moe_failure_kind 聚合。"""
    rows = [e for e in entries if e.get("opus_intervened")]
    if not rows:
        return {"fallback_total": 0, "by_kind": {}, "legacy_unlabeled": 0}
    by_kind: Dict[str, int] = {}
    legacy = 0
    for e in rows:
        if not e.get("moe_failure_kind"):
            legacy += 1
            k = "legacy_unlabeled"
        else:
            k = str(e.get("moe_failure_kind"))
        by_kind[k] = by_kind.get(k, 0) + 1
    return {"fallback_total": len(rows), "by_kind": by_kind, "legacy_unlabeled": legacy}


def _read_jsonl_recent(path: Path, days: int = 7) -> List[dict]:
    if not path.exists():
        return []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    entries = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                e = json.loads(line)
                ts = e.get("ts") or e.get("timestamp") or ""
                if ts >= cutoff:
                    entries.append(e)
            except json.JSONDecodeError:
                continue
    except OSError:
        pass
    return entries


def _read_jsonl_all(path: Path) -> List[dict]:
    if not path.exists():
        return []
    entries = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError:
        pass
    return entries


def _chain_usage_correlation(usage: List[dict], chains: List[dict]) -> Dict[str, Any]:
    """Match model usage rows to chain logs before using tokens-per-chain as a penalty metric."""
    if not usage:
        return {
            "status": "no_usage",
            "matched_usage": [],
            "matched_tokens": 0,
            "matched_usage_rows": 0,
            "total_usage_rows": 0,
            "total_usage_tokens": 0,
        }
    total_tokens = sum(sum(usage_log_entry_prompt_completion(e)) for e in usage)
    if not chains:
        return {
            "status": "no_chain_samples",
            "matched_usage": usage,
            "matched_tokens": total_tokens,
            "matched_usage_rows": len(usage),
            "total_usage_rows": len(usage),
            "total_usage_tokens": total_tokens,
        }

    trace_ids = {str(e.get("trace_id") or "").strip() for e in chains if e.get("trace_id")}
    activation_ids = {str(e.get("activation_id") or "").strip() for e in chains if e.get("activation_id")}
    session_ids = {str(e.get("session_id") or "").strip() for e in chains if e.get("session_id")}

    matched: List[dict] = []
    for e in usage:
        if (
            (e.get("trace_id") and str(e.get("trace_id")).strip() in trace_ids)
            or (e.get("activation_id") and str(e.get("activation_id")).strip() in activation_ids)
            or (e.get("dws_session") and str(e.get("dws_session")).strip() in session_ids)
            or (e.get("session_id") and str(e.get("session_id")).strip() in session_ids)
        ):
            matched.append(e)

    matched_tokens = sum(sum(usage_log_entry_prompt_completion(e)) for e in matched)
    return {
        "status": "matched" if matched else "unmatched",
        "matched_usage": matched,
        "matched_tokens": matched_tokens,
        "matched_usage_rows": len(matched),
        "total_usage_rows": len(usage),
        "total_usage_tokens": total_tokens,
    }


def _load_json_dict(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, json.JSONDecodeError):
        return {}
    return {}


def _write_json_dict(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _task_bucket(task_type: str) -> str:
    return ACCEPTANCE_TASK_BUCKETS.get(str(task_type or "").strip(), "")


def _sample_metrics(entries: List[dict]) -> Dict[str, Any]:
    if not entries:
        return {
            "sample_count": 0,
            "small_brain_hit_rate_pct": None,
            "subbrain_hit_rate_pct": None,
            "strong_brain_fallback_rate_pct": None,
            "avg_latency_ms": None,
            "avg_cost_usd": None,
            "structured_success_rate_pct": None,
            "failure_upgrade_rate_pct": None,
            "task_bucket_coverage": {},
            "missing_buckets": sorted(set(ACCEPTANCE_TASK_BUCKETS.values())),
        }

    total = len(entries)
    bucket_coverage: Dict[str, int] = {}
    small_brain_hits = 0
    subbrain_hits = 0
    strong_fallbacks = 0
    structured_ok = 0
    failures_upgraded = 0
    latencies: List[float] = []
    costs: List[float] = []
    for entry in entries:
        bucket = _task_bucket(str(entry.get("task_type", "") or ""))
        if bucket:
            bucket_coverage[bucket] = bucket_coverage.get(bucket, 0) + 1
        actual_layer = str(entry.get("actual_layer", "") or "")
        if actual_layer.startswith("cerebellum_"):
            small_brain_hits += 1
        if actual_layer == "subbrain_coach":
            subbrain_hits += 1
        if (
            actual_layer == "strong_brain_final"
            or str(entry.get("escalation_target", "") or "") == "strong_brain_final"
        ):
            strong_fallbacks += 1
        if entry.get("success") is True:
            structured_ok += 1
        if bool(entry.get("escalated")):
            failures_upgraded += 1
        latency = entry.get("latency_ms")
        if latency is not None:
            try:
                latencies.append(float(latency))
            except (TypeError, ValueError):
                pass
        cost = entry.get("estimated_cost_usd")
        if cost is not None:
            try:
                costs.append(float(cost))
            except (TypeError, ValueError):
                pass
    missing = sorted(set(ACCEPTANCE_TASK_BUCKETS.values()) - set(bucket_coverage.keys()))
    return {
        "sample_count": total,
        "small_brain_hit_rate_pct": round(small_brain_hits * 100 / total, 1),
        "subbrain_hit_rate_pct": round(subbrain_hits * 100 / total, 1),
        "strong_brain_fallback_rate_pct": round(strong_fallbacks * 100 / total, 1),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
        "avg_cost_usd": round(sum(costs) / len(costs), 6) if costs else None,
        "structured_success_rate_pct": round(structured_ok * 100 / total, 1),
        "failure_upgrade_rate_pct": round(failures_upgraded * 100 / total, 1),
        "task_bucket_coverage": bucket_coverage,
        "missing_buckets": missing,
    }


def _select_acceptance_window(entries: List[dict], sample_size: int) -> tuple[List[dict], List[dict]]:
    if sample_size <= 0 or not entries:
        return [], list(entries)

    selected_indices: set[int] = set()
    selected: List[dict] = []
    missing_buckets = set(ACCEPTANCE_TASK_BUCKETS.values())

    # Coverage first: reserve the newest sample for each required bucket if available.
    for idx, entry in enumerate(entries):
        bucket = _task_bucket(str(entry.get("task_type", "") or ""))
        if not bucket or bucket not in missing_buckets:
            continue
        selected_indices.add(idx)
        selected.append(entry)
        missing_buckets.remove(bucket)
        if len(selected) >= sample_size or not missing_buckets:
            break

    # Then fill the remaining slots with the newest untouched samples.
    if len(selected) < sample_size:
        for idx, entry in enumerate(entries):
            if idx in selected_indices:
                continue
            selected_indices.add(idx)
            selected.append(entry)
            if len(selected) >= sample_size:
                break

    remaining = [entry for idx, entry in enumerate(entries) if idx not in selected_indices]
    return selected, remaining


def load_small_brain_acceptance_anchor() -> Dict[str, Any]:
    payload = _load_json_dict(ACCEPTANCE_BASELINE_PATH)
    if not isinstance(payload, dict):
        return {}
    cutoff_iso = str(payload.get("baseline_cutoff_iso", "") or "").strip()
    if not cutoff_iso:
        return {}
    return {
        "baseline_cutoff_iso": cutoff_iso,
        "marked_at": str(payload.get("marked_at", "") or ""),
        "source": str(payload.get("source", "") or "governance_file"),
        "note": str(payload.get("note", "") or ""),
    }


def write_small_brain_acceptance_anchor(
    *, baseline_cutoff_iso: str, note: str = "", source: str = "manual"
) -> Dict[str, Any]:
    cutoff_iso = str(baseline_cutoff_iso or "").strip()
    if not cutoff_iso:
        raise ValueError("baseline_cutoff_iso is required")
    payload = {
        "baseline_cutoff_iso": cutoff_iso,
        "marked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": str(source or "manual"),
        "note": str(note or "").strip(),
    }
    _write_json_dict(ACCEPTANCE_BASELINE_PATH, payload)
    return payload


def _resolve_acceptance_baseline_cutoff(baseline_cutoff_iso: str | None = None) -> tuple[str, str, Dict[str, Any]]:
    explicit = str(baseline_cutoff_iso or "").strip()
    if explicit:
        return explicit, "cli", {}
    anchor = load_small_brain_acceptance_anchor()
    if anchor.get("baseline_cutoff_iso"):
        return str(anchor["baseline_cutoff_iso"]), "governance_file", anchor
    env_value = str(os.environ.get(ACCEPTANCE_BASELINE_CUTOFF_ENV) or "").strip()
    if env_value:
        return env_value, "env", {}
    return "", "none", {}


def _build_acceptance_collection_plan(
    *,
    eligible_total: int,
    sample_size: int,
    before_metrics: Dict[str, Any],
    after_metrics: Dict[str, Any],
) -> Dict[str, Any]:
    remaining_after_samples = max(sample_size - int(after_metrics.get("sample_count") or 0), 0)
    remaining_before_samples = max(sample_size - int(before_metrics.get("sample_count") or 0), 0)
    total_target = sample_size * 2
    remaining_total_samples = max(total_target - eligible_total, 0)
    task_targets: List[Dict[str, Any]] = []
    for window_name, metrics in (("after", after_metrics), ("before", before_metrics)):
        for bucket in list(metrics.get("missing_buckets") or []):
            task_targets.append(
                {
                    "window": window_name,
                    "bucket": bucket,
                    "task_types": list(_BUCKET_TASK_TYPES.get(bucket) or []),
                    "required_min_samples": 1,
                }
            )
    return {
        "target_total_samples": total_target,
        "remaining_total_samples": remaining_total_samples,
        "remaining_after_samples": remaining_after_samples,
        "remaining_before_samples": remaining_before_samples,
        "after_missing_buckets": list(after_metrics.get("missing_buckets") or []),
        "before_missing_buckets": list(before_metrics.get("missing_buckets") or []),
        "task_targets": task_targets,
    }


def build_small_brain_acceptance_report(
    sample_size: int = 20, baseline_cutoff_iso: str | None = None
) -> Dict[str, Any]:
    usage = _read_jsonl_all(MODEL_USAGE_UNIFIED_PATH)
    eligible = [e for e in usage if _task_bucket(str(e.get("task_type", "") or ""))]
    eligible.sort(key=lambda e: str(e.get("ts") or e.get("timestamp") or ""), reverse=True)
    cutoff_iso, baseline_source, baseline_anchor = _resolve_acceptance_baseline_cutoff(baseline_cutoff_iso)
    comparison_mode = "rolling_recent"
    baseline_ready = False
    if cutoff_iso:
        comparison_mode = "anchored_cutoff"
        after_candidates = [e for e in eligible if str(e.get("ts") or e.get("timestamp") or "") >= cutoff_iso]
        before_candidates = [e for e in eligible if str(e.get("ts") or e.get("timestamp") or "") < cutoff_iso]
        baseline_ready = bool(after_candidates) and bool(before_candidates)
        after_window, _unused_after = _select_acceptance_window(after_candidates, sample_size)
        before_window, _unused_before = _select_acceptance_window(before_candidates, sample_size)
    else:
        after_window, remaining = _select_acceptance_window(eligible, sample_size)
        before_window, _unused_remaining = _select_acceptance_window(remaining, sample_size)
    after_metrics = _sample_metrics(after_window)
    before_metrics = _sample_metrics(before_window)
    sample_ready = len(after_window) >= sample_size and len(before_window) >= sample_size
    coverage_ready = not after_metrics["missing_buckets"]
    verdict = "pass"
    reasons: List[str] = []
    if comparison_mode != "anchored_cutoff":
        verdict = "needs_baseline_anchor"
        reasons.append("缺少升级前/后分界锚点，当前仅是滚动窗口对比")
    elif not baseline_ready:
        verdict = "needs_more_samples"
        reasons.append("baseline cutoff 两侧样本不足，无法形成升级前/后对比")
    if verdict == "pass" and not sample_ready:
        verdict = "needs_more_samples"
        reasons.append("after/before 样本不足 20")
    if verdict == "pass" and sample_ready and not coverage_ready:
        verdict = "needs_more_samples"
        reasons.append("after window 未覆盖全部 6 类任务")
    if verdict == "pass" and sample_ready:
        if (
            before_metrics["small_brain_hit_rate_pct"] is not None
            and after_metrics["small_brain_hit_rate_pct"] is not None
        ):
            if after_metrics["small_brain_hit_rate_pct"] < before_metrics["small_brain_hit_rate_pct"]:
                verdict = "partial"
                reasons.append("小脑命中率未高于升级前")
        if (
            before_metrics["strong_brain_fallback_rate_pct"] is not None
            and after_metrics["strong_brain_fallback_rate_pct"] is not None
        ):
            if after_metrics["strong_brain_fallback_rate_pct"] > before_metrics["strong_brain_fallback_rate_pct"]:
                verdict = "partial"
                reasons.append("强模型兜底率未下降")
        if (
            before_metrics["structured_success_rate_pct"] is not None
            and after_metrics["structured_success_rate_pct"] is not None
        ):
            if after_metrics["structured_success_rate_pct"] < before_metrics["structured_success_rate_pct"]:
                verdict = "partial"
                reasons.append("结构化成功率下降")
    deltas = {}
    for key in (
        "small_brain_hit_rate_pct",
        "subbrain_hit_rate_pct",
        "strong_brain_fallback_rate_pct",
        "avg_latency_ms",
        "avg_cost_usd",
        "structured_success_rate_pct",
        "failure_upgrade_rate_pct",
    ):
        before_value = before_metrics.get(key)
        after_value = after_metrics.get(key)
        if before_value is None or after_value is None:
            deltas[key] = None
        else:
            deltas[key] = round(after_value - before_value, 3)
    collection_plan = _build_acceptance_collection_plan(
        eligible_total=len(eligible),
        sample_size=sample_size,
        before_metrics=before_metrics,
        after_metrics=after_metrics,
    )
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "sample_size_target": sample_size,
        "eligible_total": len(eligible),
        "comparison_mode": comparison_mode,
        "baseline_cutoff_iso": cutoff_iso or None,
        "baseline_cutoff_source": baseline_source,
        "baseline_anchor": baseline_anchor or {},
        "baseline_ready": baseline_ready,
        "sample_ready": sample_ready,
        "coverage_ready": coverage_ready,
        "verdict": verdict,
        "reasons": reasons,
        "required_buckets": list(ACCEPTANCE_TASK_BUCKETS.values()),
        "before_window": before_metrics,
        "after_window": after_metrics,
        "delta": deltas,
        "collection_plan": collection_plan,
        "questions": {
            "small_brain_hit_rate_up": (
                deltas.get("small_brain_hit_rate_pct")
                if comparison_mode == "anchored_cutoff" and baseline_ready
                else None
            ),
            "strong_brain_fallback_down": (
                None
                if comparison_mode != "anchored_cutoff" or not baseline_ready
                else (
                    None
                    if deltas.get("strong_brain_fallback_rate_pct") is None
                    else deltas["strong_brain_fallback_rate_pct"] <= 0
                )
            ),
            "continuous_mind_more_stable": (
                None
                if comparison_mode != "anchored_cutoff" or not baseline_ready
                else (
                    None
                    if deltas.get("structured_success_rate_pct") is None
                    else deltas["structured_success_rate_pct"] >= 0
                )
            ),
        },
    }
    _write_json_dict(ACCEPTANCE_REPORT_PATH, report)
    return report


def build_small_brain_upgrade_alignment_report(
    acceptance_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    acceptance_report = dict(acceptance_report or build_small_brain_acceptance_report())
    skill_tree = _load_json_dict(DATA_DIR / "governance" / "skill_tree_scores.json")
    capability_manifest = _load_json_dict(BASE_DIR / "config" / "capability_manifest.json")
    score_by_name = {
        str(item.get("dimension") or ""): float(item.get("score") or 0.0)
        for item in list(skill_tree.get("dimensions") or [])
        if isinstance(item, dict)
    }
    manifest_dims = dict(capability_manifest.get("dimensions") or {})
    upgraded_dimensions: List[Dict[str, Any]] = []
    evidence_gap_dimensions: List[Dict[str, Any]] = []
    for display_name, manifest_key, life_layer, six_d in UPGRADE_DIMENSION_DIMENSIONS:
        manifest_dim = dict(manifest_dims.get(manifest_key) or {})
        manifest_score = dict(manifest_dim.get("score") or {})
        total_score = manifest_score.get("total")
        score_value = score_by_name.get(display_name, total_score)
        row = {
            "dimension": display_name,
            "manifest_key": manifest_key,
            "score": score_value,
            "life_layer": life_layer,
            "six_d": six_d,
        }
        if score_value is not None and float(score_value) >= 3.8:
            upgraded_dimensions.append(row)
        else:
            evidence_gap_dimensions.append(row)
    if acceptance_report.get("verdict") != "pass":
        evidence_gap_dimensions.append(
            {
                "dimension": "双脑协同验收",
                "manifest_key": "dual_brain_acceptance",
                "score": acceptance_report.get("verdict"),
                "life_layer": "组织层/社会层",
                "six_d": "态",
            }
        )
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "acceptance_verdict": acceptance_report.get("verdict"),
        "acceptance_sample_ready": acceptance_report.get("sample_ready"),
        "acceptance_coverage_ready": acceptance_report.get("coverage_ready"),
        "twelve_d": {
            "upgraded_dimensions": upgraded_dimensions,
            "evidence_gap_dimensions": evidence_gap_dimensions,
        },
        "six_d": {
            "chain": {
                "status": "aligned",
                "summary": "沿既有 model_router -> subconscious_loader -> governance_packet -> efficiency_tracker 主链推进",
            },
            "cluster": {"status": "aligned", "summary": "小脑高频簇、副脑教练簇、强裁决语义簇已进入统一层级合同"},
            "surface": {"status": "aligned", "summary": "gate/route/status/health 默认面已暴露 execution_focus"},
            "anchor": {"status": "focused", "summary": "当前唯一锚点是 small_brain_acceptance 与默认观测面"},
            "state": {"status": acceptance_report.get("verdict"), "summary": "若样本不足则仍处于升级已落地但未放行态"},
            "strategy": {"status": "next", "summary": "先补齐 20 样本 6 类覆盖，再据 before/after 决定是否放行"},
        },
        "five_life_layers": {
            "individual": ["scripts/agent/subconscious_loader.py", "scripts/agent/governance_packet.py"],
            "organization": [
                "scripts/agent/agent_router_collab_support.py",
                "services/confidence_gate.py",
                "services/local_llm_client.py",
            ],
            "society": ["scripts/governance/efficiency_tracker.py", "data/model_usage_unified.jsonl"],
            "civilization": [
                "docs/platform/SIQQIS_LIFEFORM_DEEP_RETRO.md",
                "docs/platform/SIQQIS_LIFEFORM_UPGRADE_BACKLOG.md",
            ],
            "aggregate": ["scripts/agent/agent_router.py", "data/governance/efficiency_scorecard.json"],
        },
        "acceptance_collection_plan": acceptance_report.get("collection_plan") or {},
    }
    UPGRADE_ALIGNMENT_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    _write_json_dict(UPGRADE_ALIGNMENT_REPORT_PATH, report)
    return report


def _layer_metrics(entries: List[dict]) -> Dict[str, Any]:
    scored = [e for e in entries if e.get("default_layer") or e.get("actual_layer")]
    if not scored:
        return {
            "layer_samples_7d": 0,
            "small_brain_hit_rate_pct": None,
            "subbrain_hit_rate_pct": None,
            "strong_brain_fallback_rate_pct": None,
            "structured_success_rate_pct": None,
            "escalation_reason_distribution": {},
        }

    small_brain_hits = sum(1 for e in scored if str(e.get("actual_layer") or "").startswith("cerebellum_"))
    subbrain_hits = sum(1 for e in scored if str(e.get("actual_layer") or "") == "subbrain_coach")
    strong_fallbacks = sum(
        1
        for e in scored
        if str(e.get("escalation_target") or "") == "strong_brain_final"
        or str(e.get("actual_layer") or "") == "strong_brain_final"
    )
    structured_success = sum(1 for e in scored if e.get("success") is True)
    reason_dist: Dict[str, int] = {}
    for e in scored:
        reason = str(e.get("escalation_reason") or e.get("error_kind") or e.get("error") or "").strip()
        if not reason:
            continue
        reason_dist[reason] = reason_dist.get(reason, 0) + 1
    total = len(scored)
    return {
        "layer_samples_7d": total,
        "small_brain_hit_rate_pct": round(small_brain_hits * 100 / total, 1),
        "subbrain_hit_rate_pct": round(subbrain_hits * 100 / total, 1),
        "strong_brain_fallback_rate_pct": round(strong_fallbacks * 100 / total, 1),
        "structured_success_rate_pct": round(structured_success * 100 / total, 1),
        "escalation_reason_distribution": reason_dist,
    }


def collect_cost_metrics() -> Dict[str, Any]:
    """成本维度（权重 40%）"""
    src = _eff_cost_usage_source()
    if src == "legacy":
        usage = _read_jsonl_recent(MODEL_USAGE_LEGACY_PATH)
        usage_token_source = "legacy"
        usage_cost_usd_source = "legacy"
    else:
        usage = _read_jsonl_recent(MODEL_USAGE_UNIFIED_PATH)
        usage_token_source = "unified"

    moe = _read_jsonl_recent(MOE_LOG_PATH)

    total_prompt = sum(usage_log_entry_prompt_completion(e)[0] for e in usage)
    total_completion = sum(usage_log_entry_prompt_completion(e)[1] for e in usage)
    total_cost = sum(float(e.get("estimated_cost_usd") or 0) for e in usage)
    usage_cost_usd_source = usage_token_source

    if src == "unified" and _eff_legacy_usd_supplement():
        legacy_rows = _read_jsonl_recent(MODEL_USAGE_LEGACY_PATH)
        total_cost = sum(float(e.get("estimated_cost_usd") or 0) for e in legacy_rows)
        usage_cost_usd_source = "legacy_supplement"

    call_count = len(usage) or 1

    moe_n = len(moe)
    local_success = sum(1 for e in moe if not e.get("opus_intervened"))
    opus_saved = sum(e.get("opus_tokens_saved", 0) for e in moe)

    chains = _load_chain_logs()
    n_chain_entries = len(chains)
    chain_count = n_chain_entries or 1
    token_chain_corr = _chain_usage_correlation(usage, chains)
    correlated_usage_tokens = int(token_chain_corr.get("matched_tokens") or 0)
    can_score_tokens_per_chain = n_chain_entries < CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES or token_chain_corr.get(
        "status"
    ) in ("matched", "no_chain_samples")
    tokens_per_chain = correlated_usage_tokens / chain_count if can_score_tokens_per_chain else None
    observed_unmatched_tokens_per_chain = (total_prompt + total_completion) / chain_count

    funnel_savings = 0.8  # baseline from experiments

    if moe_n > 0:
        local_success_rate = local_success / moe_n
    else:
        local_success_rate = 1.0

    cost_score = 100
    apply_tokens_per_chain_penalty = (
        n_chain_entries >= CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES and token_chain_corr.get("status") == "matched"
    )
    if apply_tokens_per_chain_penalty and tokens_per_chain is not None and tokens_per_chain > 5000:
        cost_score -= min(30, (tokens_per_chain - 5000) / 500)
    apply_moe_penalty = moe_n >= MOE_MIN_SAMPLES_FOR_LOCAL_RATE_PENALTY
    if apply_moe_penalty and local_success_rate < 0.9:
        cost_score -= min(30, (0.9 - local_success_rate) * 100)
    cost_score = max(0, min(100, cost_score))
    layer_metrics = _layer_metrics(usage)

    return {
        "score": round(cost_score, 1),
        "tokens_per_chain": round(tokens_per_chain) if tokens_per_chain is not None else None,
        "tokens_per_chain_observed_unmatched": round(observed_unmatched_tokens_per_chain),
        "token_chain_correlation_status": token_chain_corr.get("status"),
        "token_chain_matched_usage_rows": token_chain_corr.get("matched_usage_rows"),
        "token_chain_total_usage_rows": token_chain_corr.get("total_usage_rows"),
        "token_chain_matched_tokens": token_chain_corr.get("matched_tokens"),
        "token_chain_total_tokens": token_chain_corr.get("total_usage_tokens"),
        "funnel_savings_pct": round(funnel_savings * 100, 1),
        "local_success_rate": round(local_success_rate * 100, 1) if moe_n > 0 else None,
        "opus_tokens_saved_7d": opus_saved,
        "total_cost_usd_7d": round(total_cost, 4),
        "total_calls_7d": len(usage),
        "total_chains_7d": n_chain_entries,
        "usage_token_source": usage_token_source,
        "usage_cost_usd_source": usage_cost_usd_source,
        "moe_calls_7d": moe_n,
        "moe_local_rate_penalty_applied": apply_moe_penalty,
        "moe_min_samples_for_local_rate_penalty": MOE_MIN_SAMPLES_FOR_LOCAL_RATE_PENALTY,
        "moe_fallback_breakdown": _moe_fallback_breakdown(moe),
        "tokens_per_chain_penalty_applied": apply_tokens_per_chain_penalty,
        "chain_min_samples_for_tokens_metric": CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES,
        **layer_metrics,
    }


def collect_speed_metrics() -> Dict[str, Any]:
    """效率维度（权重 35%）"""
    chains = _load_chain_logs()
    durations = [c.get("duration_s", 0) for c in chains if c.get("duration_s")]
    avg_duration = sum(durations) / len(durations) if durations else 0

    debug_chains = [c for c in chains if c.get("agent_id") == "zhuo-mu-niao"]
    debug_durations = [c.get("duration_s", 0) for c in debug_chains if c.get("duration_s")]
    avg_debug = sum(debug_durations) / len(debug_durations) if debug_durations else 0

    gov_chains = [c for c in chains if c.get("agent_id") in ("xie-zhi", "lao-gui") and c.get("source") == "governance"]
    gov_time = sum(c.get("duration_s", 0) for c in gov_chains)
    total_time = sum(durations) or 1
    gov_overhead = gov_time / total_time

    agent_counts: Dict[str, int] = {}
    for c in chains:
        aid = c.get("agent_id", "unknown")
        agent_counts[aid] = agent_counts.get(aid, 0) + 1
    total_routes = sum(agent_counts.values()) or 1
    max_share = max(agent_counts.values()) / total_routes if agent_counts else 0

    speed_score = 100
    chain_n = len(chains)
    if avg_duration > 300:
        speed_score -= min(30, (avg_duration - 300) / 60)
    if gov_overhead > 0.2:
        speed_score -= min(30, (gov_overhead - 0.2) * 100)
    apply_route_balance_penalty = chain_n >= CHAIN_MIN_SAMPLES_FOR_ROUTE_BALANCE_PENALTY
    if apply_route_balance_penalty and max_share > 0.4:
        speed_score -= min(20, (max_share - 0.4) * 100)
    speed_score = max(0, min(100, speed_score))

    return {
        "score": round(speed_score, 1),
        "chain_avg_seconds": round(avg_duration, 1),
        "debug_avg_seconds": round(avg_debug, 1),
        "governance_overhead_pct": round(gov_overhead * 100, 1),
        "route_balance_max_share": round(max_share * 100, 1),
        "total_chains_7d": chain_n,
        "route_balance_penalty_applied": apply_route_balance_penalty,
        "chain_min_samples_for_route_balance_penalty": CHAIN_MIN_SAMPLES_FOR_ROUTE_BALANCE_PENALTY,
    }


def collect_quality_metrics() -> Dict[str, Any]:
    """质量维度（权重 25%）"""
    chains = _load_chain_logs()
    total = len(chains)
    apply_first_pass_penalty = total >= CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES
    if total == 0 or not apply_first_pass_penalty:
        first_pass_rate = None
    else:
        success = sum(1 for c in chains if c.get("status") == "success")
        first_pass_rate = success / total

    try:
        maturity = json.loads(MATURITY_PATH.read_text(encoding="utf-8"))
        avg_711 = maturity.get("average_percentage") or maturity.get("summary", {}).get("average_percentage", 68.5)
    except (OSError, json.JSONDecodeError):
        avg_711 = 68.5

    try:
        tq = json.loads(THINKING_QUALITY_PATH.read_text(encoding="utf-8"))
        tq_scores = [e.get("overall_score", 70) for e in (tq if isinstance(tq, list) else tq.get("audits", []))[-10:]]
        avg_thinking = sum(tq_scores) / len(tq_scores) if tq_scores else 70
    except (OSError, json.JSONDecodeError):
        avg_thinking = 70

    quality_score = 100
    if apply_first_pass_penalty and first_pass_rate is not None and first_pass_rate < 0.8:
        quality_score -= min(40, (0.8 - first_pass_rate) * 200)
    if avg_711 < 70:
        quality_score -= min(30, (70 - avg_711))
    quality_score = max(0, min(100, quality_score))

    return {
        "score": round(quality_score, 1),
        "first_pass_rate_pct": round(first_pass_rate * 100, 1) if first_pass_rate is not None else None,
        "total_chains_7d": total,
        "pitfall_recurrence": 0,
        "avg_711_maturity": round(avg_711, 1),
        "avg_thinking_quality": round(avg_thinking, 1),
        "first_pass_rate_penalty_applied": apply_first_pass_penalty,
        "chain_min_samples_for_first_pass": CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES,
    }


def determine_health_band(overall: float, cost: dict, speed: dict, quality: dict) -> str:
    """Classify scorecard pressure without conflating yellow governance debt with service failure."""
    dimension_scores = [float(cost["score"]), float(speed["score"]), float(quality["score"])]
    if overall < EFFICIENCY_RED_OVERALL or min(dimension_scores) < EFFICIENCY_RED_DIMENSION:
        return "red"
    if overall < EFFICIENCY_TARGET_OVERALL or min(dimension_scores) < 80:
        return "yellow"
    return "green"


def _plan_item(
    *,
    item_id: str,
    priority: str,
    title: str,
    reason: str,
    metric: str,
    current: Any,
    target: Any,
    owner: str,
    evidence: List[str],
    commands: List[str],
) -> Dict[str, Any]:
    return {
        "id": item_id,
        "priority": priority,
        "title": title,
        "reason": reason,
        "metric": metric,
        "current": current,
        "target": target,
        "owner": owner,
        "evidence": evidence,
        "commands": commands,
    }


def _build_adoption_queue(plan: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    queue: List[Dict[str, Any]] = []
    for idx, item in enumerate(plan, start=1):
        item_id = str(item.get("id") or f"plan_{idx}")
        owner = str(item.get("owner") or "self-heal-medic")
        priority = str(item.get("priority") or f"P{idx - 1}")
        title = str(item.get("title") or item_id)
        metric = str(item.get("metric") or "")
        queue.append(
            {
                "id": item_id,
                "label": title,
                "priority": priority,
                "owner": owner,
                "status": "ready",
                "why": str(item.get("reason") or ""),
                "metric": metric,
                "current": item.get("current"),
                "target": item.get("target"),
                "adopt_command": (
                    f"python scripts/agent/agent_router.py route --agent {owner} "
                    f'--context "adopt_efficiency_plan:{item_id}"'
                ),
            }
        )
    return queue


def build_self_heal_contract(overall: float, cost: dict, speed: dict, quality: dict, bottleneck: str) -> Dict[str, Any]:
    """Build the executable yellow-band contract consumed by dashboard/API callers."""
    band = determine_health_band(overall, cost, speed, quality)
    mode = {
        "green": "observe",
        "yellow": "light_governance",
        "red": "specialist_recovery",
    }[band]
    plan: List[Dict[str, Any]] = []

    tokens_per_chain = int(cost.get("tokens_per_chain") or 0)
    if cost.get("token_chain_correlation_status") == "unmatched" and int(
        cost.get("chain_min_samples_for_tokens_metric") or 0
    ) <= int(cost.get("total_chains_7d") or 0):
        plan.append(
            _plan_item(
                item_id="repair_token_chain_correlation",
                priority="P0",
                title="修复 token 与链路日志关联",
                reason="成本维 token 分子与 chain_logs 分母无法关联，先修观测口径，避免误把数据错配当上下文膨胀。",
                metric="cost.token_chain_correlation_status",
                current=cost.get("token_chain_correlation_status"),
                target="matched",
                owner="self-heal-medic",
                evidence=[
                    f"usage_rows={cost.get('token_chain_total_usage_rows')}",
                    f"matched_usage_rows={cost.get('token_chain_matched_usage_rows')}",
                    f"observed_unmatched_tokens_per_chain={cost.get('tokens_per_chain_observed_unmatched')}",
                ],
                commands=[
                    "python scripts/governance/efficiency_tracker.py --detail",
                ],
            )
        )
    elif cost.get("tokens_per_chain_penalty_applied") and tokens_per_chain > TOKENS_PER_CHAIN_TARGET:
        plan.append(
            _plan_item(
                item_id="reduce_token_per_chain",
                priority="P0",
                title="压缩每链路 token 负载",
                reason="成本维当前主扣分来自链路 token 过重，应先查漏斗加载和上下文注入。",
                metric="cost.tokens_per_chain",
                current=tokens_per_chain,
                target=TOKENS_PER_CHAIN_TARGET,
                owner="self-heal-medic",
                evidence=[
                    f"bottleneck={bottleneck}",
                    f"chain_samples={cost.get('chain_min_samples_for_tokens_metric')}+",
                ],
                commands=[
                    "python scripts/governance/efficiency_tracker.py --detail",
                    "python scripts/experiments/dformat_token_efficiency.py --json --top 20",
                ],
            )
        )

    first_pass = quality.get("first_pass_rate_pct")
    if (
        quality.get("first_pass_rate_penalty_applied")
        and first_pass is not None
        and first_pass < FIRST_PASS_RATE_TARGET_PCT
    ):
        plan.append(
            _plan_item(
                item_id="raise_first_pass_rate",
                priority="P1",
                title="提升链路一次通过率",
                reason="质量维黄灯来自成功链路占比不足，优先补侦察与验证门而不是扩大重试。",
                metric="quality.first_pass_rate_pct",
                current=first_pass,
                target=FIRST_PASS_RATE_TARGET_PCT,
                owner="zhuo-mu-niao",
                evidence=[f"total_chains_7d={quality.get('total_chains_7d')}", "status=success ratio below target"],
                commands=[
                    "python scripts/agent/cognitive_map.py --brief",
                    "python scripts/search/project_search.py --pitfall governance",
                ],
            )
        )

    avg_thinking = quality.get("avg_thinking_quality")
    if avg_thinking is not None and float(avg_thinking) < THINKING_QUALITY_TARGET:
        plan.append(
            _plan_item(
                item_id="raise_thinking_quality",
                priority="P2",
                title="复核思维质量弱项",
                reason="平均思维质量低于黄灯健康线，需要把低分维度转成可执行纠偏。",
                metric="quality.avg_thinking_quality",
                current=avg_thinking,
                target=THINKING_QUALITY_TARGET,
                owner="di-ting",
                evidence=["data/governance/thinking_quality.json", "recent quality audits"],
                commands=[
                    "python -c \"import json; d=json.load(open('data/governance/thinking_quality.json', encoding='utf-8')); print(json.dumps(d.get('dimension_avgs', {}), ensure_ascii=False, indent=2))\"",
                ],
            )
        )

    route_share = speed.get("route_balance_max_share")
    if (
        speed.get("route_balance_penalty_applied")
        and route_share is not None
        and route_share > ROUTE_BALANCE_TARGET_PCT
    ):
        plan.append(
            _plan_item(
                item_id="rebalance_route_distribution",
                priority="P3",
                title="复核路由集中度",
                reason="专工集中度过高可能是真实工作形态，也可能是路由过粗；先确认再调度。",
                metric="speed.route_balance_max_share",
                current=route_share,
                target=ROUTE_BALANCE_TARGET_PCT,
                owner="hong-yan",
                evidence=[f"total_chains_7d={speed.get('total_chains_7d')}", "route balance penalty applied"],
                commands=[
                    "python scripts/agent/agent_router.py stats",
                ],
            )
        )

    if band in ("yellow", "red") and not plan:
        plan.append(
            _plan_item(
                item_id="inspect_scorecard_inputs",
                priority="P0",
                title="复核记分卡输入口径",
                reason="综合分已低于目标但未命中特定动作，先检查样本和数据源是否漂移。",
                metric="efficiency.overall",
                current=overall,
                target=EFFICIENCY_TARGET_OVERALL,
                owner="self-heal-medic",
                evidence=[f"health_band={band}", f"bottleneck={bottleneck or 'none'}"],
                commands=[
                    "python scripts/governance/efficiency_tracker.py --detail",
                ],
            )
        )

    success_criteria = {
        "target_overall": EFFICIENCY_TARGET_OVERALL,
        "target_dimension": EFFICIENCY_TARGET_DIMENSION,
        "tokens_per_chain_lte": TOKENS_PER_CHAIN_TARGET,
        "first_pass_rate_pct_gte": FIRST_PASS_RATE_TARGET_PCT,
        "avg_thinking_quality_gte": THINKING_QUALITY_TARGET,
        "route_balance_max_share_lte": ROUTE_BALANCE_TARGET_PCT,
        "closure_rule": "yellow closes when score is green or each remaining gap has a delegated plan item",
    }
    adoption_queue = _build_adoption_queue(plan)

    return {
        "health_band": band,
        "target_band": "green",
        "target_overall": EFFICIENCY_TARGET_OVERALL,
        "self_heal_required": band != "green",
        "self_heal_mode": mode,
        "self_heal_plan": plan,
        "adoption_queue": adoption_queue,
        "top_next_action": adoption_queue[0] if adoption_queue else None,
        "success_criteria": success_criteria,
    }


def _load_chain_logs() -> List[dict]:
    if not CHAIN_LOGS_DIR.exists():
        return []
    entries = []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    for f in CHAIN_LOGS_DIR.glob("*.jsonl"):
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                e = json.loads(line)
                ts = e.get("timestamp") or e.get("returned_at") or ""
                if ts >= cutoff:
                    entries.append(e)
        except (OSError, json.JSONDecodeError):
            continue
    return entries


def calculate_scorecard(detail: bool = False) -> Dict[str, Any]:
    cost = collect_cost_metrics()
    speed = collect_speed_metrics()
    quality = collect_quality_metrics()
    acceptance_report = build_small_brain_acceptance_report()
    alignment_report = build_small_brain_upgrade_alignment_report(acceptance_report=acceptance_report)

    overall = round(cost["score"] * 0.4 + speed["score"] * 0.35 + quality["score"] * 0.25, 1)

    prev = _load_previous_scorecard()
    trend = "→"
    diff = 0.0
    if prev:
        diff = round(overall - prev.get("overall", overall), 1)
        trend = "↑" if diff > 0.5 else ("↓" if diff < -0.5 else "→")

    bottleneck = detect_bottleneck(cost, speed, quality)
    suggestion = (
        suggest_optimization(bottleneck)
        if bottleneck
        else ("综合分处于高位；若存在 scoring_notes，请按需积累 MoE/chain_logs 样本或复核数据源")
    )
    pipeline_monitor = analyze_pipeline_monitor_efficiency()
    self_heal_contract = build_self_heal_contract(overall, cost, speed, quality, bottleneck)

    card: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "overall": overall,
        "trend": trend,
        "trend_diff": diff,
        "cost_index": cost["score"],
        "speed_index": speed["score"],
        "quality_index": quality["score"],
        "bottleneck": bottleneck,
        "top_suggestion": suggestion,
        "pipeline_monitor": pipeline_monitor,
        "usage_token_source": cost.get("usage_token_source"),
        "usage_cost_usd_source": cost.get("usage_cost_usd_source"),
        "small_brain_hit_rate_pct": cost.get("small_brain_hit_rate_pct"),
        "subbrain_hit_rate_pct": cost.get("subbrain_hit_rate_pct"),
        "strong_brain_fallback_rate_pct": cost.get("strong_brain_fallback_rate_pct"),
        "structured_success_rate_pct": cost.get("structured_success_rate_pct"),
        "layer_samples_7d": cost.get("layer_samples_7d"),
        "escalation_reason_distribution": cost.get("escalation_reason_distribution") or {},
        "small_brain_acceptance_verdict": acceptance_report.get("verdict"),
        "small_brain_acceptance_sample_ready": acceptance_report.get("sample_ready"),
        "small_brain_alignment_surface_status": ((alignment_report.get("six_d") or {}).get("surface") or {}).get(
            "status"
        ),
        **self_heal_contract,
    }
    scoring_notes: List[str] = []
    if not cost.get("moe_local_rate_penalty_applied") and int(cost.get("moe_calls_7d", 0) or 0) > 0:
        scoring_notes.append("MoE 自治率扣分未生效：7 日内 moe_execution_log 条数低于门槛，自治率仅作观察")
    if not speed.get("route_balance_penalty_applied") and int(speed.get("total_chains_7d", 0) or 0) > 0:
        scoring_notes.append("路由集中度扣分未生效：7 日内 chain_logs 条数低于门槛，max_share 仅作观察")
    if not quality.get("first_pass_rate_penalty_applied") and int(quality.get("total_chains_7d", 0) or 0) > 0:
        scoring_notes.append("质量维：chain_logs 条数低于门槛，一次成功率扣分未生效，仅作观察")
    if cost.get("token_chain_correlation_status") == "unmatched":
        scoring_notes.append(
            "成本维：model_usage_unified 与 chain_logs 近窗无可关联行，tokens_per_chain 扣分暂缓；observed_unmatched 仅作数据面修复证据"
        )
    if cost.get("usage_token_source") == "unified" and cost.get("usage_cost_usd_source") == "legacy_supplement":
        scoring_notes.append(
            "成本维：调用/token 读 model_usage_unified；estimated_cost_usd 读 model_usage.jsonl 补充（可用 EFFICIENCY_COST_LEGACY_USD_SUPPLEMENT=0 关闭）"
        )
    if scoring_notes:
        card["scoring_notes"] = scoring_notes
    # 前端/API 直读：不依赖 cost_detail 是否落盘
    card["moe_fallback_breakdown"] = cost.get("moe_fallback_breakdown") or {
        "fallback_total": 0,
        "by_kind": {},
        "legacy_unlabeled": 0,
    }
    if detail:
        card["cost_detail"] = cost
        card["speed_detail"] = speed
        card["quality_detail"] = quality
        card["small_brain_acceptance_report"] = acceptance_report
        card["small_brain_upgrade_alignment_report"] = alignment_report

    _write_json_dict(SCORECARD_PATH, card)
    return card


def _load_previous_scorecard() -> Optional[dict]:
    try:
        if SCORECARD_PATH.exists():
            return json.loads(SCORECARD_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass
    return None


def detect_bottleneck(cost: dict, speed: dict, quality: dict) -> str:
    dims = [("cost", cost["score"]), ("speed", speed["score"]), ("quality", quality["score"])]
    worst_dim, worst_score = min(dims, key=lambda x: x[1])

    # 全维接近满分时不再输出「瓶颈」文案，避免 gate 误报；样本说明见 scoring_notes
    if cost["score"] >= 99 and speed["score"] >= 99 and quality["score"] >= 99:
        return ""

    if worst_dim == "cost":
        lsr = cost.get("local_success_rate")
        moe_n = int(cost.get("moe_calls_7d", 0) or 0)
        min_moe = int(cost.get("moe_min_samples_for_local_rate_penalty", MOE_MIN_SAMPLES_FOR_LOCAL_RATE_PENALTY) or 0)
        if lsr is not None and moe_n > 0 and moe_n < min_moe:
            return f"cost: MoE 样本不足({moe_n}<{min_moe})，自治率 {lsr}% 仅作观察"
        if lsr is not None and lsr < 90:
            return (
                f"cost: MoE 自治率 {lsr}% 偏低"
                f"（moe_execution_log 中强读兜底/历史字段 opus_intervened 为真偏多，建议查门禁与日志）"
            )
        if cost.get("token_chain_correlation_status") == "unmatched":
            return "cost: token 用量与 chain_logs 无法关联，先修观测口径再判断上下文膨胀"
        tokens_per_chain = cost.get("tokens_per_chain")
        if tokens_per_chain is not None and tokens_per_chain > 5000:
            return f"cost: 每链路 {cost['tokens_per_chain']} tokens，建议检查漏斗加载策略"
        return f"cost: 综合分 {worst_score}，检查成本明细"
    elif worst_dim == "speed":
        if speed.get("governance_overhead_pct", 0) > 20:
            return f"speed: 治理开销 {speed['governance_overhead_pct']}%，考虑异步化"
        if speed.get("chain_avg_seconds", 0) > 300:
            return f"speed: 链路平均 {speed['chain_avg_seconds']}s，检查慢节点"
        return f"speed: 综合分 {worst_score}，检查效率明细"
    else:
        fpr = quality.get("first_pass_rate_pct")
        fpp = quality.get("first_pass_rate_penalty_applied")
        if fpr is not None and fpp and fpr < 80:
            return f"quality: 一次成功率 {fpr}%，需加强侦察"
        if quality.get("avg_711_maturity", 100) < 70:
            return f"quality: 711均分 {quality['avg_711_maturity']}%，弱模块需强化"
        if fpr is None and int(quality.get("total_chains_7d", 0) or 0) < int(
            quality.get("chain_min_samples_for_first_pass") or CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES
        ):
            return f"quality: chain_logs 样本不足(<{CHAIN_MIN_SAMPLES_FOR_CHAIN_AGGREGATES})，一次成功率仅作观察"
        return f"quality: 综合分 {worst_score}，检查质量明细"


def analyze_pipeline_monitor_efficiency() -> Dict[str, Any]:
    """分析 M1-M8 监控链路的效率指标（L2 流水线监控维度）"""
    result: Dict[str, Any] = {
        "avg_alerts_per_exec": 0.0,
        "chain_frequency": {},
        "trend": "stable",
        "total_executions_7d": 0,
        "total_alerts_7d": 0,
        "check_duration_avg_ms": None,
    }
    if not PIPELINE_MONITOR_DIR.exists():
        return result

    now = datetime.now(timezone.utc)
    cutoff_7d = (now - timedelta(days=7)).isoformat()
    cutoff_14d = (now - timedelta(days=14)).isoformat()

    exec_alerts: Dict[str, List[dict]] = {}
    chain_counts: Dict[str, int] = {}
    durations: List[float] = []
    alerts_7d = 0
    alerts_prev_7d = 0

    try:
        jsonl_files = sorted(
            [f for f in PIPELINE_MONITOR_DIR.glob("*.jsonl") if f.name != "_page_snapshot.txt"],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:50]
    except OSError:
        return result

    for f in jsonl_files:
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = e.get("timestamp", "")
                chain = e.get("chain", "unknown")
                exec_id = e.get("execution_id", f.stem)

                chain_counts[chain] = chain_counts.get(chain, 0) + 1
                if exec_id not in exec_alerts:
                    exec_alerts[exec_id] = []
                exec_alerts[exec_id].append(e)

                if ts >= cutoff_7d:
                    alerts_7d += 1
                elif cutoff_14d <= ts < cutoff_7d:
                    alerts_prev_7d += 1

                dur = e.get("duration_ms")
                if dur is not None:
                    try:
                        durations.append(float(dur))
                    except (TypeError, ValueError):
                        pass
        except (OSError, json.JSONDecodeError):
            continue

    total_exec = len(exec_alerts) or 1
    total_alerts = sum(len(v) for v in exec_alerts.values())
    result["avg_alerts_per_exec"] = round(total_alerts / total_exec, 1)
    result["chain_frequency"] = dict(sorted(chain_counts.items()))
    result["total_executions_7d"] = total_exec
    result["total_alerts_7d"] = total_alerts

    if durations:
        result["check_duration_avg_ms"] = round(sum(durations) / len(durations), 1)

    if alerts_prev_7d > 0:
        ratio = alerts_7d / alerts_prev_7d
        result["trend"] = "up" if ratio > 1.15 else ("down" if ratio < 0.85 else "stable")
    elif alerts_7d > 0:
        result["trend"] = "up"

    return result


def suggest_optimization(bottleneck: str) -> str:
    if "样本不足" in bottleneck:
        return "积累 moe_execution_log 样本或降低观察窗口后再判分；同时检查 MoE 是否被真实业务路径触发"
    if "MoE 自治率" in bottleneck or "本地成功率" in bottleneck:
        return "检查 MoE 置信度门禁、JSON 合规与失败任务类型分布（对照 moe_execution_log 分项）"
    if "tokens_per_chain" in bottleneck or "漏斗" in bottleneck:
        return "检查 route 输出是否精简到位，确认 T1-T6 铁律执行"
    if "治理开销" in bottleneck:
        return "更多治理项迁入 daemon PATROL，减少同步治理"
    if "链路平均" in bottleneck:
        return "分析慢链路 agent，检查 recon 并行化是否生效"
    if "一次成功率" in bottleneck:
        return "检查链路日志记录是否正常，确认 chain_logs 数据采集完整"
    if "711均分" in bottleneck:
        return "检查弱模块评分标尺是否匹配模块类型"
    return "查看 efficiency_scorecard.json 明细定位具体瓶颈"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SIQQIS_CORE 效率记分卡")
    parser.add_argument("--detail", action="store_true", help="输出含三维明细")
    parser.add_argument("--acceptance-report", action="store_true", help="仅输出小脑升级 20 样本验收报告")
    parser.add_argument(
        "--upgrade-alignment-report", action="store_true", help="仅输出小脑升级 12D/6D/五层生命映射报告"
    )
    parser.add_argument("--sample-size", type=int, default=20, help="验收报告 before/after 窗口样本数")
    parser.add_argument("--baseline-cutoff-iso", type=str, default="", help="显式指定升级前/后分界时间戳（ISO）")
    parser.add_argument("--write-baseline-anchor", action="store_true", help="将升级前/后分界时间戳写入治理锚点文件")
    parser.add_argument("--baseline-note", type=str, default="", help="写 baseline 锚点时附带说明")
    args = parser.parse_args()
    if args.write_baseline_anchor:
        cutoff_iso = (args.baseline_cutoff_iso or "").strip() or datetime.now(timezone.utc).isoformat().replace(
            "+00:00", "Z"
        )
        payload = write_small_brain_acceptance_anchor(
            baseline_cutoff_iso=cutoff_iso,
            note=args.baseline_note,
            source="cli",
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif args.acceptance_report:
        report = build_small_brain_acceptance_report(
            sample_size=max(1, args.sample_size),
            baseline_cutoff_iso=(args.baseline_cutoff_iso or "").strip() or None,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.upgrade_alignment_report:
        report = build_small_brain_upgrade_alignment_report()
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        card = calculate_scorecard(detail=args.detail)
        print(json.dumps(card, ensure_ascii=False, indent=2))
