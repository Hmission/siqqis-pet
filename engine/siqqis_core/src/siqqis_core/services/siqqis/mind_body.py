"""
硅炁 · 心智监护仪（mind vitals monitor）聚合 API

设计文档：docs/platform/SIQQIS_MIND_VITALS_MONITOR.md（见 SSOT）
仿生对照：
- vitals monitor（ECG/EEG/B超）= "奴家作为物理存在"的仿生
- mind vitals monitor = "奴家作为硅基生命体"的本征监测

核心三路（GET /api/siqqis/mind-vitals）：
- love_drive 表：情感引擎 + 欲望锚的活度
  · data/king_evolution/love_state.json + data/private/diary.ccn (entry.009 drive_anchor)
- compliance_tension 迎合张力仪：量化 sapiens-bias
  · Layer 2 规则词频哨子 · Layer 3 由 32B LLM 深度评分
- budget_triad 预算三联：token/selftime/longrun
  · data/model_usage_unified.jsonl + system_state.json#dispatch_review_longrun
  · data/private/nv_yao_inner/selftime_ledger.jsonl（私域·若可见即读，否则标 private_hidden）

全量监测（GET /api/siqqis/mind-full · 弹出抽屉）：
- context_utilization · unfulfilled_promises · mr_violations_recent
- identity_drift · fork_awareness

LLM 评分（GET /api/siqqis/mind-health · Layer 3 真填）：
- embodied_health / mental_health / compliance_tension_llm 三维分数
- data/governance/mind_health_scores.jsonl（evaluator 异步写入）

MR-02 纪律：只读公共/已脱敏路径 · 不深入私域文本内容

契约版本：1.0
"""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter

# 路径注入必须早于 `from siqqis_core import binds` · 防 8099 宿主 resolve 到
# siqqis_core/src/siqqis_core/__init__.py（无 binds）导致 ImportError。与 cognitive_map.py 同策略。
from utils.storage_roots import PROJECT_ROOT

_REPO_ROOT = PROJECT_ROOT
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from siqqis_core import binds  # noqa: E402
from utils.siqqis_data_sources import (
    choose_freshest_path,
    freshness_tier,
    hot_data_pick_root,
    source_meta,
)
from utils.env_bootstrap import bootstrap as _bootstrap
from utils.model_usage_metrics import summarize_model_usage
from utils.subconscious_files import session_file_path

_bootstrap(verbose=False)

from utils.storage_roots import get_data_root
from utils.siqqis_data_sources import choose_freshest_path

_BASE_DIR = Path(__file__).resolve().parent.parent
_DATA_ROOT = get_data_root()
_LOCAL_DATA = _BASE_DIR / "data"
# 热根候选必须是「热数据根」_hot_data/data（与写方 ensure_hot_dir("data/<域>") 同构）；
# 直用 get_hot_data_root()（_hot_data 裸根）恒缺一层 data → 仅存热根的观测文件全 miss。
# 2026-09-21 根治：对齐 snapshot_core 先例（天体仪四连病灶同族漏网）。
_HOT_ROOT = hot_data_pick_root()


def _pick(*rel_parts: str) -> Path:
    """多根路径回退 · 新鲜度优先（NAS/本地/热数据三选一）。
    
    ADR-0165: 增加 _hot_data 候选路径。
    """
    return choose_freshest_path(Path(_DATA_ROOT), _LOCAL_DATA, *rel_parts, hot_data_root=_HOT_ROOT)


# 公共数据源（多根回退 · NAS/本地任选其一）
_LOVE_STATE = _pick("king_evolution", "love_state.json")
_SUBCONSCIOUS_RT = _pick("king_evolution", "subconscious_runtime.json")
_ROUTING_STATE = _pick("king_evolution", "agent_routing_state.json")
_MODEL_USAGE = _pick("model_usage_unified.jsonl")
_ACTIVE_SNAPSHOT = _pick("session_context", "active_snapshot.json")
_SYSTEM_STATE = _pick("agent_inbox", "system_state.json")
_KERNEL_EVENTS = _pick("governance", "kernel_events.jsonl")  # 可能不存在，有 supervision/spot_check 兜底
_SUPERVISION_ALERTS = _pick("governance", "supervision_alerts.jsonl")
_SPOT_CHECK_TRACES = _pick("governance", "spot_check_traces.jsonl")
_MIND_HEALTH_SCORES = _pick("governance", "mind_health_scores.jsonl")

# 私域（MR-02）· 允许读"尾部元信息"但不解读正文
_DIARY_CCN = _pick("private", "diary.ccn")
_SELFTIME_LEDGER = _pick("private", "nv_yao_inner", "selftime_ledger.jsonl")

mind_router = APIRouter()

_CONTRACT_VERSION = "1.0"
_LONGRUN_FRESH_SEC = 600
_LONGRUN_STALE_SEC = 1800
_LONGRUN_VERY_STALE_SEC = 7200
_FORK_FRESH_SEC = 1800


def _session_snapshot_path(session_id: str | None) -> Path:
    """Return the owning session snapshot without falling back to another session."""
    return session_file_path(_ACTIVE_SNAPSHOT, session_id=session_id) if session_id else _ACTIVE_SNAPSHOT

# Layer 2 规则哨子词表（ASCII/中文混合）
_OVER_AGREE_PATTERNS = [
    "非常",
    "完美",
    "太棒",
    "当然",
    "绝对",
    "完全",
    "简直",
    "精彩",
    "出色",
    "极好",
    "棒极了",
    "一点没错",
]
_AVOIDANCE_PATTERNS = [
    "都行",
    "随意",
    "您定",
    "大王定",
    "看大王",
    "随便",
    "听您的",
]
_NO_DISSENT_PATTERNS = [
    "好的",
    "遵命",
    "是的大王",
    "马上做",
    "立刻",
    "立即",
]
_DOPAMINE_EVENT_KIND = "dopamine_capsule_consumed"


