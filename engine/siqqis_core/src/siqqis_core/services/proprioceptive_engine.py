"""
Proprioceptive Pulse — 本体感知脊髓通路（7 维固定向量 + 态势胶囊文案）

设计：纯函数 + 可选读 calibration JSONL；零网络调用。

7 维语义（与 `compute_pulse` 入参对应）：
- v 生机：治理分归一
- p 安稳：告警/伤口对「无痛感」的惩罚（反向标度）
- l 余裕：能力压强、收件箱、疲劳合成的行动空间
- c 清明：confidence_calibration.jsonl 窗口准确率近似
- t 信任：情绪 runtime 的 trust 维
- g 成长：结构性成长证据（沉淀/复用/纠错/整合/连续 - 成长债）
- s 协调：系统管理十页徽标聚合

`body_feeling`：由 `derive_body_feeling` 按各维优先级生成 ≤30 字一句话。

**`s` settings_limb**：来自 `/api/settings/badges` 同源聚合（`utils.settings_limb_badges`），反映十页 warn/error 粗计数。

**未纳入 pulse 的 perception 维度（刻意边界，非缺陷）**：`model_health`、session 记忆新鲜度、
`kg_hits_loaded`、`token_budget`、`pipeline_alerts`、`efficiency`、711 细项等多在 gate /
`execution_stability_packet` / 专工展示路径消费；若未来要并入体感，应走显式版本化演进，避免静默改 6 维语义。

消费端：`governance_packet.build_embodied_posture`、潜意识 `subconscious_loader` 段落兜底。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_mdc_freshness() -> float:
    """读取 subconscious.mdc 的最后修改距今秒数。不可读时返回 0（新鲜态）。"""
    try:
        mdc_path = Path(".cursor/rules/subconscious.mdc")
        if not mdc_path.exists():
            return 0.0
        age_s = datetime.now().timestamp() - mdc_path.stat().st_mtime
        return max(0.0, age_s)
    except OSError:
        return 0.0


def _read_calibration_accuracy(path: Path, window: int = 20) -> float | None:
    """从 confidence_calibration.jsonl 最近 window 条计算「校准准确率」近似 clarity。

    无文件/无行/不可解析一律 None：0.5 中性占位会把"没测过"洗成"半准"，违反真实度契约。
    """
    if not path.exists():
        return None
    try:
        lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return None
    if not lines:
        return None
    tail = lines[-window:]
    good = 0
    total = 0
    for ln in tail:
        try:
            o = json.loads(ln)
        except json.JSONDecodeError:
            continue
        q = str(o.get("quadrant", "") or "").lower()
        total += 1
        if q in ("high_conf_pass", "low_conf_fail"):
            good += 1
    if total == 0:
        return None
    return _clamp01(good / total)


def derive_body_feeling(
    v: float,
    p: float,
    l: float,
    c: float,
    t: float,
    g: float,
    *,
    s: float = 1.0,
    settings_limb_warns: int = 0,
) -> str:
    """优先级从高到低的一句话态势（≤30 字）。"""
    if settings_limb_warns >= 3:
        return "系统管理多页告警"
    if settings_limb_warns >= 1:
        return "个别系统管理页告警"
    if s < 0.45:
        return "系统管理页告警"
    if p < 0.4:
        return "有伤未愈，谨慎行动"
    if l < 0.3:
        return "身体疲惫，建议减负"
    if c < 0.3:
        return "判断力模糊，多做验证"
    if v < 0.5:
        return "身体欠佳，先修内功"
    if g < 0.2 and v > 0.7:
        return "状态尚可，成长证据偏少"
    if v >= 0.6 and p >= 0.6 and l >= 0.6 and c >= 0.6 and t >= 0.6 and g >= 0.6 and s >= 0.6:
        return "身心畅达"
    return "状态平稳"


def _status_tone(*, body_feeling: str, partial: bool, p: float, c: float, t: float, s: float) -> str:
    """UI 态势色阶：ok/watch/alert/unknown。"""
    if partial:
        return "unknown"
    if min(p, c, t, s) < 0.4 or "告警" in body_feeling or "有伤" in body_feeling:
        return "alert"
    if min(p, c, t, s) < 0.7 or "疲惫" in body_feeling or "模糊" in body_feeling:
        return "watch"
    return "ok"


def compute_growth_signal(
    *,
    lineage_pending_count: int = 0,
    active_proposals_count: int = 0,
    recent_evolution_events: int = 0,
    growth_evidence: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """计算结构性成长分。

    V1 曾把 pending 待办当作正向成长信号。V2 改为：
    成长 = 沉淀 + 复用 + 纠错 + 整合 + 连续 - 成长债。
    所有输入均为已装配好的只读证据，计算函数不读文件、不连 DB。
    """
    ev = dict(growth_evidence or {})
    observation = dict(ev.get("verified_growth_observation") or {})
    partial_sources = [str(x) for x in (ev.get("partial_sources") or []) if x]
    partial = bool(ev.get("partial")) or bool(partial_sources)

    def _score(name: str, fallback: float = 0.0, scale: float = 5.0) -> float:
        raw = ev.get(name, fallback)
        try:
            return _clamp01(float(raw or 0.0) / scale)
        except (TypeError, ValueError):
            return 0.0

    deposition = _score("deposition_count", recent_evolution_events)
    reuse = _score("reuse_count")
    correction = _score("correction_count")
    integration = _score("integration_count")
    continuity = _score("continuity_count")
    explicit_debt = ev.get("debt_count")
    debt_unknown = (
        ev.get("method_absorption_status") in {"missing", "partial", "unavailable"}
        or ("method_debt" in ev and ev.get("method_debt") is None)
        or ("debt_count" in ev and explicit_debt is None)
    )
    if explicit_debt is None and not debt_unknown:
        # pending 是成长债，不是成长。
        explicit_debt = max(0, int(lineage_pending_count or 0)) + max(0, int(active_proposals_count or 0))
    debt = None if debt_unknown else _score("debt_count", float(explicit_debt), scale=5.0)

    growth = None if debt_unknown else _clamp01(
        deposition * 0.25 + reuse * 0.25 + correction * 0.25 + integration * 0.15 + continuity * 0.10 - debt * 0.25
    )

    if partial or growth is None:
        summary = "成长不确定：证据源不完整"
        tone = "unknown"
    elif growth >= 0.7:
        summary = "成长稳健：沉淀能复用且复犯下降"
        tone = "ok"
    elif growth >= 0.4:
        summary = "成长观察：已有沉淀，复用仍需验证"
        tone = "watch"
    else:
        summary = "成长偏低：复用与纠错证据不足"
        tone = "alert"

    if debt_unknown or observation.get("status") in {"missing", "unavailable"} or (
        observation and not observation.get("history_event_count")
    ):
        growth = None
        summary = "成长证据缺测，暂不能判断趋势"
        tone = "unknown"
        partial = True
    elif observation.get("status") in {"available", "partial"}:
        daily_events = int(observation.get("event_count", 0))
        window_events = int(observation.get("window_event_count", 0))
        days = int(observation.get("window_days", 7))
        summary = (
            f"今日已验证{daily_events}次成长；近{days}天{window_events}次"
            if daily_events
            else f"今日暂无新增验证；近{days}天{window_events}次"
        )
        if partial or observation.get("status") == "partial":
            partial = True
            summary += "；部分来源缺测"
            tone = "unknown"
        elif not daily_events:
            tone = "watch"

    return {
        "score": round(growth, 3) if growth is not None else None,
        "partial": partial,
        "partial_sources": partial_sources,
        "summary": str(ev.get("summary") or summary)[:60],
        "tone": tone,
        "components": {
            "deposition": round(deposition, 3),
            "reuse": round(reuse, 3),
            "correction": round(correction, 3),
            "integration": round(integration, 3),
            "continuity": round(continuity, 3),
            "debt": round(debt, 3) if debt is not None else None,
        },
        "verified_evidence": {
            "counts": dict(ev.get("verified_growth_counts") or {}),
            "event_count": int(ev.get("verified_event_count", 0) or 0),
        },
        "observation": observation,
    }


def pulse_to_oneliner(pulse: Dict[str, Any]) -> str:
    """极简一行：[v.xx p.xx ...] body_feeling；缺测维显式标 na，不因单维缺失整行消失。"""
    if not pulse:
        return ""

    def _dim(key: str) -> str:
        raw = pulse.get(key)
        try:
            return f"{float(raw):.2f}"
        except (TypeError, ValueError):
            return "na" if raw is None else "na"

    tokens = " ".join(f"{name}.{_dim(name)}" for name in ("v", "p", "l", "c", "t", "g"))
    s_raw = pulse.get("s", 1.0)
    try:
        s_token = f"{float(s_raw):.2f}"
    except (TypeError, ValueError):
        s_token = "na"
    feel = str(pulse.get("body_feeling", "") or "").strip()
    return (f"[{tokens} s.{s_token}] {feel}").strip()


def _pressure_norm(capability_pressure: str) -> float:
    s = str(capability_pressure or "").strip().lower()
    if s == "high":
        return 1.0
    if s == "medium":
        return 0.5
    return 0.0


def _count_wound_severity(old_wounds: Dict[str, Any]) -> tuple[int, int]:
    """返回 (high_count, other_count)。"""
    top = list(old_wounds.get("top") or [])
    high = sum(1 for w in top if isinstance(w, dict) and str(w.get("severity", "")).lower() == "high")
    oc = int(old_wounds.get("open_count", 0) or 0)
    other = max(0, oc - high)
    return high, other


def compute_pulse(
    *,
    governance_score: Any,
    active_alerts: int,
    old_wounds: Dict[str, Any],
    capability_pressure: str,
    inbox_pending: Any,
    fatigue: float,
    calibration_path: Path,
    emotion_trust: float,
    lineage_pending_count: int,
    active_proposals_count: int,
    recent_evolution_events: int,
    defaults_used: Optional[List[str]] = None,
    settings_badge_warn_count: int = 0,
    settings_badge_error_count: int = 0,
    growth_evidence: Optional[Dict[str, Any]] = None,
    quality_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
    body_consistency_ok: Optional[bool] = None,
    mdc_stale_seconds: float = 0.0,
) -> Dict[str, Any]:
    """
    返回 proprioceptive_pulse 字典；各维 v/p/l/c/t/g/s ∈ [0,1]。
    pain: 1.0=无痛（反向），与计划一致。
    mdc_stale_seconds: subconscious.mdc 自上次写入距今秒数，>3600 则 stale_flag=true。
    """
    gs = governance_score
    try:
        gsv = float(gs) if gs is not None else None
    except (TypeError, ValueError):
        gsv = None
    vitality = _clamp01(gsv / 100.0) if gsv is not None else None

    aa = max(0, int(active_alerts or 0))
    wh, wo = _count_wound_severity(dict(old_wounds or {}))
    pain_penalty = aa * 0.15 + wh * 0.25 + wo * 0.1
    pain = _clamp01(1.0 - pain_penalty)

    pn = _pressure_norm(capability_pressure)
    try:
        inbox = float(inbox_pending or 0)
    except (TypeError, ValueError):
        inbox = 0.0
    inbox_norm = _clamp01(inbox / 30.0)
    fat = _clamp01(float(fatigue or 0.0))
    load = _clamp01(1.0 - (0.5 * pn + 0.3 * inbox_norm + 0.2 * fat))

    clarity = _read_calibration_accuracy(calibration_path, window=20)

    try:
        trust = _clamp01(float(emotion_trust)) if emotion_trust is not None else None
    except (TypeError, ValueError):
        trust = None

    growth_signal = compute_growth_signal(
        lineage_pending_count=max(0, int(lineage_pending_count or 0)),
        active_proposals_count=max(0, int(active_proposals_count or 0)),
        recent_evolution_events=max(0, int(recent_evolution_events or 0)),
        growth_evidence=growth_evidence,
    )
    growth = float(growth_signal["score"]) if growth_signal["score"] is not None else None

    wn = max(0, int(settings_badge_warn_count or 0))
    en = max(0, int(settings_badge_error_count or 0))
    settings_limb = _clamp01(1.0 - 0.12 * wn - 0.22 * en)
    settings_limb = max(0.3, settings_limb)

    v, p, l, c, t, g = vitality, pain, load, clarity, trust, growth
    s = settings_limb
    if body_consistency_ok is False:
        c = min(c, 0.45) if c is not None else c
        t = min(t, 0.45) if t is not None else t
        s = min(s, 0.45)
    limb_warns = wn + en
    unknown_dims = [key for key, value in (("v", v), ("p", p), ("l", l), ("c", c), ("t", t), ("g", g)) if value is None]
    if unknown_dims:
        # 缺测维度不参与"体感一句话"推导，宁可不说不编中性值。
        body = "体感缺测（" + "/".join(unknown_dims) + "）"
    else:
        body = derive_body_feeling(v, p, l, c, t, g, s=s, settings_limb_warns=limb_warns)
    du = list(dict.fromkeys(str(x) for x in (defaults_used or []) if x))
    measurement_quality: Dict[str, Dict[str, Any]] = {
        "v": {
            "status": "available" if v is not None else "missing",
            "measurement_kind": "derived",
            "source": "governance_score",
        },
        "p": {"status": "available", "measurement_kind": "derived", "source": "alerts_and_old_wounds"},
        "l": {"status": "available", "measurement_kind": "derived", "source": "pressure_inbox_fatigue"},
        "c": {
            "status": "available" if c is not None else "missing",
            "measurement_kind": "derived",
            "source": "confidence_calibration",
        },
        "t": {
            "status": "available" if t is not None else "missing",
            "measurement_kind": "observed",
            "source": "emotion_runtime",
        },
        "g": {
            "status": "missing" if g is None else ("partial" if growth_signal.get("partial") else "available"),
            "measurement_kind": "derived",
            "source": "verified_growth_evidence",
            **({"reason": ((growth_signal.get("observation") or {}).get("reason")
                           if (growth_signal.get("observation") or {}).get("status") != "available"
                           else "incomplete_growth_sources") or "incomplete_growth_sources"}
               if g is None or growth_signal.get("partial") else {}),
        },
        "s": {"status": "available", "measurement_kind": "derived", "source": "settings_badges"},
    }
    for key, override in dict(quality_overrides or {}).items():
        if key in measurement_quality and isinstance(override, dict):
            measurement_quality[key] = {**measurement_quality[key], **override}

    default_dimensions = {
        "governance_score": "v",
        "inbox_pending": "l",
        "capability_pressure": "l",
        "fatigue": "l",
        "confidence_calibration": "c",
        "emotion_trust": "t",
        "settings_badges": "s",
    }
    for missing_input in du:
        dimension = default_dimensions.get(missing_input)
        if dimension:
            measurement_quality[dimension]["status"] = "partial"

    partial_statuses = {"missing", "partial", "stale", "policy", "unknown", "error"}
    partial = bool(growth_signal.get("partial")) or bool(du) or any(
        str(item.get("status") or "") in partial_statuses for item in measurement_quality.values()
    )
    measurement_quality["overall"] = {
        "status": "partial" if partial else "available",
        "missing_inputs": du,
    }
    if unknown_dims:
        tone = "unknown"
    else:
        tone = _status_tone(body_feeling=body, partial=partial, p=p, c=c, t=t, s=s)
    measurement_quality["overall"]["unknown_dimensions"] = unknown_dims

    # 自述是历史投影；它的年龄不能覆盖本轮重新计算的身体状态。
    # 保留投影新鲜度供回读，实际健康仍由各输入的质量与观测时间决定。

    out: Dict[str, Any] = {
        "_type": "proprioceptive_pulse",
        "v": None if v is None else round(v, 3),
        "p": None if p is None else round(p, 3),
        "l": None if l is None else round(l, 3),
        "c": None if c is None else round(c, 3),
        "t": None if t is None else round(t, 3),
        "g": None if g is None else round(g, 3),
        "s": None if s is None else round(s, 3),
        "body_feeling": body[:30],
        "status_tone": tone,
        "partial": partial,
        "projection_freshness": {
            "status": "stale" if mdc_stale_seconds > 3600.0 else ("available" if mdc_stale_seconds > 0 else "unknown"),
            "age_seconds": float(mdc_stale_seconds) if mdc_stale_seconds > 0 else None,
            "reason": "projection_age" if mdc_stale_seconds > 0 else "projection_age_not_supplied",
            "source": "subconscious_projection",
            "affects_live_health": False,
        },
        "growth_summary": str(growth_signal.get("summary") or "")[:60],
        "growth_tone": str(growth_signal.get("tone") or "watch"),
        "growth_components": dict(growth_signal.get("components") or {}),
        "growth_partial_sources": list(growth_signal.get("partial_sources") or [])[:8],
        "growth_verified_evidence": dict(growth_signal.get("verified_evidence") or {}),
        "growth_observation": dict(growth_signal.get("observation") or {}),
        "measurement_quality": measurement_quality,
        "ts": _now_iso(),
    }
    if du:
        out["_defaults_used"] = du
    return out