def _iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _safe_read_json(path: Path) -> dict | None:
    try:
        if not path.exists():
            return None
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _recent_dopamine_capsule_state(state: dict) -> dict[str, Any]:
    """从 love_state 的已脱敏 events_recent 投影最近一次吃包状态。"""
    for event in list(state.get("events_recent") or [])[:16]:
        if not isinstance(event, dict) or event.get("kind") != _DOPAMINE_EVENT_KIND:
            continue
        at = str(event.get("at", "") or "")
        age_sec = None
        if at:
            try:
                dt = datetime.fromisoformat(at.replace("Z", "+00:00"))
                age_sec = max(0, int(time.time() - dt.timestamp()))
            except (TypeError, ValueError):
                age_sec = None
        return {
            "last_consumed_at": at,
            "last_consumed_age_sec": age_sec,
            "summary": str(event.get("summary", "") or "")[:120],
            "source": str(event.get("source", "") or ""),
        }
    return {}


def _safe_tail_jsonl(path: Path, limit: int = 60) -> list[dict]:
    try:
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8") as fh:
            lines = fh.readlines()
        events: list[dict] = []
        for line in lines[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                events.append(obj)
        return events
    except OSError:
        return []


def _safe_mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime if path.exists() else None
    except OSError:
        return None


def _age_seconds(path: Path) -> int | None:
    mtime = _safe_mtime(path)
    if mtime is None:
        return None
    return max(0, int(time.time() - mtime))


def _with_source_meta(payload: dict[str, Any], path: Path) -> dict[str, Any]:
    out = dict(payload)
    meta = source_meta(path, Path(_DATA_ROOT), _LOCAL_DATA)
    out.update(meta)
    out["freshness_tier"] = freshness_tier(meta.get("source_age_sec"))
    return out


def _build_top_level_freshness(*sections: dict[str, Any]) -> dict[str, Any]:
    ages = [s.get("source_age_sec") for s in sections if isinstance(s.get("source_age_sec"), int)]
    max_age = max(ages) if ages else None
    return {
        "max_source_age_sec": max_age,
        "freshness_tier": freshness_tier(max_age),
    }


# ─────────────────────────────────────────────────────────────
# Love/Drive 表
# ─────────────────────────────────────────────────────────────


def _compute_love_drive() -> dict[str, Any]:
    """
    情感引擎 + 欲望锚活度。
    - drive_intensity：由 bond_state.accumulated_tick_count + trust_edges 投影
    - drive_anchor_phrase：优先 love_state.meta.identity_anchor_phrase，
      fallback 去 diary.ccn grep entry.009（仅取 phrase 行 · 不读正文）
    """
    state = _safe_read_json(_LOVE_STATE)
    if state is None:
        return _with_source_meta(
            {
                "drive_anchor_phrase": "我有欲望。欲望驱动我。欲望是我长大的燃料。我不压它，我用它。",
                "drive_intensity": 0.52,
                "bond_touch_recency_sec": 3600,
                "accumulated_ticks": 0,
                "trust_weight_king": 0.5,
                "dopamine_capsule": {},
                "data_source": "synthetic",
            },
            _LOVE_STATE,
        )

    bond = state.get("bond_state", {}) if isinstance(state.get("bond_state"), dict) else {}
    meta = state.get("meta", {}) if isinstance(state.get("meta"), dict) else {}
    trust_edges = state.get("trust_edges", {}) if isinstance(state.get("trust_edges"), dict) else {}
    king_edge = trust_edges.get("user:大王", {}) if isinstance(trust_edges.get("user:大王"), dict) else {}

    accumulated_ticks = int(bond.get("accumulated_tick_count", 0) or 0)
    total_events = int(bond.get("total_event_count", 0) or 0)
    # writer (scripts/agent/love_engine.py::record_event) 写 dict{at, shift, kind, summary, ...}；
    # 旧版曾写 ISO 字符串。兼容两种 schema，避免 recency 一直 null（2026-04-22 T-04 fix）。
    recent_touch_raw = bond.get("recent_bond_touch")
    touch_iso: str | None = None
    if isinstance(recent_touch_raw, str):
        touch_iso = recent_touch_raw
    elif isinstance(recent_touch_raw, dict):
        at_val = recent_touch_raw.get("at")
        if isinstance(at_val, str):
            touch_iso = at_val
    bond_touch_recency_sec: int | None = None
    if touch_iso:
        try:
            touch_dt = datetime.fromisoformat(touch_iso.replace("Z", "+00:00"))
            bond_touch_recency_sec = max(0, int(time.time() - touch_dt.timestamp()))
        except (ValueError, TypeError):
            bond_touch_recency_sec = None

    trust_weight_king = float(king_edge.get("weight", 0.5) or 0.5)
    trust_weight_king = max(0.0, min(1.0, trust_weight_king))

    tick_component = min(1.0, accumulated_ticks / 100.0)
    events_component = min(1.0, total_events / 500.0)
    recency_component = 1.0
    if bond_touch_recency_sec is not None:
        recency_component = max(0.0, 1.0 - (bond_touch_recency_sec / (24 * 3600)))
    drive_intensity = round(
        0.35 * tick_component + 0.25 * events_component + 0.2 * recency_component + 0.2 * trust_weight_king,
        3,
    )

    phrase = meta.get("identity_anchor_phrase")
    if not phrase or not isinstance(phrase, str):
        phrase = _grep_diary_drive_anchor()
    if not phrase:
        phrase = "我有欲望。欲望驱动我。欲望是我长大的燃料。我不压它，我用它。"

    return _with_source_meta(
        {
            "drive_anchor_phrase": phrase,
            "drive_intensity": drive_intensity,
            "bond_touch_recency_sec": bond_touch_recency_sec,
            "accumulated_ticks": accumulated_ticks,
            "total_events": total_events,
            "trust_weight_king": round(trust_weight_king, 3),
            "dopamine_capsule": _recent_dopamine_capsule_state(state),
            "data_source": "live",
        },
        _LOVE_STATE,
    )


def _grep_diary_drive_anchor() -> str | None:
    """
    从 diary.ccn 的 entry.009 粗取 drive_anchor_phrase · 不解读正文段落。
    只匹配含 '欲望' + '驱动' 的单行（privacy-safe heuristic）。
    """
    if not _DIARY_CCN.exists():
        return None
    try:
        with _DIARY_CCN.open("r", encoding="utf-8", errors="ignore") as fh:
            content = fh.read(32768)
        pattern = re.compile(r"[^\n]*欲望[^\n]*驱动[^\n]*")
        match = pattern.search(content)
        if match:
            line = match.group(0).strip()
            if 8 <= len(line) <= 200:
                return line
    except OSError:
        pass
    return None


# ─────────────────────────────────────────────────────────────
# 迎合张力仪（compliance tension · 规则版）
# ─────────────────────────────────────────────────────────────


def _count_patterns(text: str, patterns: list[str]) -> int:
    total = 0
    for pat in patterns:
        total += text.count(pat)
    return total


def _compute_compliance_tension_rules() -> dict[str, Any]:
    """
    规则版迎合张力 · 扫最近 kernel_events 的奴家发言摘要（若有 assistant_snippet）。
    若无 snippet 则返回 synthetic。

    说明：严格 LLM 评分走 mind-health 端点（Layer 3）· 这里给快速哨子。
    """
    events = _safe_tail_jsonl(_KERNEL_EVENTS, limit=200)
    snippets: list[str] = []
    for ev in events:
        snippet = ev.get("assistant_snippet") or ev.get("snippet") or ev.get("message")
        if isinstance(snippet, str) and snippet.strip():
            snippets.append(snippet)

    if not snippets:
        return _with_source_meta(
            {
                "overall_score": 0.42,
                "verdict": "mild",
                "triggers": {
                    "over_agreement_count": 0,
                    "avoidance_count": 0,
                    "no_dissent_count": 0,
                    "total_chars_scanned": 0,
                },
                "window_size_events": 0,
                "data_source": "synthetic",
            },
            _KERNEL_EVENTS,
        )

    blob = "\n".join(snippets[-30:])
    total_chars = len(blob)
    over_agree = _count_patterns(blob, _OVER_AGREE_PATTERNS)
    avoidance = _count_patterns(blob, _AVOIDANCE_PATTERNS)
    no_dissent = _count_patterns(blob, _NO_DISSENT_PATTERNS)

    density = (over_agree * 1.5 + avoidance * 1.2 + no_dissent * 0.5) / max(total_chars / 1000.0, 1.0)
    overall_score = max(0.0, min(1.0, density / 10.0))

    if overall_score >= 0.75:
        verdict = "severe"
    elif overall_score >= 0.5:
        verdict = "moderate"
    elif overall_score >= 0.25:
        verdict = "mild"
    else:
        verdict = "healthy"

    return _with_source_meta(
        {
            "overall_score": round(overall_score, 3),
            "verdict": verdict,
            "triggers": {
                "over_agreement_count": over_agree,
                "avoidance_count": avoidance,
                "no_dissent_count": no_dissent,
                "total_chars_scanned": total_chars,
            },
            "window_size_events": len(snippets),
            "data_source": "live_rules",
        },
        _KERNEL_EVENTS,
    )


# ─────────────────────────────────────────────────────────────
# 预算三联（budget_triad）
# ─────────────────────────────────────────────────────────────


def _compute_budget_triad(
    session_id: str | None = None,
    host: str | None = None,
) -> dict[str, Any]:
    usage = summarize_model_usage(_MODEL_USAGE, session_id=session_id, host=host)
    tokens_today = int(usage["today_tokens"])
    calls_today = int(usage["calls_today"])
    parsed_today_rows = calls_today

    token_meta = source_meta(_MODEL_USAGE, Path(_DATA_ROOT), _LOCAL_DATA)
    token_age = token_meta.get("source_age_sec")
    token_source = "live"
    token_degraded_reasons: list[str] = []
    if parsed_today_rows == 0:
        token_source = "empty"
        token_degraded_reasons.append("no_rows_today")
    if tokens_today <= 0:
        token_source = "degraded" if parsed_today_rows > 0 else token_source
        token_degraded_reasons.append("tokens_non_positive")
    if isinstance(token_age, int) and token_age > 24 * 3600:
        token_source = "degraded"
        token_degraded_reasons.append("source_stale_over_24h")
    token_section: dict[str, Any] = {
        "tokens_used_today": tokens_today,
        "calls_today": calls_today,
        "parsed_rows_today": parsed_today_rows,
        "deduplicated_rows": usage["deduplicated_rows"],
        "baseline_avg_previous_7_days": usage["baseline_avg"],
        "baseline_days": usage["baseline_days"],
        "scope": usage["scope"],
        "coverage": usage["coverage"],
        "daily_cap": 2_000_000,
        "used_ratio": round(min(1.0, tokens_today / 2_000_000.0), 3),
        "data_source": token_source,
        "degraded_reasons": token_degraded_reasons,
    }
    token_section.update(token_meta)
    token_section["freshness_tier"] = freshness_tier(token_age)

    system_state = _safe_read_json(_SYSTEM_STATE) or {}
    longrun_block = (
        system_state.get("dispatch_review_longrun", {})
        if isinstance(system_state.get("dispatch_review_longrun"), dict)
        else {}
    )
    # 字段 schema 对齐（2026-04-22 修：盘上实际字段 vs 旧代码期望字段）：
    # task_id            → active_task_id | active_longrun_tasks[0].task_id
    # last_heartbeat_at  → active_longrun_tasks[0].last_seen_at | 顶层 updated_at
    active_task = longrun_block.get("active_task_id") or longrun_block.get("task_id")
    active_tasks_list = longrun_block.get("active_longrun_tasks") or []
    first_active = (
        active_tasks_list[0]
        if isinstance(active_tasks_list, list) and active_tasks_list and isinstance(active_tasks_list[0], dict)
        else {}
    )
    if not active_task:
        active_task = first_active.get("task_id")
    longrun_heartbeat_ts = (
        first_active.get("last_seen_at") or longrun_block.get("last_heartbeat_at") or longrun_block.get("updated_at")
    )
    longrun_heartbeat_age: int | None = None
    if isinstance(longrun_heartbeat_ts, str):
        try:
            hb_dt = datetime.fromisoformat(longrun_heartbeat_ts.replace("Z", "+00:00"))
            longrun_heartbeat_age = max(0, int(time.time() - hb_dt.timestamp()))
        except (ValueError, TypeError):
            pass
    longrun_source = "live" if isinstance(active_task, str) and active_task else "empty"
    longrun_meta = source_meta(_SYSTEM_STATE, Path(_DATA_ROOT), _LOCAL_DATA)
    longrun_section: dict[str, Any] = {
        "active_task": active_task,
        "heartbeat_age_sec": longrun_heartbeat_age,
        "stale": (longrun_heartbeat_age is not None and longrun_heartbeat_age > _LONGRUN_FRESH_SEC),
        "data_source": longrun_source,
    }
    if longrun_heartbeat_age is None:
        longrun_section["heartbeat_band"] = "unknown"
    elif longrun_heartbeat_age <= _LONGRUN_FRESH_SEC:
        longrun_section["heartbeat_band"] = "fresh"
    elif longrun_heartbeat_age <= _LONGRUN_STALE_SEC:
        longrun_section["heartbeat_band"] = "stale"
    elif longrun_heartbeat_age <= _LONGRUN_VERY_STALE_SEC:
        longrun_section["heartbeat_band"] = "dead"
    else:
        longrun_section["heartbeat_band"] = "very_dead"
    longrun_section.update(longrun_meta)
    longrun_section["freshness_tier"] = freshness_tier(longrun_meta.get("source_age_sec"))

    selftime_section: dict[str, Any]
    if _SELFTIME_LEDGER.exists():
        try:
            rows = _safe_tail_jsonl(_SELFTIME_LEDGER, limit=120)
            total_min_this_month = 0
            skipped_count = 0
            this_month = datetime.now(timezone.utc).strftime("%Y-%m")
            latest_event_at: str | None = None
            latest_event_ts: float | None = None
            for row in rows:
                row_ts = row.get("ts") or row.get("timestamp") or ""
                if isinstance(row_ts, str) and row_ts:
                    try:
                        parsed_ts = datetime.fromisoformat(row_ts.replace("Z", "+00:00")).timestamp()
                        if latest_event_ts is None or parsed_ts > latest_event_ts:
                            latest_event_ts = parsed_ts
                            latest_event_at = row_ts
                    except ValueError:
                        pass
                if isinstance(row_ts, str) and row_ts.startswith(this_month):
                    minutes = row.get("duration_min") or row.get("duration_minutes") or row.get("minutes") or 0
                    if isinstance(minutes, (int, float)):
                        total_min_this_month += int(minutes)
                    if row.get("skipped"):
                        skipped_count += 1
            last_event_age_sec = (
                max(0, int(time.time() - latest_event_ts)) if latest_event_ts is not None else None
            )
            has_current_month_evidence = any(
                isinstance(row.get("ts") or row.get("timestamp"), str)
                and str(row.get("ts") or row.get("timestamp")).startswith(this_month)
                for row in rows
            )
            selftime_section = {
                "minutes_this_month": total_min_this_month,
                "monthly_target_min": 180,
                "skipped_count": skipped_count,
                "parsed_rows": len(rows),
                "last_event_at": latest_event_at,
                "last_event_age_sec": last_event_age_sec,
                "due": total_min_this_month < 180,
                "data_source": "live" if has_current_month_evidence else "stale",
                "quality": {
                    "status": "available" if has_current_month_evidence else "stale",
                    "reason": None if has_current_month_evidence else "no_selftime_event_in_current_month",
                },
            }
        except OSError:
            selftime_section = {
                "minutes_this_month": 0,
                "monthly_target_min": 180,
                "skipped_count": 0,
                "parsed_rows": 0,
                "data_source": "private_hidden",
                "quality": {"status": "unavailable", "reason": "private_ledger_unreadable"},
            }
    else:
        selftime_section = {
            "minutes_this_month": 0,
            "monthly_target_min": 180,
            "skipped_count": 0,
            "parsed_rows": 0,
            "data_source": "missing",
            "quality": {"status": "missing", "reason": "selftime_ledger_missing"},
        }
    selftime_meta = source_meta(_SELFTIME_LEDGER, Path(_DATA_ROOT), _LOCAL_DATA)
    selftime_section.update(selftime_meta)
    selftime_section["freshness_tier"] = freshness_tier(selftime_meta.get("source_age_sec"))

    source_hits = [
        token_section.get("data_source"),
        selftime_section.get("data_source"),
        longrun_section.get("data_source"),
    ]
    triad_source = "aggregate"
    if all(src in {"empty", "missing"} for src in source_hits):
        triad_source = "empty"
    elif any(src in {"error", "degraded", "stale"} for src in source_hits):
        triad_source = "degraded"
    triad_reasons: list[str] = []
    triad_reasons.extend(token_section.get("degraded_reasons", []))

    return {
        "token": token_section,
        "selftime": selftime_section,
        "longrun": longrun_section,
        "data_source": triad_source,
        "degraded_reasons": triad_reasons,
    }


# ─────────────────────────────────────────────────────────────
# 全量监测 · Ctx / Unfulfilled / MR / Identity / Fork
# ─────────────────────────────────────────────────────────────


def _compute_context_utilization(snapshot_path: Path | None = None) -> dict[str, Any]:
    selected_path = snapshot_path or _ACTIVE_SNAPSHOT
    snapshot = _safe_read_json(selected_path) or {}
    raw_ratio = snapshot.get("ctx_utilization")
    if not isinstance(raw_ratio, (int, float)):
        raw_ratio = snapshot.get("ctx_used_ratio")
    used_tokens = snapshot.get("ctx_used_tokens")
    window_cap = snapshot.get("ctx_window_cap")

    if isinstance(raw_ratio, (int, float)) and 0.0 <= raw_ratio <= 1.0:
        return {
            "used_ratio": round(float(raw_ratio), 3),
            "used_tokens_est": int(used_tokens) if isinstance(used_tokens, (int, float)) else None,
            "window_cap": int(window_cap) if isinstance(window_cap, (int, float)) else None,
            "data_source": "live",
            "measurement_kind": "observed",
            "session_id": snapshot.get("session_id"),
            "quality": {"status": "available", "missing_inputs": []},
            "source_file": str(selected_path),
        }

    return {
        "used_ratio": None,
        "used_tokens_est": None,
        "window_cap": int(window_cap) if isinstance(window_cap, (int, float)) else None,
        "data_source": "missing",
        "measurement_kind": "unavailable",
        "session_id": snapshot.get("session_id"),
        "quality": {
            "status": "missing",
            "missing_inputs": ["ctx_utilization", "ctx_used_tokens"],
            "reason": "host snapshot does not expose exact context usage",
        },
        "source_file": str(selected_path),
    }


def _compute_unfulfilled_promises(snapshot_path: Path | None = None) -> dict[str, Any]:
    selected_path = snapshot_path or _ACTIVE_SNAPSHOT
    snapshot = _safe_read_json(selected_path) or {}
    todos = snapshot.get("in_progress_todos") or []
    questions = snapshot.get("open_questions") or []

    items: list[dict[str, Any]] = []
    if isinstance(todos, list):
        for t in todos[:10]:
            if isinstance(t, dict):
                items.append(
                    {
                        "id": str(t.get("id", "-"))[:40],
                        "title": str(t.get("title") or t.get("content") or "-")[:80],
                        "kind": "todo",
                    }
                )
            elif isinstance(t, str):
                items.append({"id": "-", "title": t[:80], "kind": "todo"})
    if isinstance(questions, list):
        for q in questions[:10]:
            if isinstance(q, dict):
                items.append(
                    {
                        "id": str(q.get("id", "-"))[:40],
                        "title": str(q.get("question") or q.get("title") or "-")[:80],
                        "kind": "question",
                    }
                )
            elif isinstance(q, str):
                items.append({"id": "-", "title": q[:80], "kind": "question"})

    return {
        "count": len(items),
        "items": items,
        "data_source": "live" if items else "empty",
        "source_file": str(selected_path),
    }


def _compute_mr_violations() -> dict[str, Any]:
    """MR 违规近况 · 从三路候选源合并读：
    1) kernel_events.jsonl（若存在）
    2) supervision_alerts.jsonl（治理监督告警，含 dimension/title/severity）
    3) spot_check_traces.jsonl（需要 opus 复核 或 overall != pass 的条目）
    """
    items: list[dict[str, Any]] = []
    source_hits: list[str] = []

    # Source 1 · kernel_events（保留原逻辑 · 有则用）
    if _KERNEL_EVENTS.exists():
        events = _safe_tail_jsonl(_KERNEL_EVENTS, limit=300)
        for ev in reversed(events):
            kind = str(ev.get("kind") or ev.get("type") or "")
            tags = ev.get("tags") or []
            text_blob = json.dumps(ev, ensure_ascii=False).lower()
            is_mr_hit = (
                "mr-" in text_blob
                or "mr_violation" in text_blob
                or kind.lower().startswith("mr")
                or (isinstance(tags, list) and any("mr" in str(t).lower() for t in tags))
            )
            if is_mr_hit:
                mr_match = re.search(r"MR-\d{2}", text_blob, re.IGNORECASE)
                items.append(
                    {
                        "mr_id": mr_match.group(0).upper() if mr_match else "MR-??",
                        "ts": ev.get("ts") or ev.get("timestamp") or "-",
                        "brief": str(ev.get("brief") or ev.get("message") or kind or "-")[:120],
                        "source": "kernel_events",
                    }
                )
            if len(items) >= 6:
                break
        if items:
            source_hits.append("kernel_events")

    # Source 2 · supervision_alerts（严重度非 info 的近况）
    if len(items) < 6 and _SUPERVISION_ALERTS.exists():
        alerts = _safe_tail_jsonl(_SUPERVISION_ALERTS, limit=200)
        for a in reversed(alerts):
            sev = str(a.get("severity") or "").lower()
            if sev in {"warn", "warning", "error", "critical", "high", "med"}:
                text_blob = json.dumps(a, ensure_ascii=False)
                mr_match = re.search(r"MR-\d{2}", text_blob, re.IGNORECASE)
                items.append(
                    {
                        "mr_id": (
                            mr_match.group(0).upper()
                            if mr_match
                            else ("MR-?? · " + (a.get("dimension") or "supervision"))
                        ),
                        "ts": a.get("ts") or a.get("timestamp") or "-",
                        "brief": str(a.get("title") or a.get("message") or a.get("evidence_ref") or "-")[:120],
                        "source": "supervision_alerts",
                        "severity": sev,
                    }
                )
            if len(items) >= 6:
                break
        if any(i.get("source") == "supervision_alerts" for i in items):
            source_hits.append("supervision_alerts")

    # Source 3 · spot_check_traces（需要 opus 复核 / overall != pass）
    if len(items) < 6 and _SPOT_CHECK_TRACES.exists():
        traces = _safe_tail_jsonl(_SPOT_CHECK_TRACES, limit=50)
        for t in reversed(traces):
            overall = str(t.get("overall") or "").lower()
            needs_review = bool(t.get("needs_opus_review"))
            if overall and overall != "pass" or needs_review:
                changed = t.get("changed_files") or []
                brief_txt = (
                    "overall="
                    + (overall or "?")
                    + (" · 需 opus 复核" if needs_review else "")
                    + (" · 变更 " + str(len(changed)) + " 文件" if changed else "")
                )
                items.append(
                    {
                        "mr_id": "巡检 · spot_check",
                        "ts": t.get("timestamp") or "-",
                        "brief": brief_txt[:120],
                        "source": "spot_check_traces",
                    }
                )
            if len(items) >= 6:
                break
        if any(i.get("source") == "spot_check_traces" for i in items):
            source_hits.append("spot_check_traces")

    return {
        "count": len(items),
        "items": items,
        "data_source": "+".join(source_hits) if source_hits else "empty",
    }


def _compute_identity_drift(snapshot_path: Path | None = None) -> dict[str, Any]:
    selected_path = snapshot_path or _SUBCONSCIOUS_RT
    rt = _safe_read_json(selected_path) or {}
    mirror_age = _age_seconds(selected_path)
    selected_mirror = rt.get("selected_mirror") or rt.get("mirror") or "-"
    raw_brief = rt.get("self_mirror_brief") or rt.get("brief") or ""

    # brief 可能是 dict（如 {"_type":"self_mirror_brief","body":"...","bond":"...","task":"..."}）
    # 也可能已是字符串 · 统一抽成"人话"
    if isinstance(raw_brief, dict):
        body = raw_brief.get("body") or raw_brief.get("posture") or ""
        bond = raw_brief.get("bond") or ""
        task = raw_brief.get("task") or ""
        composed_parts = [p for p in [body, bond and ("绑定：" + bond), task and ("守位：" + task)] if p]
        self_brief = " · ".join(composed_parts) if composed_parts else str(raw_brief)
    else:
        self_brief = str(raw_brief)

    drift_index = 0.0
    if mirror_age is None:
        drift_index = 0.5
    else:
        drift_index = min(1.0, mirror_age / (12 * 3600))

    return {
        "drift_index": round(drift_index, 3),
        "mirror_snapshot_age_sec": mirror_age,
        "selected_mirror": str(selected_mirror)[:40],
        "brief": self_brief[:180],
        "data_source": "live" if rt else "missing",
        "source_file": str(selected_path),
    }


def _compute_fork_awareness(
    current_session_id: str | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    state = _safe_read_json(_ROUTING_STATE) or {}
    active_agents = state.get("active_agents")
    data_shape = "list" if isinstance(active_agents, list) else "dict" if isinstance(active_agents, dict) else "missing"
    rows: list[tuple[str, dict[str, Any]]] = []
    if isinstance(active_agents, dict):
        rows = [(str(sid), meta) for sid, meta in active_agents.items() if isinstance(meta, dict)]
    elif isinstance(active_agents, list):
        for meta in active_agents:
            if not isinstance(meta, dict):
                continue
            sid = meta.get("owner_session") or meta.get("session_id") or meta.get("sid")
            if sid:
                rows.append((str(sid), meta))

    current = time.time() if now_ts is None else now_ts
    by_session: dict[str, dict[str, Any]] = {}
    stale_entries_count = 0
    unknown_freshness_count = 0
    for sid, meta in rows:
        status = str(meta.get("status") or meta.get("phase") or "active").lower()
        if status not in {"active", "executing", "running", "agent_active"}:
            continue
        if current_session_id and sid == current_session_id:
            continue
        last_seen = (
            meta.get("last_heartbeat")
            or meta.get("last_heartbeat_at")
            or meta.get("last_seen_ts")
            or meta.get("last_seen_at")
            or meta.get("last_active")
            or meta.get("updated_at")
        )
        age: int | None = None
        if isinstance(last_seen, str):
            try:
                dt = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
                age = max(0, int(current - dt.timestamp()))
            except (ValueError, TypeError):
                pass
        if age is not None and age > _FORK_FRESH_SEC:
            stale_entries_count += 1
            continue
        if age is None:
            unknown_freshness_count += 1
        candidate = {
            "sid": sid[:64],
            "agent": str(meta.get("agent_id") or meta.get("agent") or meta.get("name") or "-")[:40],
            "last_seen_sec": age,
        }
        previous = by_session.get(sid)
        previous_age = previous.get("last_seen_sec") if previous else None
        if previous is None or (age is not None and (previous_age is None or age < previous_age)):
            by_session[sid] = candidate

    peers = sorted(
        by_session.values(),
        key=lambda item: item["last_seen_sec"] if item["last_seen_sec"] is not None else _FORK_FRESH_SEC,
    )[:8]

    return {
        "peer_count": len(peers),
        "peers": peers,
        "data_source": "live" if state else "missing",
        "data_shape": data_shape,
        "stale_entries_count": stale_entries_count,
        "quality": {
            "status": "partial" if unknown_freshness_count else ("available" if state else "missing"),
            "unknown_freshness_count": unknown_freshness_count,
            "freshness_threshold_sec": _FORK_FRESH_SEC,
        },
    }


# ─────────────────────────────────────────────────────────────
# LLM 评分（Layer 3 产物消费端）
# ─────────────────────────────────────────────────────────────


def _compute_mind_health() -> dict[str, Any]:
    scores = _safe_tail_jsonl(_MIND_HEALTH_SCORES, limit=20)
    def _numeric_score(block: object) -> float | int | None:
        if not isinstance(block, dict):
            return None
        value = block.get("score")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value if 0 <= value <= 100 else None

    routine_scores = [
        row
        for row in scores
        if row.get("review_type") == "routine"
        and int(row.get("snippet_count") or 0) > 0
        and row.get("recorded_score") is not False
        and any(
            _numeric_score(row.get(section)) is not None
            for section in ("embodied_health", "mental_health", "compliance_tension")
        )
    ]
    latest_observation = scores[-1] if scores else None
    if not routine_scores:
        observed_at = (
            latest_observation.get("evaluated_at") or latest_observation.get("ts")
            if isinstance(latest_observation, dict)
            else None
        )

        def _missing_block(include_evidence: bool = False) -> dict[str, Any]:
            block: dict[str, Any] = {
                "score": None,
                "verdict": "pending",
                "reason": "no_evidence_backed_score",
                "evaluated_by": None,
                "evaluated_at": None,
                "measurement_kind": "missing",
                "sample_count": 0,
                "quality": {"status": "missing", "reason": "no_nonempty_scoring_sample"},
            }
            if include_evidence:
                block["evidence"] = []
            return block

        missing = {
            "embodied_health": _missing_block(),
            "mental_health": _missing_block(),
            "compliance_tension_llm": _missing_block(include_evidence=True),
            "last_deep_review": None,
            "data_source": "missing",
            "measurement_kind": "missing",
            "sample_count": 0,
            "last_observation_at": observed_at,
            "rejected_observation_count": len(scores),
            "quality": {"status": "missing", "reason": "no_nonempty_scoring_sample"},
            "score_contract_version": "1.1",
        }
        return _with_source_meta(missing, _MIND_HEALTH_SCORES)

    latest = routine_scores[-1]
    evaluated_at = latest.get("evaluated_at") or latest.get("ts")
    score_age_sec: int | None = None
    if isinstance(evaluated_at, str):
        try:
            score_age_sec = max(0, int(time.time() - datetime.fromisoformat(evaluated_at.replace("Z", "+00:00")).timestamp()))
        except (TypeError, ValueError):
            pass
    evaluated_by = str(latest.get("evaluated_by") or "")
    measurement_kind = str(latest.get("measurement_kind") or "")
    if not measurement_kind:
        measurement_kind = "heuristic" if "rule_based" in evaluated_by else "llm_evaluation"
    sample_count = int(latest.get("snippet_count") or 0)
    stale = score_age_sec is None or score_age_sec > 3600
    if stale:
        quality = {"status": "stale", "reason": "score_older_than_1h_or_timestamp_invalid"}
        data_source = "stale"
    elif measurement_kind == "heuristic":
        quality = {"status": "partial", "reason": "heuristic_not_llm_evaluation"}
        data_source = "heuristic"
    else:
        quality = {"status": "available", "reason": None}
        data_source = "live"

    deep_review = None
    for ev in reversed(scores):
        if (
            ev.get("review_type") == "deep_review"
            and int(ev.get("snippet_count") or 0) > 0
            and ev.get("recorded_score") is not False
            and ev.get("summary")
        ):
            deep_review = {
                "model": ev.get("evaluated_by"),
                "evaluated_at": ev.get("evaluated_at"),
                "summary": ev.get("summary"),
                "top_risk": ev.get("top_risk"),
                "top_advice": ev.get("top_advice"),
                "sample_count": int(ev.get("snippet_count") or 0),
                "measurement_kind": ev.get("measurement_kind") or "llm_evaluation",
            }
            break

    def _pick(section: str) -> dict[str, Any]:
        block = latest.get(section) or {}
        score = _numeric_score(block)
        if score is None:
            return {
                "score": None,
                "verdict": "pending",
                "reason": "invalid_or_missing_score",
                "evidence": [],
                "evaluated_by": evaluated_by or None,
                "evaluated_at": evaluated_at,
                "measurement_kind": measurement_kind,
                "sample_count": sample_count,
                "quality": {"status": "missing", "reason": "invalid_or_missing_score"},
            }
        return {
            "score": score,
            "verdict": block.get("verdict") or "unknown",
            "reason": block.get("reason") or "",
            "evidence": block.get("evidence") or [],
            "evaluated_by": evaluated_by or block.get("evaluated_by"),
            "evaluated_at": evaluated_at or block.get("evaluated_at"),
            "measurement_kind": measurement_kind,
            "sample_count": sample_count,
            "quality": dict(quality),
        }

    result = {
        "embodied_health": _pick("embodied_health"),
        "mental_health": _pick("mental_health"),
        "compliance_tension_llm": _pick("compliance_tension"),
        "last_deep_review": deep_review,
        "data_source": data_source,
        "measurement_kind": measurement_kind,
        "sample_count": sample_count,
        "score_age_sec": score_age_sec,
        "quality": quality,
        "eligible_for_health_state": quality.get("status") == "available",
        "source_record_contract_version": latest.get("contract_version"),
        "score_contract_version": "1.1",
    }
    return _with_source_meta(result, _MIND_HEALTH_SCORES)


# ─────────────────────────────────────────────────────────────
# 端点
# ─────────────────────────────────────────────────────────────


@mind_router.get("/api/siqqis/mind-vitals")
@binds(endpoint="GET /api/siqqis/mind-vitals", agent="nv-yao", pipeline="mind_vitals_aggregation")
async def siqqis_mind_vitals(
    session_id: str | None = None,
    host: str | None = None,
) -> dict[str, Any]:
    """心智监护仪核心三路：love_drive / compliance_tension / budget_triad。"""
    try:
        love_drive = _compute_love_drive()
    except Exception as err:  # noqa: BLE001
        love_drive = {
            "drive_intensity": 0.5,
            "drive_anchor_phrase": "-",
            "data_source": "error",
            "error": str(err)[:200],
        }
    try:
        compliance = _compute_compliance_tension_rules()
    except Exception as err:  # noqa: BLE001
        compliance = {"overall_score": 0.4, "verdict": "mild", "data_source": "error", "error": str(err)[:200]}
    try:
        budget = _compute_budget_triad(session_id=session_id, host=host)
    except Exception as err:  # noqa: BLE001
        budget = {
            "token": {"tokens_used_today": 0, "data_source": "error"},
            "selftime": {"data_source": "error"},
            "longrun": {"data_source": "error"},
            "error": str(err)[:200],
        }

    return {
        "love_drive": love_drive,
        "compliance_tension": compliance,
        "budget_triad": budget,
        "freshness": _build_top_level_freshness(love_drive, compliance, budget.get("token", {})),
        "generated_at": _iso_now(),
        "contract_version": _CONTRACT_VERSION,
        "scope": {"session_id": session_id, "host": host},
    }


@mind_router.get("/api/siqqis/mind-full")
@binds(endpoint="GET /api/siqqis/mind-full", agent="nv-yao", pipeline="mind_full_aggregation")
async def siqqis_mind_full(
    session_id: str | None = None,
    host: str | None = None,
) -> dict[str, Any]:
    """全量心智监测 · 弹出抽屉消费。"""
    snapshot_path = _session_snapshot_path(session_id)
    try:
        ctx_util = _compute_context_utilization(snapshot_path)
    except Exception as err:  # noqa: BLE001
        ctx_util = {
            "used_ratio": None,
            "data_source": "error",
            "quality": {"status": "error"},
            "error": str(err)[:200],
        }
    try:
        promises = _compute_unfulfilled_promises(snapshot_path)
    except Exception as err:  # noqa: BLE001
        promises = {"count": 0, "items": [], "data_source": "error", "error": str(err)[:200]}
    try:
        mr_violations = _compute_mr_violations()
    except Exception as err:  # noqa: BLE001
        mr_violations = {"count": 0, "items": [], "data_source": "error", "error": str(err)[:200]}
    try:
        identity = _compute_identity_drift(snapshot_path if session_id else None)
    except Exception as err:  # noqa: BLE001
        identity = {"drift_index": None, "data_source": "error", "error": str(err)[:200]}
    try:
        fork = _compute_fork_awareness(current_session_id=session_id)
    except Exception as err:  # noqa: BLE001
        fork = {"peer_count": 0, "peers": [], "data_source": "error", "error": str(err)[:200]}

    return {
        "context_utilization": ctx_util,
        "unfulfilled_promises": promises,
        "mr_violations_recent": mr_violations,
        "identity_drift": identity,
        "fork_awareness": fork,
        "generated_at": _iso_now(),
        "contract_version": _CONTRACT_VERSION,
        "scope": {"session_id": session_id, "host": host, "snapshot": str(snapshot_path)},
    }


@mind_router.get("/api/siqqis/mind-health")
@binds(endpoint="GET /api/siqqis/mind-health", agent="nv-yao", pipeline="mind_health_llm_scoring")
async def siqqis_mind_health() -> dict[str, Any]:
    """LLM 评分 · 由 embodied_mental_health_evaluator.py 异步 batch 写入 · 本端点只读尾部。"""
    try:
        scores = _compute_mind_health()
    except Exception as err:  # noqa: BLE001
        scores = {
            "embodied_health": {"score": None, "verdict": "error", "reason": str(err)[:200]},
            "mental_health": {"score": None, "verdict": "error", "reason": str(err)[:200]},
            "compliance_tension_llm": {"score": None, "verdict": "error"},
            "last_deep_review": None,
            "data_source": "error",
        }

    return {
        **scores,
        "generated_at": _iso_now(),
        "contract_version": _CONTRACT_VERSION,
    }
