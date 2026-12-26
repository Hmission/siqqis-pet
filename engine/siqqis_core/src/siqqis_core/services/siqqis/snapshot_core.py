"""
SIQQIS_CORE Siqqis snapshot builders (SIQQIS_CORE-only bundle SSOT).

Extracted from api/settings_siqqis_core.py for use when api/** is absent from the release bundle.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import time
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

from fastapi import Request

from utils.env_bootstrap import bootstrap as _bootstrap

_bootstrap(verbose=False)
from utils.siqqis_data_sources import (
    choose_freshest_path,
    candidate_paths,
    freshness_tier,
    source_meta,
)
from utils.storage_roots import get_local_data_root


def _get_hot_data_root_for_pick() -> Path:
    """为 _pick_data 提供热数据根路径给 candidate_paths/choose_freshest_path。

    热盘真实布局是 _hot_data/data/<域>/…（与 get_king_evolution_root=ensure_hot_dir("data/king_evolution") 同构）；
    旧版直返 _hot_data 导致 joinpath("king_evolution",…) 永远缺一层 data → 候选全 miss →
    heartbeat/kernel_judgment 等仅存在于热根的观测文件被读成不存在（北极星 daemon_status=unknown 根因）。
    """
    from utils.storage_roots import get_hot_data_root
    return get_hot_data_root() / "data"


_SERVER_START_TIME = time.time()
BASE_DIR = Path(__file__).resolve().parents[5]
_DATA_ROOT = get_local_data_root()  # ADR-0165: siqqis 运行时指标走本地磁盘，不走 NAS
_LOCAL_DATA = BASE_DIR / "data"
_HOT_DATA = _get_hot_data_root_for_pick()
POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"


def _safe_read_json(path: Path) -> dict:
    from siqqis_core.services.kernel_orrery_service import _safe_read_json as service_safe_read_json

    return service_safe_read_json(path)


def _safe_read_jsonl(path: Path, tail: int = 0) -> list:
    from siqqis_core.services.kernel_orrery_service import _safe_read_jsonl as service_safe_read_jsonl

    return service_safe_read_jsonl(path, tail=tail)


def _count_jsonl_lines(path: Path) -> int:
    from siqqis_core.services.kernel_orrery_service import _count_jsonl_lines as service_count_jsonl_lines

    return service_count_jsonl_lines(path)


def _compute_node_health() -> Dict[str, Dict[str, Any]]:
    from siqqis_core.services.kernel_orrery_service import compute_node_health

    return compute_node_health()


def _build_capability_genome() -> dict:
    from siqqis_core.services.kernel_orrery_service import build_capability_genome

    return build_capability_genome()


_NAS_STAT_TIMEOUT_SEC = float(os.getenv("SIQQIS_NAS_STAT_TIMEOUT_SEC", "3") or "3")


def _pick_data(*rel_parts: str) -> Path:
    """选择最新数据路径，带 NAS stat 超时保护。
    超时时降级到本地 data/ 副本，避免 SMB 拥堵阻塞请求链。
    
    ADR-0165: 候选列表增加 _hot_data（三级路径：NAS > local > hot）。
    choose_freshest_path 按 mtime + size 排序选最新者。
    """
    from utils.siqqis_data_sources import candidate_paths as _cp
    
    def _choose() -> Path:
        cands = _cp(_DATA_ROOT, _LOCAL_DATA, *rel_parts, hot_data_root=_HOT_DATA)
        existing: list[tuple[float, int, Path]] = []
        for path in cands:
            if not path.exists():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            existing.append((float(stat.st_mtime), int(stat.st_size), path))
        if not existing:
            return cands[0]
        existing.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return existing[0][2]
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as _ex:
        future = _ex.submit(_choose)
        try:
            return future.result(timeout=_NAS_STAT_TIMEOUT_SEC)
        except (concurrent.futures.TimeoutError, Exception):
            # 降级：跳过 NAS，直接返回本地副本
            local_path = Path(_LOCAL_DATA).joinpath(*rel_parts)
            return local_path


def _read_latest_check() -> dict:
    return _safe_read_json(_pick_data("governance", "latest_check.json"))


def _load_embodied_rollout_policy() -> dict:
    from siqqis_core.services.emotion_engine import load_emotion_rollout_policy

    return load_emotion_rollout_policy(POLICY_FILE)


def _latest_execution_stability_check() -> dict:
    latest_check_path = _pick_data("governance", "latest_check.json")
    report = _safe_read_json(latest_check_path)
    checks = report.get("checks") or []
    meta = source_meta(latest_check_path, Path(_DATA_ROOT), _LOCAL_DATA)
    for item in checks:
        if isinstance(item, dict) and item.get("check") == "chain_execution_stability":
            payload = dict(item)
            payload["_report_timestamp"] = report.get("timestamp", "")
            payload["_source_meta"] = meta
            return payload
    if report:
        return {"_source_meta": meta}
    return {}


def _active_snapshot_source_meta() -> dict:
    """Expose active_snapshot.md as a separate freshness layer.

    The file is a session projection, not a live gate signal. Keeping its
    header age beside filesystem age lets the UI explain stale carry-over
    without pretending the pulse is realtime.
    """
    path = _pick_data("session_context", "active_snapshot.md")
    meta = source_meta(path, Path(_DATA_ROOT), _LOCAL_DATA)
    meta["freshness_tier"] = freshness_tier(meta.get("source_age_sec"))
    meta["label"] = "active_snapshot"
    if not meta.get("source_exists"):
        return meta
    try:
        first_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:3]
    except OSError:
        return meta
    header = first_lines[0] if first_lines else ""
    focus = ""
    for line in first_lines:
        if line.startswith("focus:"):
            focus = line.split(":", 1)[1].strip()[:160]
            break
    try:
        import re as _re

        age_m = _re.search(r"\bage=(\d+)s\b", header)
        resume_m = _re.search(r"\bresume=(true|false)\b", header, _re.IGNORECASE)
        epoch_m = _re.search(r"\bepoch=([0-9a-f]+)", header, _re.IGNORECASE)
        if age_m:
            meta["snapshot_header_age_sec"] = int(age_m.group(1))
        if resume_m:
            meta["resume"] = resume_m.group(1).lower() == "true"
        if epoch_m:
            meta["epoch"] = epoch_m.group(1)[:16]
    except Exception:
        pass
    if focus:
        meta["focus"] = focus
    return meta


def _subconscious_pulse_source_meta() -> dict:
    path = BASE_DIR / ".cursor" / "rules" / "subconscious.mdc"
    meta = source_meta(path, Path(_DATA_ROOT), _LOCAL_DATA)
    meta["freshness_tier"] = freshness_tier(meta.get("source_age_sec"))
    meta["label"] = "subconscious_pulse"
    return meta


def _latest_session_memory_stability() -> str:
    base = _DATA_ROOT / "session_memory"
    if not base.exists():
        return _latest_cursor_session_projection()
    try:
        files = sorted(base.glob("*/*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return _latest_cursor_session_projection()
    for path in files[:10]:
        try:
            lines = [
                line.strip()
                for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
                if "稳:" in line
            ]
        except OSError:
            continue
        if lines:
            return lines[-1][:160]
    return _latest_cursor_session_projection()


def _latest_cursor_session_projection() -> str:
    today_path = BASE_DIR / "docs" / "_cursor_session" / f"{date.today().isoformat()}.md"
    if not today_path.exists():
        return ""
    try:
        content = today_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

    rows = []
    for line in content.splitlines():
        line = line.strip()
        if line.startswith("|") and not line.startswith("|时间") and not line.startswith("|---"):
            parts = [part.strip() for part in line.split("|") if part.strip()]
            if len(parts) >= 4:
                rows.append(parts)
    if not rows:
        return ""
    latest = rows[-1]
    summary = latest[1][:80]
    status = latest[3]
    return f"{latest[0]} {summary} [status:{status}]"


def _latest_session_context_stability() -> str:
    path = BASE_DIR / ".cursor" / "rules" / "session-context.mdc"
    if not path.exists():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    for line in text.splitlines():
        if "execution_stability" in line or "执行稳定性" in line:
            return line.strip()[:160]
    return ""


def _active_lock_names(locks: dict | None) -> List[str]:
    lock_map = locks or {}
    return [name for name in ("confirm", "drift", "sovereignty") if lock_map.get(name)]


def _display_execution_stability_risks(latest: dict | None, limit: int = 3) -> List[str]:
    snapshot = latest or {}
    return [
        str(item)
        for item in (snapshot.get("top_risk_labels") or snapshot.get("top_risks") or [])[: max(1, int(limit))]
        if str(item).strip()
    ]


def _fallback_embodied_posture(latest: dict, active_locks: List[str], exec_permission: str) -> dict:
    risk_labels = _display_execution_stability_risks(latest, 3)
    short_risk_labels = risk_labels[:2]
    bottleneck = ""
    for item in latest.get("top_risks") or []:
        item_str = str(item)
        if "bottleneck:" in item_str:
            bottleneck = item_str[:120]
            break
    if exec_permission == "blocked":
        emotion_label = "guarded_blocked"
        intensity = 0.92
    elif bottleneck:
        emotion_label = "wounded_but_movable"
        intensity = 0.72
    else:
        emotion_label = "stable_committed"
        intensity = 0.42
    return {
        "schema_version": "embodied-1.v1",
        "love_core": {
            "state": "serve_dawang_long_term_success",
            "summary": "守大王长期成功、守真实、守系统持续演化",
            "source": "execution_stability_fallback",
        },
        "emotion_posture": {
            "label": emotion_label,
            "intensity": intensity,
            "signals": risk_labels,
            "signal_labels": risk_labels,
        },
        "self_mirror": {
            "selected_mirror": str(latest.get("selected_mirror", "") or "pending"),
            "source": str(latest.get("selected_mirror_source", "") or "fallback"),
            "subconscious_loaded": bool(latest.get("selected_mirror")),
        },
        "recovery_status": {
            "status": "blocked" if active_locks else ("degraded_but_available" if bottleneck else "stable"),
            "exec_permission": exec_permission,
            "active_locks": active_locks,
            "needs_recovery": bool(active_locks) or bool(bottleneck),
        },
        "old_wounds": {
            "open_count": 0,
            "top": [],
        },
        "cerebellum_loop": {
            "health": "degraded_but_available" if bottleneck else "stable",
            "preferred_preprocessor": "",
            "model_profile": str(latest.get("model_profile", "") or ""),
            "latency_hint": "watch_cost_bottleneck" if bottleneck else "steady",
            "evidence": bottleneck,
        },
        "specialist_projection": {
            "specialist_id": str(latest.get("owner_agent", "") or "unknown"),
            "mode": "",
            "posture_biases": ["generalist_support", "scope_control"],
            "recommended_next": "",
        },
        "emotion_state": {
            "subject_id": "session:fallback:unknown",
            "state_version": "emotion-state.v1",
            "dimensions": {
                "urgency": 0.50,
                "curiosity": 0.00,
                "commitment": 0.50,
                "fatigue": 0.00,
                "trust": 0.50,
            },
            "sample_count": 0,
            "stability_score": 0.50,
            "last_event_type": "",
        },
        "situational_activation": {
            "label": emotion_label,
            "intensity": intensity,
            "axis": "pressure" if bottleneck else "calm",
            "drivers": short_risk_labels,
            "driver_labels": short_risk_labels,
        },
        "emotion_bias": {
            "mode": "balanced",
            "biases": ["prefer_verified_path"],
            "risk_tone": "steady",
            "delegation_tone": "verify_first",
            "ttl": "current_route",
        },
        "emotion_policy": {
            "enabled": True,
            "phase": "gray",
            "emotion_bias_enabled": True,
            "emotion_projection_enabled": False,
            "emotion_learning_enabled": False,
        },
        "latest_event": {
            "event_type": "fallback_snapshot",
            "phase": "dashboard",
            "signals": short_risk_labels,
            "signal_labels": short_risk_labels,
            "state_delta": {
                "urgency": 0.0,
                "curiosity": 0.0,
                "commitment": 0.0,
                "fatigue": 0.0,
                "trust": 0.0,
            },
        },
    }


def apply_confidence_pulse_overlay(pulse: Dict[str, Any]) -> Dict[str, Any]:
    """置信/自信任叠层：仅经校准证据 available 才写数值，否则置 null 并标 missing。

    旧实现直调 `read_confidence_trust_for_pulse()`（缺数据即返默认满格），会把上游
    诚实缺测重新洗成 1.0，属真实度契约禁止的二次洗白。
    """
    out = dict(pulse)
    quality = dict(out.get("measurement_quality") or {})
    try:
        from scripts.agent.agent_confidence_loop import read_confidence_trust_observation

        observation = read_confidence_trust_observation()
    except Exception:
        observation = {}
    # 读口契约是 {confidence:{...}, trust:{...}} 嵌套；按顶层 status/sample_count 取
    # 会恒判 unknown，把"样本不足/纯策略默认"这类可复核缺测原因抹成黑箱，
    # 且校准样本够格时也点不亮 c/t。
    conf = observation.get("confidence") if isinstance(observation.get("confidence"), dict) else {}
    trust = observation.get("trust") if isinstance(observation.get("trust"), dict) else {}
    confidence_ok = str(conf.get("status") or "") == "available" and conf.get("value") is not None
    trust_ok = str(trust.get("status") or "") == "available" and trust.get("value") is not None
    out["c"] = round(max(0.0, min(1.0, float(conf["value"]))), 3) if confidence_ok else None
    out["t"] = round(max(0.0, min(1.0, float(trust["value"]))), 3) if trust_ok else None
    if trust_ok:
        out["trust_policy"] = "calibrated_observation"
    else:
        out["trust_policy"] = f"confidence_overlay_{trust.get('status') or 'unknown'}"
    for key, metric, ok in (("c", conf, confidence_ok), ("t", trust, trust_ok)):
        previous = quality.get(key) if isinstance(quality.get(key), dict) else {}
        entry = {
            **previous,
            "status": "available" if ok else str(metric.get("status") or "unknown"),
            "source": "confidence_trust_observation",
            "evidence": "confidence_overlay",
            "sample_count": metric.get("sample_count"),
            "measurement_kind": metric.get("measurement_kind"),
        }
        if key == "t":
            entry["policy"] = metric.get("policy")
        quality[key] = entry
    out["measurement_quality"] = quality
    out["_confidence_overlay_available"] = bool(confidence_ok or trust_ok)

    return _reconcile_pulse_narrative(out)


def _reconcile_pulse_narrative(pulse: Dict[str, Any]) -> Dict[str, Any]:
    """数值与叙述同源：任何一维读数或质量档变了，body/partial/tone 必须一起重算。

    实测两处自相矛盾读数（同一病族，相隔一站）：
    ① c/t 已被 20 个真样本点亮，却仍写 `unknown_dimensions=["t"]`、`body_feeling=体感缺测（t）`、
      `status_tone=unknown`；② 修好①之后，下游把 v 改标 `governance_score_live/partial`，
      又留下 `partial=False` 而 v=partial。故重算收成一个函数，叠层与 live 覆盖两处都调。
    引擎不可用时原样返回（判不了就不判，不拿异常当无问题）。
    """
    out = dict(pulse)
    quality = dict(out.get("measurement_quality") or {})
    try:
        from siqqis_core.services.proprioceptive_engine import _status_tone, derive_body_feeling

        dims = ("v", "p", "l", "c", "t", "g")
        unknown = [k for k in dims if out.get(k) is None]
        overall = dict(quality.get("overall") or {})
        # 只有"每一维都 available"才算完整：逐个状态白名单会漏掉 insufficient 等新判型
        # （负对照实测抓到过一次把 incomplete 读成 available 的写法）。
        partial = bool(unknown) or bool(out.get("growth_partial_sources")) or any(
            str((quality.get(k) or {}).get("status") or "") != "available" for k in dims + ("s",)
        )
        overall["unknown_dimensions"] = unknown
        overall["status"] = "partial" if partial else "available"
        quality["overall"] = overall
        out["measurement_quality"] = quality
        tone_ready = not unknown and isinstance(out.get("s"), (int, float))
        if unknown:
            out["body_feeling"] = ("体感缺测（" + "/".join(unknown) + "）")[:30]
            out["status_tone"] = "unknown"
        else:
            if str(out.get("body_feeling") or "").startswith("体感缺测"):
                # 原句是"因为缺测所以不说话"；现在七维齐了，必须换成真实态势自述
                out["body_feeling"] = derive_body_feeling(
                    float(out["v"]), float(out["p"]), float(out["l"]),
                    float(out["c"]), float(out["t"]), float(out["g"]),
                    s=float(out["s"]),
                )[:30]
            if tone_ready:
                # 判型也要跟着重算：实测上游带着 t=partial/partial=True/tone=unknown 进来，
                # 叠层把 t 点成 available 后只改了 partial，tone 却停在 unknown。
                out["status_tone"] = _status_tone(
                    body_feeling=str(out.get("body_feeling") or ""), partial=partial,
                    p=float(out["p"]), c=float(out["c"]), t=float(out["t"]), s=float(out["s"]),
                )
        out["partial"] = partial
    except Exception:  # noqa: BLE001 - 引擎不可用时保留上游读数，不拿判不了当判过了
        return out
    return out


def _fallback_proprioceptive_pulse(
    latest: dict,
    embodied_posture: dict,
    exec_permission: str,
) -> dict:
    """Derive a best-effort proprioceptive pulse when snapshot lacks one.

    Tries the full ``compute_pulse`` path first (reads calibration file,
    agent_state confidence/trust, evolution lineage counts) so that the
    dashboard reflects real signals even when no daemon snapshot exists.
    Falls back to lightweight heuristics only on import failure.
    """
    try:
        from siqqis_core.services.proprioceptive_engine import compute_pulse

        cal_path = _pick_data("governance", "confidence_calibration.jsonl")

        gov_score: int | None = None
        try:
            lc = _safe_read_json(_pick_data("governance", "latest_check.json"))
            raw_score = lc.get("governance_score")
            gov_score = int(raw_score) if raw_score is not None else None
        except Exception:
            gov_score = None

        wounds = embodied_posture.get("old_wounds") or {}
        open_count = int(wounds.get("open_count", 0) or 0)
        active_alerts = open_count

        emotion_state = embodied_posture.get("emotion_state") or {}
        dims = emotion_state.get("dimensions") or {}
        fatigue_f = float(dims.get("fatigue", 0.0) or 0.0)

        # 默认策略值（1.0 满格）不得冒充经校准实测；证据不足即缺测。
        trust_f: float | None = None
        confidence_override = None
        fallback_defaults_used: list[str] = []
        try:
            from scripts.agent.agent_confidence_loop import read_confidence_trust_observation

            observation = read_confidence_trust_observation()
            conf = observation.get("confidence") if isinstance(observation.get("confidence"), dict) else {}
            trust = observation.get("trust") if isinstance(observation.get("trust"), dict) else {}
            if str(conf.get("status") or "") == "available" and conf.get("value") is not None:
                confidence_override = float(conf["value"])
            if str(trust.get("status") or "") == "available" and trust.get("value") is not None:
                trust_f = float(trust["value"])
            if trust_f is None:
                raw_trust = dims.get("trust")
                sample_count = int(emotion_state.get("sample_count", 0) or 0)
                if raw_trust is not None and sample_count > 0:
                    trust_f = float(raw_trust)
        except Exception:
            trust_f = None
        if trust_f is None:
            fallback_defaults_used.append("emotion_trust")

        lineage_n, rules_n, rev_n = 0, 0, 0
        try:
            from scripts.agent.evolution_lineage import list_pending_lineage_brief

            lineage_n = len(list_pending_lineage_brief(limit=80))
        except Exception:
            pass
        ev_path = _pick_data("governance", "evolve_session_events.jsonl")
        try:
            if ev_path.exists():
                lines = [ln for ln in ev_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                rev_n = min(len(lines), 5)
        except Exception:
            pass

        cap_pl = ""
        inbox_pending = 0
        try:
            inbox_pending = int(latest.get("inbox_pending", 0) or 0)
        except (TypeError, ValueError):
            pass

        pulse = compute_pulse(
            governance_score=gov_score,
            active_alerts=active_alerts,
            old_wounds={"open_count": open_count, "top": list((wounds.get("top") or []))},
            capability_pressure=cap_pl,
            inbox_pending=inbox_pending,
            fatigue=fatigue_f,
            calibration_path=cal_path,
            emotion_trust=trust_f,
            lineage_pending_count=lineage_n,
            active_proposals_count=rules_n,
            recent_evolution_events=rev_n,
            defaults_used=["dashboard_fallback_full", *fallback_defaults_used],
        )
        if confidence_override is not None:
            pulse = dict(pulse)
            pulse["c"] = round(max(0.0, min(1.0, confidence_override)), 3)
        pulse["_source"] = "dashboard_fallback_full"
        return pulse
    except Exception:
        pass

    from siqqis_core.services.proprioceptive_engine import derive_body_feeling

    gov_score = 0
    try:
        lc = _safe_read_json(_pick_data("governance", "latest_check.json"))
        gov_score = int(lc.get("governance_score", 0) or 0)
    except Exception:
        pass
    v = max(0.0, min(1.0, gov_score / 100.0)) if gov_score else 0.5
    wounds = embodied_posture.get("old_wounds") or {}
    open_count = int(wounds.get("open_count", 0) or 0)
    p = max(0.0, min(1.0, 1.0 - open_count * 0.15))
    l_val = 0.8 if exec_permission != "blocked" else 0.3
    emotion_state = embodied_posture.get("emotion_state") or {}
    dims = emotion_state.get("dimensions") or {}
    t = float(dims.get("trust", 0.5) or 0.5)
    c = max(0.0, min(1.0, float(dims.get("commitment", 0.5) or 0.5)))
    g = 0.5
    body = derive_body_feeling(v, p, l_val, c, t, g, s=1.0, settings_limb_warns=0)
    return {
        "_type": "proprioceptive_pulse",
        "v": round(v, 3),
        "p": round(p, 3),
        "l": round(l_val, 3),
        "c": round(c, 3),
        "t": round(t, 3),
        "g": round(g, 3),
        "s": 1.0,
        "body_feeling": body[:30],
        "_source": "dashboard_fallback",
    }


def _build_execution_stability_view() -> dict:
    check = _latest_execution_stability_check()
    source_meta_info = check.get("_source_meta") if isinstance(check.get("_source_meta"), dict) else {}
    snapshot_age_sec = source_meta_info.get("source_age_sec")
    snapshot_freshness_tier = freshness_tier(snapshot_age_sec)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    freshness_sources = {
        "gate_live": {
            "label": "gate_live",
            "generated_at": generated_at,
            "freshness_tier": "live",
            "note": "current request projection; not the active_snapshot writer",
        },
        "execution_stability_snapshot": {
            **source_meta_info,
            "label": "execution_stability_snapshot",
            "freshness_tier": snapshot_freshness_tier,
        },
        "active_snapshot": _active_snapshot_source_meta(),
        "subconscious_pulse": _subconscious_pulse_source_meta(),
    }
    has_snapshot = bool(check)
    latest = check.get("latest") or {}
    locks = dict(latest.get("locks") or {})
    active_locks = _active_lock_names(locks)
    status = str(check.get("status", "warn") or "warn")
    exec_permission = str(latest.get("exec_permission", "") or ("allow" if not has_snapshot else "unknown"))
    top_risks = _display_execution_stability_risks(latest, 3)
    if not has_snapshot:
        top_risks = ["governance.latest_check 尚未产出 execution_stability 快照"]
    evidence = {
        "governance": (
            f"chain_execution_stability={status}" if has_snapshot else "latest_check 未产出 chain_execution_stability"
        ),
        "patrol": "PATROL-6 同源消费 governance_health_check",
        "session_memory": _latest_session_memory_stability() or "暂无短记忆稳定性后缀",
        "session_context": _latest_session_context_stability() or "暂无跨会话稳定性摘要",
        "source": str(check.get("source", "fallback") or "fallback"),
        "source_path_kind": source_meta_info.get("source_path_kind", "unknown"),
    }
    if not has_snapshot:
        suggested_actions = [
            "先补一轮 governance health check，让 execution_stability 正式入快照。",
            "在快照补齐前，当前页面按观察态展示，不据此做强结论。",
        ]
    elif exec_permission == "blocked":
        suggested_actions = [
            "先解除阻断锁，再继续执行智能链动作。",
            "优先查看治理详情与最近执行链，确认阻断主因。",
        ]
    elif status == "warn":
        suggested_actions = [
            "先处理风险项，再决定是否继续推进重任务。",
            "查看最近短记忆与巡检证据，确认是否是暂态告警。",
        ]
    else:
        suggested_actions = [
            "当前可继续执行，建议优先沿用现有镜像与低成本预处理链。",
            "如需重任务，先复核最近治理与记忆摘要是否仍一致。",
        ]
    embodied_posture = dict(latest.get("embodied_posture") or {})
    if not embodied_posture:
        embodied_posture = _fallback_embodied_posture(latest, active_locks, exec_permission)
    if "proprioceptive_pulse" not in embodied_posture:
        embodied_posture["proprioceptive_pulse"] = _fallback_proprioceptive_pulse(
            latest,
            embodied_posture,
            exec_permission,
        )
    pulse = dict(embodied_posture.get("proprioceptive_pulse") or {})
    pulse = apply_confidence_pulse_overlay(pulse)
    live_overlay_available = pulse.pop("_confidence_overlay_available", False)
    try:
        live_gov = _read_latest_check().get("governance_score")
        if live_gov is not None:
            try:
                gov_v = round(max(0.0, min(1.0, float(live_gov) / 100.0)), 3)
                quality = dict(pulse.get("measurement_quality") or {})
                quality["v"] = {
                    **(quality.get("v") if isinstance(quality.get("v"), dict) else {}),
                    "status": "partial",
                    "measurement_kind": "derived",
                    "source": "governance_score_live",
                    "packet_value": pulse.get("v"),
                }
                pulse["measurement_quality"] = quality
                pulse["v"] = gov_v
                live_overlay_available = True
            except (TypeError, ValueError):
                pass
    except Exception:
        pass
    # live 治理分覆盖过 v 的质量档，叙述与判型必须再对账一次（同 _reconcile_pulse_narrative 的理由）
    pulse = _reconcile_pulse_narrative(pulse)
    # 旧 execution-stability 快照只能降低来源可信度；若本轮已读到 live 指标，
    # 不能再把整颗本体感知 pill 覆盖成“不确定态势”。
    if isinstance(snapshot_age_sec, int) and snapshot_age_sec > 7200:
        pulse["snapshot_stale"] = True
        # 缺测维不得代入中值冒充态势：任一维无读数即保留原缺测判语，partial 不许抹平。
        unmeasured = [k for k in ("v", "p", "l", "c", "t", "g") if pulse.get(k) is None]
        if live_overlay_available and not unmeasured:
            try:
                from siqqis_core.services.proprioceptive_engine import derive_body_feeling

                body = derive_body_feeling(
                    float(pulse.get("v")),
                    float(pulse.get("p")),
                    float(pulse.get("l")),
                    float(pulse.get("c")),
                    float(pulse.get("t")),
                    float(pulse.get("g")),
                    s=float(pulse.get("s", 1.0) or 1.0),
                    settings_limb_warns=0,
                )
                pulse["body_feeling"] = body[:30]
                pulse["status_tone"] = str(pulse.get("status_tone") or "watch")
                pulse["partial"] = False
            except (TypeError, ValueError):
                pulse["partial"] = True
        elif live_overlay_available:
            pulse["status_tone"] = str(pulse.get("status_tone") or "watch")
            pulse["partial"] = True
        else:
            pulse["status_tone"] = "unknown"
            pulse["partial"] = True
            pulse["body_feeling"] = "不确定态势（快照偏旧）"
    pulse["freshness_sources"] = {
        "gate_live": freshness_sources["gate_live"],
        "active_snapshot": freshness_sources["active_snapshot"],
        "subconscious_pulse": freshness_sources["subconscious_pulse"],
    }
    embodied_posture["proprioceptive_pulse"] = pulse
    rollout_policy = _load_embodied_rollout_policy()
    emotion_engine = {
        "state": dict(embodied_posture.get("emotion_state") or {}),
        "activation": dict(embodied_posture.get("situational_activation") or {}),
        "bias": dict(embodied_posture.get("emotion_bias") or {}),
        "policy": dict(embodied_posture.get("emotion_policy") or {}),
        "latest_event": dict(embodied_posture.get("latest_event") or {}),
    }
    return {
        "title": "智能链核心巡检",
        "status": status,
        "exec_permission": exec_permission,
        "locks": {
            "confirm": bool(locks.get("confirm")),
            "drift": bool(locks.get("drift")),
            "sovereignty": bool(locks.get("sovereignty")),
        },
        "active_locks": active_locks,
        "selected_mirror": str(latest.get("selected_mirror", "") or ("pending" if not has_snapshot else "unknown")),
        "selected_mirror_source": str(latest.get("selected_mirror_source", "") or check.get("source", "fallback")),
        "human_brief": str(
            latest.get("human_brief", "")
            or check.get("message", "")
            or (
                "治理巡检尚未写入 execution_stability 快照，当前先按观察态展示。"
                if not has_snapshot
                else "暂无稳定性摘要。"
            )
        ),
        "top_risks": top_risks,
        "blocked_count": int(check.get("blocked_count", 0) or 0),
        "drift_count": int(check.get("drift_count", 0) or 0),
        "missing_core": int(check.get("missing_core", 0) or 0),
        "missing_core_detail": list(check.get("missing_core_detail") or [])[:20],
        "missing_core_reasons": list(check.get("missing_core_reasons") or [])[:20],
        "updated_at": str(check.get("_report_timestamp", "") or ""),
        "generated_at": generated_at,
        "snapshot_age_sec": snapshot_age_sec,
        "freshness_tier": snapshot_freshness_tier,
        "freshness_sources": freshness_sources,
        "evidence": evidence,
        "suggested_actions": suggested_actions,
        "embodied_posture": embodied_posture,
        "emotion_engine": emotion_engine,
        "rollout_guard": {
            "enabled": bool(check.get("rollout_enabled", rollout_policy.get("enabled", False))),
            "phase": str(
                check.get("rollout_phase", rollout_policy.get("phase", "disabled"))
                or rollout_policy.get("phase", "disabled")
            ),
            "rollback_required": bool(check.get("rollback_required", False)),
            "rollback_reasons": list(check.get("rollback_reasons") or [])[:3],
            "feedback_recent_count": int(check.get("feedback_recent_count", 0) or 0),
            "embodied_missing_core": int(check.get("embodied_missing_core", 0) or 0),
            "emotion_bias_enabled": bool(rollout_policy.get("emotion_bias_enabled", True)),
            "emotion_projection_enabled": bool(rollout_policy.get("emotion_projection_enabled", False)),
            "emotion_learning_enabled": bool(rollout_policy.get("emotion_learning_enabled", False)),
        },
    }


def _chain_logs_trace_count() -> int:
    d = _LOCAL_DATA / "chain_logs"  # ADR-0165: 本地读取，绕过 NAS SMB
    try:
        return len(list(d.glob("*.jsonl"))) if d.exists() else 0
    except OSError:
        return 0


_WORKFLOW_ORG_SIGNALS_PATH = _DATA_ROOT / "governance" / "workflow_org_signals.jsonl"


def _active_org_units_from_agent_router_state(max_units: int = 8) -> List[dict]:
    """只读：从 agent_router 聚合态投影 active_org_units；任意失败返回 []。"""
    try:
        from scripts.agent.agent_router_state import read_state
    except Exception:
        return []
    try:
        state = read_state()
    except Exception:
        return []
    if not isinstance(state, dict):
        return []
    session_scope = state.get("session_scope") if isinstance(state.get("session_scope"), dict) else {}
    session_id = str(session_scope.get("session_id") or "").strip()
    session_views = state.get("session_views") if isinstance(state.get("session_views"), dict) else {}
    focus_agents = []
    if session_id and isinstance(session_views.get(session_id), dict):
        focus_agents = list((session_views.get(session_id) or {}).get("active_agents") or [])
    if not focus_agents:
        active_agents = [entry for entry in (state.get("active_agents") or []) if isinstance(entry, dict)]
        if session_id:
            focus_agents = [
                entry for entry in active_agents if str(entry.get("owner_session") or "").strip() == session_id
            ]
        else:
            focus_agents = active_agents
    global_trace = state.get("trace_id")
    out: List[dict] = []
    for entry in focus_agents:
        if not isinstance(entry, dict):
            continue
        owner = str(entry.get("agent_id") or entry.get("id") or "").strip()
        if not owner:
            continue
        sess = str(entry.get("owner_session") or "").strip() or "unknown"
        tid = entry.get("trace_id") or global_trace
        phase = str(entry.get("phase") or "executing")
        unit: Dict[str, Any] = {
            "unit_id": f"agent_router:{sess}",
            "owner": owner,
            "status": phase,
            "handoff_health": "unknown",
            "coordination_load": "unknown",
        }
        aid = entry.get("activation_id")
        if aid:
            unit["activation_id"] = aid
        if tid:
            unit["trace_id"] = str(tid)
        out.append(unit)
        if len(out) >= max_units:
            break
    return out


def _cross_window_specialist_summary() -> dict:
    """全系统跨窗口专工汇总，不从 active_org_units 按 session 过滤。
    
    返回 {total_specialists, sessions: {sid: {agents, count}}}
    所有数据来自 agent_router 全局聚合态，不含当前窗过滤。
    """
    try:
        from scripts.agent.agent_router_state import read_state
    except Exception:
        return {"total_specialists": 0, "sessions": {}}
    try:
        state = read_state()
    except Exception:
        return {"total_specialists": 0, "sessions": {}}
    if not isinstance(state, dict):
        return {"total_specialists": 0, "sessions": {}}
    all_agents = [entry for entry in (state.get("active_agents") or []) if isinstance(entry, dict)]
    windows: Dict[str, Dict] = {}
    for entry in all_agents:
        sid = str(entry.get("owner_session") or "").strip() or "unknown"
        agent_name = str(entry.get("agent_id") or entry.get("id") or "").strip()
        if not agent_name:
            continue
        entry_list = windows.setdefault(sid, {"agents": [], "count": 0})
        entry_list["agents"].append(agent_name)
        entry_list["count"] += 1
    total = sum(w["count"] for w in windows.values())
    return {"total_specialists": total, "sessions": windows}


def _workflow_execution_facts_tail(limit: int = 8) -> List[dict]:
    rows = _safe_read_jsonl(_WORKFLOW_ORG_SIGNALS_PATH, tail=limit)
    return [r for r in rows if isinstance(r, dict)]


def _memory_bus_freshness_probe() -> Dict[str, Any]:
    """社会事实层探针：不调用 memory_bus 装配，仅探脚本与快照目录新鲜度。"""
    snap_dir = _DATA_ROOT / "memory_bus_snapshots"
    mb_script = BASE_DIR / "scripts" / "agent" / "memory_bus.py"
    has_script = mb_script.is_file()
    fresh = False
    try:
        if snap_dir.exists():
            files = sorted(snap_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                age = time.time() - files[0].stat().st_mtime
                fresh = age < 86400 * 3
    except OSError:
        pass
    freshness = "healthy" if fresh else ("unknown" if has_script else "degraded")
    return {
        "memory_bus_status": "authoritative" if has_script else "unknown",
        "freshness": freshness,
        "second_truth_detected": False,
    }


def _build_group_life_observability() -> dict:
    """只读拼装 `group_life_observability`（见 SIQQIS_GROUP_LIFE_OBSERVABILITY_SCHEMA v1）。"""
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    ess = _build_execution_stability_view()
    emb = dict(ess.get("embodied_posture") or {})
    sys_state = _safe_read_json(_pick_data("agent_inbox", "system_state.json"))
    gscore = sys_state.get("governance_score")
    status = str(ess.get("status", "warn") or "warn")
    exec_perm = str(ess.get("exec_permission", "") or "")
    life_phase = "recovery" if exec_perm == "blocked" else ("growth" if status == "pass" else "stable")

    _sm = emb.get("self_mirror") if isinstance(emb.get("self_mirror"), dict) else {}
    _emo = emb.get("emotion_posture") if isinstance(emb.get("emotion_posture"), dict) else {}
    individual = {
        "dominant_mirror": str(_sm.get("selected_mirror") or ess.get("selected_mirror") or ""),
        "emotion_posture": str(_emo.get("label") or ""),
        "urgency": "focused" if status != "warn" else "elevated",
        "body_signals": {
            "memory_ready": True,
            "subconscious_ready": bool(_sm.get("subconscious_loaded")),
        },
    }

    mb_probe = _memory_bus_freshness_probe()
    _sit = sys_state.get("situation") if isinstance(sys_state.get("situation"), dict) else {}
    society = {
        "fact_layer_health": {
            "memory_bus_status": mb_probe["memory_bus_status"],
            "freshness": mb_probe["freshness"],
            "second_truth_detected": mb_probe["second_truth_detected"],
        },
        "immune_health": {
            "governance_score": int(gscore) if gscore is not None else None,
            "active_alerts": int(_sit.get("alerts", 0) or 0),
        },
    }

    constellation = {
        "chain_logs_traces": _chain_logs_trace_count(),
        "execution_stability_status": status,
    }

    dashboards = {
        "total_state": {
            "life_phase": life_phase,
            "exec_permission": exec_perm,
            "governance_score": gscore,
        },
        "mainline_temperature": {
            "execution_stability": status,
            "top_risks": _display_execution_stability_risks(ess, 5),
        },
        "institution_health": {"fact_and_immune": society},
        "constellation": {"traces": constellation["chain_logs_traces"]},
    }

    return {
        "_type": "group_life_observability",
        "schema_version": "1.0",
        "generated_at": now,
        "life_phase": life_phase,
        "global_posture": {
            "state": life_phase,
            "drive": "plana_mainline",
            "stability": "guarded" if status == "warn" else "steady",
            "recovery_status": "partial" if exec_perm == "blocked" else "nominal",
            "old_wound_pressure": "medium" if _display_execution_stability_risks(ess, 1) else "low",
        },
        "individual_layer": individual,
        "organization_layer": {
            "active_org_units": _active_org_units_from_agent_router_state(),
            "multi_window_summary": _cross_window_specialist_summary(),
            "workflow_execution_facts": _workflow_execution_facts_tail(8),
            "note": "active_org_units 为 agent_router 只读投影（当前窗）；multi_window_summary 为全系统跨窗汇总；workflow_execution_facts 为 pipeline 终端态 jsonl 尾部；动态组织态亦见 chain_logs。",
        },
        "society_layer": society,
        "civilization_layer": {
            "constitution_health": {
                "meta_rules_loaded": True,
                "governance_rules_loaded": True,
            },
        },
        "constellation_layer": constellation,
        "dashboards": dashboards,
        "_evidence": {
            "execution_stability": "_build_execution_stability_view",
            "system_state": "data/agent_inbox/system_state.json",
            "memory_bus": "memory_bus.py + data/memory_bus_snapshots",
            "chain_logs": "data/chain_logs/*.jsonl count",
            "agent_routing_state": "scripts/agent/agent_router_state.read_state → organization_layer.active_org_units",
            "workflow_org_signals": "data/governance/workflow_org_signals.jsonl (tail → workflow_execution_facts)",
        },
    }


_PLAN_DIGEST_PATH = _DATA_ROOT / "governance" / "plan_digest_index.json"


def _build_plan_digest_summary() -> dict:
    """只读聚合规划消化索引，供天仪 HUD / 面板消费（非事实层）。"""
    out: Dict[str, Any] = {
        "ok": False,
        "schema_version": "",
        "updated_at": "",
        "counts": {"digest_now": 0, "digest_gated": 0, "digest_deferred": 0},
        "top_gated": [],
        "message": "",
    }
    if not _PLAN_DIGEST_PATH.exists():
        out["message"] = "plan_digest_index.json missing"
        return out
    try:
        data = json.loads(_PLAN_DIGEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as e:
        out["message"] = str(e)
        return out
    out["ok"] = True
    out["schema_version"] = str(data.get("schema_version", "") or "")
    out["updated_at"] = str(data.get("updated_at", "") or "")
    entries = data.get("entries") if isinstance(data.get("entries"), list) else []
    counts = {"digest_now": 0, "digest_gated": 0, "digest_deferred": 0}
    gated_preview: List[dict] = []
    for ent in entries:
        if not isinstance(ent, dict):
            continue
        tier = str(ent.get("digestion_tier", "") or "")
        if tier in counts:
            counts[tier] += 1
        if tier == "digest_gated" and len(gated_preview) < 3:
            ub = ent.get("unblock_conditions") if isinstance(ent.get("unblock_conditions"), list) else []
            first_ub = str(ub[0])[:80] if ub else ""
            gated_preview.append(
                {
                    "id": str(ent.get("id", "") or ""),
                    "title": str(ent.get("title", "") or "")[:80],
                    "first_unblock": first_ub,
                }
            )
    out["counts"] = counts
    out["top_gated"] = gated_preview
    return out


# ═══════════════════════════════════════════════════════════════════════
# 业务投影总线健康图（W1-12 · v0.3 §三.5）
# ═══════════════════════════════════════════════════════════════════════
def _build_biz_projection_bus() -> Dict[str, Any]:
    """L2 业务智能体投影契约版本、distilled_notes 计数、revoke 命中、蒸馏速率只读聚合.

    数据源：
      - data/siqqis_core_capability_exports/capability_packs/<agent>.*.v{N}/projection_contract.json
      - data/siqqis_core_capability_exports/current_version_pointer.json（W1-11 晋升后切换）
      - data/rl/lineage.jsonl（蒸馏血缘）
      - data/reward_events.jsonl（回合级奖励）
      - data/business_gate_traces.jsonl（门禁事件 → revoke 命中统计）
    """
    packs_root = BASE_DIR / "data" / "siqqis_core_capability_exports" / "capability_packs"
    pointer_file = BASE_DIR / "data" / "siqqis_core_capability_exports" / "current_version_pointer.json"
    lineage_file = BASE_DIR / "data" / "rl" / "lineage.jsonl"
    gate_file = BASE_DIR / "data" / "business_gate_traces.jsonl"
    reward_file = BASE_DIR / "data" / "reward_events.jsonl"

    agents_of_interest = {
        "dispatch": "dispatch.queue_strategy_pack",
        "dazhi": "dazhi.summary_pack",
        "plumber": "plumber.wiring_diagnosis",
        "director_review": "director_review.decision_flow_pack",
        "director_editing": "director_editing.auto_edit_pack",
        "creative": "creative.task_structuring",
    }
    pointer = _safe_read_json(pointer_file) if pointer_file.exists() else {}

    rows: List[Dict[str, Any]] = []
    if packs_root.exists():
        for agent_id, prefix in agents_of_interest.items():
            latest_pack = None
            latest_v = 0
            if packs_root.is_dir():
                for p in packs_root.iterdir():
                    if p.is_dir() and p.name.startswith(prefix + "."):
                        tag = p.name.rsplit(".v", 1)[-1]
                        if tag.isdigit() and int(tag) > latest_v:
                            latest_v = int(tag)
                            latest_pack = p
            if latest_pack is None:
                continue
            contract = _safe_read_json(latest_pack / "projection_contract.json")
            meta = contract.get("_meta") or {}
            rows.append(
                {
                    "agent_id": agent_id,
                    "pack_name": latest_pack.name,
                    "version": contract.get("version"),
                    "parent_version": contract.get("parent_version"),
                    "status": meta.get("status"),
                    "created_at": meta.get("created_at"),
                    "prompt_prefix_hash": contract.get("prompt_prefix_hash"),
                    "distilled_notes_count": len(contract.get("distilled_notes") or []),
                    "distilled_from_traces_count": len(contract.get("distilled_from_traces") or []),
                    "revoke_conditions_count": len(contract.get("revoke_conditions") or []),
                    "rbac_pii_sensitivity": contract.get("rbac_pii_sensitivity"),
                    "active_pointer": pointer.get(agent_id) == latest_pack.name,
                    "mdc_ref": meta.get("mdc_ref"),
                }
            )

    lineage_entries: List[Dict[str, Any]] = []
    if lineage_file.exists():
        for line in _safe_read_jsonl(lineage_file, tail=10):
            if isinstance(line, dict):
                lineage_entries.append(
                    {
                        "agent_id": line.get("agent_id"),
                        "at": line.get("at"),
                        "parent_version": line.get("parent_version"),
                        "child_version": line.get("child_version"),
                        "reward_gain": line.get("reward_gain"),
                        "notes_count": line.get("notes_count"),
                    }
                )

    # 蒸馏速率：lineage 最近 7 天 notes_count 汇总 / 7
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    notes_7d = 0
    for e in lineage_entries:
        try:
            at = datetime.fromisoformat((e.get("at") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if at >= week_ago:
            notes_7d += int(e.get("notes_count") or 0)
    distill_rate_per_day = round(notes_7d / 7.0, 3)

    # revoke 命中次数：business_gate_traces 里 reason ∈ revoke_conditions codes
    revoke_hits_per_agent: Dict[str, int] = {}
    if gate_file.exists():
        for line in _safe_read_jsonl(gate_file, tail=1000):
            if isinstance(line, dict):
                r = line.get("result") or {}
                if r.get("pass") is False:
                    agent = line.get("agent_id")
                    if agent:
                        revoke_hits_per_agent[agent] = revoke_hits_per_agent.get(agent, 0) + 1

    # 最近 reward：reward_events tail 50 条
    recent_rewards: List[Dict[str, Any]] = []
    if reward_file.exists():
        for line in _safe_read_jsonl(reward_file, tail=50):
            if isinstance(line, dict):
                recent_rewards.append(
                    {
                        "agent_id": line.get("agent_id"),
                        "at": line.get("at"),
                        "reward": line.get("reward"),
                        "outcome": line.get("outcome"),
                    }
                )

    for r in rows:
        r["revoke_hits"] = revoke_hits_per_agent.get(r["agent_id"], 0)

    return {
        "generated_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "rows": rows,
        "lineage_tail": lineage_entries[-5:],
        "distill_rate_per_day": distill_rate_per_day,
        "recent_rewards_tail": recent_rewards[-20:],
        "data_sources": [
            "data/siqqis_core_capability_exports/capability_packs/*",
            "data/siqqis_core_capability_exports/current_version_pointer.json",
            "data/rl/lineage.jsonl",
            "data/reward_events.jsonl",
            "data/business_gate_traces.jsonl",
        ],
    }


# ═══════════════════════════════════════════════════════════════════════
#  Sphere Sun Params: 中心球材质参数持久化（跨域一致）
# ═══════════════════════════════════════════════════════════════════════

SPHERE_PARAMS_FILE = _DATA_ROOT / "dazhi" / "sphere_sun_params.json"


async def snapshot_get_sphere_params():
    """
    获取中心球材质参数。
    - 有保存过 → { "ok": true, "params": {...} }
    - 从未保存 → { "ok": true, "params": null }（前端用默认值）
    """
    if SPHERE_PARAMS_FILE.exists():
        try:
            data = json.loads(SPHERE_PARAMS_FILE.read_text(encoding="utf-8"))
            return {"ok": True, "params": data}
        except Exception:
            pass
    return {"ok": True, "params": None}


async def snapshot_save_sphere_params(request: Request):
    """保存中心球材质参数到后端文件。Body: { "params": { ... } }"""
    body = await request.json()
    params = body.get("params", {})
    if params is None:
        # 重置：删除文件
        if SPHERE_PARAMS_FILE.exists():
            SPHERE_PARAMS_FILE.unlink()
    else:
        SPHERE_PARAMS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SPHERE_PARAMS_FILE.write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════════
# W79 · Siqqis graph_summary 真驱动（薄聚合 · 不下沉评分器 · 字段与镜侧
#   SiqqisNodeSource.defaultNodes() 字节对齐 · 设计文档：
#   <外部仓>/docs/design/v4/W79_graph_summary_real_driver_design.md）
# ═══════════════════════════════════════════════════════════════════════

# 9 节点拓扑常量：与 LeiniaoX3p 的 SiqqisNodeSource.defaultNodes() 一一对齐。
# 方位/类别/深度带属"视觉常量"，非治理数据；本常量**不构成第三真相源**，
# 只是把镜侧已有的 mock 拓扑在后端复制一份，保证首次真驱动后镜侧能无缝切换。
_SIQQIS_GRAPH_NODES: List[Dict[str, Any]] = [
    {
        "id": "ops_center",
        "name_zh": "指挥中枢",
        "compass_deg": 0.0,
        "elev_deg": 6.0,
        "band": "L_MID",
        "category": "governance",
    },
    {
        "id": "manu_cluster",
        "name_zh": "智造簇",
        "compass_deg": 45.0,
        "elev_deg": 3.0,
        "band": "L_MID",
        "category": "manufacture",
    },
    {
        "id": "tour_flow",
        "name_zh": "文旅流",
        "compass_deg": 90.0,
        "elev_deg": 2.0,
        "band": "L_FAR",
        "category": "tourism",
    },
    {
        "id": "iot_sense",
        "name_zh": "物联感知",
        "compass_deg": 135.0,
        "elev_deg": 4.0,
        "band": "L_FAR",
        "category": "iot",
    },
    {
        "id": "data_hub",
        "name_zh": "数据中枢",
        "compass_deg": 180.0,
        "elev_deg": 5.0,
        "band": "L_MID",
        "category": "data",
    },
    {
        "id": "energy",
        "name_zh": "能源保障",
        "compass_deg": 225.0,
        "elev_deg": 2.0,
        "band": "L_FAR",
        "category": "energy",
    },
    {
        "id": "finance",
        "name_zh": "财资结算",
        "compass_deg": 270.0,
        "elev_deg": 3.0,
        "band": "L_FAR",
        "category": "finance",
    },
    {
        "id": "safety",
        "name_zh": "安全应急",
        "compass_deg": 315.0,
        "elev_deg": 6.0,
        "band": "L_MID",
        "category": "safety",
    },
    {
        "id": "north_star",
        "name_zh": "北极星",
        "compass_deg": 0.0,
        "elev_deg": 62.0,
        "band": "L_FAR",
        "category": "northstar",
    },
]

# status 取值与 SiqqisNodeSource.kt §14 约定 {ok, busy, alert, degraded, offline} 对齐。
_SIQQIS_STATUS_OK = "ok"
_SIQQIS_STATUS_BUSY = "busy"
_SIQQIS_STATUS_ALERT = "alert"
_SIQQIS_STATUS_DEGRADED = "degraded"


def _derive_siqqis_statuses(
    exec_view: Dict[str, Any],
    biz_bus: Dict[str, Any],
    plan_digest: Dict[str, Any],
) -> Dict[str, str]:
    """从三路真数据源派生 9 节点的 status。

    契约（W79 设计 §4）：
      - ops_center ← execution_stability.locks（drift → alert · confirm → busy · else ok）
      - manu_cluster ← biz_projection_bus.rows[dispatch].distilled_notes_count（>0 → busy · 无数据 → ok）
      - data_hub ← plan_digest_summary.counts.digest_gated（≥5 → degraded · ≥1 → busy · =0 → ok）
      - safety ← execution_stability.top_risks 含 confirm_drift/sovereignty 关键词（命中 → alert · 否则 ok）
      - 其余（iot_sense/energy/finance/tour_flow/north_star）本波 hardcode ok，留给 W80+。

    永不抛异常 · 所有取值 defensively 走 try/except 兜底。
    """
    statuses: Dict[str, str] = {n["id"]: _SIQQIS_STATUS_OK for n in _SIQQIS_GRAPH_NODES}
    try:
        locks = dict((exec_view or {}).get("locks") or {})
        if locks.get("drift"):
            statuses["ops_center"] = _SIQQIS_STATUS_ALERT
        elif locks.get("confirm"):
            statuses["ops_center"] = _SIQQIS_STATUS_BUSY
    except Exception:
        pass
    try:
        top_risks_str = " ".join(str(x) for x in ((exec_view or {}).get("top_risks") or []))
        if any(k in top_risks_str for k in ("confirm_drift", "sovereignty", "阻断", "漂移")):
            statuses["safety"] = _SIQQIS_STATUS_ALERT
    except Exception:
        pass
    try:
        dispatch_notes = 0
        for row in (biz_bus or {}).get("rows") or []:
            if isinstance(row, dict) and row.get("agent_id") == "dispatch":
                dispatch_notes = int(row.get("distilled_notes_count", 0) or 0)
                break
        if dispatch_notes > 0:
            statuses["manu_cluster"] = _SIQQIS_STATUS_BUSY
    except Exception:
        pass
    try:
        gated = int(((plan_digest or {}).get("counts") or {}).get("digest_gated", 0) or 0)
        if gated >= 5:
            statuses["data_hub"] = _SIQQIS_STATUS_DEGRADED
        elif gated >= 1:
            statuses["data_hub"] = _SIQQIS_STATUS_BUSY
    except Exception:
        pass
    return statuses


def _derive_siqqis_focus(exec_view: Dict[str, Any]) -> str | None:
    """从 execution_stability 信号派生镜侧 focus_id。

    与 LeiniaoX3p/SiqqisNodeSource.kt::focusIdForBusinessViz 等价映射：
      - blocked / top_risks 有风险关键词 → safety
      - drift 锁激活 → ops_center（AWAIT_DECISION 等价）
      - confirm 锁激活 → manu_cluster（EXEC_FLOW/BUSY 等价）
      - 其余 → null
    """
    try:
        status = str((exec_view or {}).get("status", "") or "")
        exec_perm = str((exec_view or {}).get("exec_permission", "") or "")
        locks = dict((exec_view or {}).get("locks") or {})
        top_risks_str = " ".join(str(x) for x in ((exec_view or {}).get("top_risks") or []))
        if (
            exec_perm == "blocked"
            or status == "block"
            or any(k in top_risks_str for k in ("confirm_drift", "sovereignty", "阻断"))
        ):
            return "safety"
        if locks.get("drift"):
            return "ops_center"
        if locks.get("confirm"):
            return "manu_cluster"
    except Exception:
        pass
    return None


# W80 · Siqqis ribbon_pairs 真驱动（与 glass_sun.mjs::SIQQIS_RIBBON_PAIRS 骨架字节对齐）。
# 骨架连接关系与前端常量同 · 不构成第三真相源 · 后端只派生 intensity（按两端 status 取最危险端）。
_SIQQIS_RIBBON_SKELETON: List[Dict[str, Any]] = [
    {"from": "manu_cluster", "to": "ops_center", "base": 0.72},
    {"from": "tour_flow", "to": "ops_center", "base": 0.58},
    {"from": "iot_sense", "to": "data_hub", "base": 0.65},
    {"from": "finance", "to": "ops_center", "base": 0.48},
    {"from": "safety", "to": "ops_center", "base": 0.82},
    {"from": "data_hub", "to": "north_star", "base": 0.90},
]

# status → intensity 调制表（与 V4 色彩宪法档次对齐：alert 最显 · offline 最暗）。
_SIQQIS_RIBBON_STATUS_INTENSITY: Dict[str, float] = {
    _SIQQIS_STATUS_ALERT: 0.95,
    _SIQQIS_STATUS_BUSY: 0.78,
    _SIQQIS_STATUS_DEGRADED: 0.68,
    _SIQQIS_STATUS_OK: 0.00,  # 0 表示不覆盖 · 使用 skeleton.base
    "offline": 0.28,
}


def _derive_ribbon_pairs(
    statuses: Dict[str, str],
    focus_id: str | None,
) -> List[Dict[str, Any]]:
    """W80 · 骨架 6 条 + focus 应急线 · intensity = max(端点 status intensity, skeleton.base)。

    - 骨架连接关系为前端 glass_sun.mjs 常量镜像（非第三真相源）。
    - intensity 取两端节点 status 的最大调制值（最危险端决定粗细）；若两端皆 ok · 回落到 skeleton.base。
    - 当 focus_id ∉ 骨架节点集合（如 `energy / iot_sense / tour_flow`）· 追加 focus → ops_center 应急线 · intensity=0.9（focus 自身 status 调制）。
    - 永不抛 · 任何异常返回空列表 · 前端见空不会清空已有 ribbons（glass_sun.mjs L1046 guard）。
    """
    try:
        pairs: List[Dict[str, Any]] = []
        skeleton_ids = {
            "ops_center",
            "manu_cluster",
            "tour_flow",
            "iot_sense",
            "data_hub",
            "finance",
            "safety",
            "north_star",
        }
        for sk in _SIQQIS_RIBBON_SKELETON:
            a_status = statuses.get(sk["from"], _SIQQIS_STATUS_OK)
            b_status = statuses.get(sk["to"], _SIQQIS_STATUS_OK)
            mod_a = _SIQQIS_RIBBON_STATUS_INTENSITY.get(a_status, 0.0)
            mod_b = _SIQQIS_RIBBON_STATUS_INTENSITY.get(b_status, 0.0)
            intensity = max(mod_a, mod_b, float(sk["base"]))
            pairs.append(
                {
                    "from": sk["from"],
                    "to": sk["to"],
                    "intensity": round(min(1.0, max(0.0, intensity)), 3),
                }
            )
        # focus 应急线：若 focus 在骨架外（如 energy），追加一条 focus → ops_center 让 ops 能"看见"告警源。
        if focus_id and focus_id != "ops_center" and focus_id not in skeleton_ids:
            pairs.append(
                {
                    "from": focus_id,
                    "to": "ops_center",
                    "intensity": 0.9,
                }
            )
        return pairs
    except Exception:
        return []


# W88 · 节点级脉搏派生表（status → health 基线 · 与色彩宪法档次同构）
_SIQQIS_NODE_HEALTH_BY_STATUS: Dict[str, float] = {
    _SIQQIS_STATUS_OK: 0.95,
    _SIQQIS_STATUS_BUSY: 0.82,
    _SIQQIS_STATUS_DEGRADED: 0.62,
    _SIQQIS_STATUS_ALERT: 0.35,
    "offline": 0.20,
}


def _derive_node_vitals(
    node_id: str,
    status: str,
    exec_view: Dict[str, Any],
    biz_bus: Dict[str, Any],
    plan_digest: Dict[str, Any],
) -> Dict[str, Any]:
    """W88 · 从现有真数据源派生单节点 vitals 子块（health_score/load/freshness_sec/alerts_count/delta_1m）。

    **不新铸真相源**：所有字段从 `_build_execution_stability_view` / `_build_biz_projection_bus` /
    `_build_plan_digest_summary` 复用，W79/W80 已读过的 payload 二次利用。

    契约（与 `docs/design/v4/W87_W92_vitals_long_chain_sop.md §4.1` 对齐）：
      - health_score ∈ [0,1]  · 综合健康（status 基线 ± 语义惩罚）
      - load         ∈ [0,1]  · 资源占用（按节点语义 · 来源各异）
      - freshness_sec ∈ int≥0 · 数据新鲜度（本波 0 · 每次 graph-summary 刷新 = 恒新鲜 · W89 上时序后覆盖）
      - alerts_count ∈ int≥0  · 告警数（锁 + 阈值破档）
      - delta_1m    ∈ [-1,1] · 近 1min 健康变化（本波 0.0 · W89 读 trend 后覆盖）

    永不抛：任一字段取值失败回落默认，不影响其它节点 vitals。
    """
    base_health = _SIQQIS_NODE_HEALTH_BY_STATUS.get(status, 0.80)
    health_score = base_health
    load = 0.0
    alerts_count = 0

    try:
        if node_id == "ops_center":
            drift = int((exec_view or {}).get("drift_count", 0) or 0)
            blocked = int((exec_view or {}).get("blocked_count", 0) or 0)
            locks = list((exec_view or {}).get("active_locks") or [])
            load = min(1.0, drift / 10.0 + blocked / 3.0)
            alerts_count = len(locks) + (1 if blocked > 0 else 0)
            health_score = max(0.20, health_score - 0.12 * len(locks))
        elif node_id == "manu_cluster":
            notes = 0
            for row in (biz_bus or {}).get("rows") or []:
                if isinstance(row, dict) and row.get("agent_id") == "dispatch":
                    notes = int(row.get("distilled_notes_count", 0) or 0)
                    break
            load = min(1.0, notes / 20.0)
            alerts_count = 1 if notes > 15 else 0
        elif node_id == "data_hub":
            gated = int(((plan_digest or {}).get("counts") or {}).get("digest_gated", 0) or 0)
            load = min(1.0, gated / 10.0)
            alerts_count = 1 if gated >= 5 else 0
            if gated >= 5:
                health_score = max(0.25, health_score - 0.15)
        elif node_id == "safety":
            risks_str = " ".join(str(x) for x in ((exec_view or {}).get("top_risks") or []))
            hits = sum(1 for k in ("sovereignty", "confirm_drift", "阻断", "漂移") if k in risks_str)
            load = min(1.0, hits / 3.0)
            alerts_count = hits
            if hits > 0:
                health_score = max(0.25, health_score - 0.10 * hits)
        elif node_id == "north_star":
            # north_star 跟随整体 gov_score 情况（粗略 · 复用 exec_view.missing_core）
            missing = int((exec_view or {}).get("missing_core", 0) or 0)
            load = min(1.0, missing / 10.0)
        # tour_flow / iot_sense / energy / finance · 本波沿 status 基线 · 未来 W91 genome 覆盖
    except Exception:
        health_score = base_health
        load = 0.0
        alerts_count = 0

    health_score = max(0.0, min(1.0, health_score))
    return {
        "health_score": round(health_score, 3),
        "load": round(load, 3),
        "freshness_sec": 0,  # W89 trend 上线后 = now - sample.ts
        "alerts_count": int(alerts_count),
        "delta_1m": 0.0,  # W89 trend 上线后 = health_score(now) - health_score(now-60s)
    }


def _build_graph_summary() -> Dict[str, Any]:
    """W79 + W80 + W87 + W88 · Siqqis 9 节点图谱 + ribbon_pairs + 顶层 vitals + 节点级 vitals 真驱动薄聚合。

    契约（镜侧 GraphSummaryPoller 消费 + glass_sun.mjs::__x3pApplyGraphSummary 投影）：
      response.nodes[i] ∈ {id, name_zh, compass_deg, elev_deg, band, category, status,
                           vitals{health_score, load, freshness_sec, alerts_count, delta_1m}}  ← W88 新增 vitals 子块
      response.ribbon_pairs[i] ∈ {from, to, intensity}
      response.focus_id ∈ 9 节点 id 之一 | null
      response.vitals ∈ {exec_permission, status, active_locks, ...}  ← W87 顶层
      response.generated_at ∈ ISO8601 Z

    真数据源：execution_stability + biz_projection_bus + plan_digest_summary（三者均 try/except 兜底 → 永不抛 500）。
    拓扑常量：_SIQQIS_GRAPH_NODES + _SIQQIS_RIBBON_SKELETON（与镜侧字节对齐 · 不构成第三真相源）。
    """
    try:
        exec_view = _build_execution_stability_view()
    except Exception:
        exec_view = {}
    try:
        biz_bus = _build_biz_projection_bus()
    except Exception:
        biz_bus = {}
    try:
        plan_digest = _build_plan_digest_summary()
    except Exception:
        plan_digest = {}

    statuses = _derive_siqqis_statuses(exec_view, biz_bus, plan_digest)
    focus_id = _derive_siqqis_focus(exec_view)
    ribbon_pairs = _derive_ribbon_pairs(statuses, focus_id)

    nodes: List[Dict[str, Any]] = []
    for n in _SIQQIS_GRAPH_NODES:
        node_status = statuses.get(n["id"], _SIQQIS_STATUS_OK)
        nodes.append(
            {
                "id": n["id"],
                "name_zh": n["name_zh"],
                "compass_deg": n["compass_deg"],
                "elev_deg": n["elev_deg"],
                "band": n["band"],
                "category": n["category"],
                "status": node_status,
                # W88 · 节点级脉搏子块（向后兼容：旧客户端 __x3pApplySiqqisNodes/__x3pApplyGraphSummary 忽略未读字段）
                "vitals": _derive_node_vitals(n["id"], node_status, exec_view, biz_bus, plan_digest),
            }
        )

    # W87 · 顶层 vitals 块：镜侧 __x3pApplySiqqisVitals 消费 · L_BODY 生命体征面板。
    # 真数据来自 _build_execution_stability_view()，不新铸真相源，只扩吸管直径。
    # 永不抛：exec_view 取不到时 fallback {} 一路下传，镜侧 guard null/空。
    try:
        vitals_block = {
            "exec_permission": str(exec_view.get("exec_permission", "") or "unknown"),
            "status": str(exec_view.get("status", "") or "unknown"),
            "selected_mirror": str(exec_view.get("selected_mirror", "") or "unknown"),
            "active_locks": list(exec_view.get("active_locks") or []),
            "blocked_count": int(exec_view.get("blocked_count", 0) or 0),
            "drift_count": int(exec_view.get("drift_count", 0) or 0),
            "missing_core": int(exec_view.get("missing_core", 0) or 0),
            "top_risks": [str(r) for r in (exec_view.get("top_risks") or [])[:3]],
            "human_brief": str(exec_view.get("human_brief", "") or "")[:160],
            "updated_at": str(exec_view.get("updated_at", "") or ""),
        }
    except Exception:
        vitals_block = {
            "exec_permission": "unknown",
            "status": "unknown",
            "selected_mirror": "unknown",
            "active_locks": [],
            "blocked_count": 0,
            "drift_count": 0,
            "missing_core": 0,
            "top_risks": [],
            "human_brief": "",
            "updated_at": "",
        }

    now = datetime.now(timezone.utc)
    return {
        "version": "w88_graph_summary.v3",  # W88 · nodes[i].vitals 升版
        "nodes_schema_version": 2,  # W88 · 节点 schema 升 2
        "generated_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "nodes": nodes,
        "ribbon_pairs": ribbon_pairs,
        "focus_id": focus_id,
        "vitals": vitals_block,  # W87 顶层
        "data_sources": [
            "execution_stability.locks",
            "execution_stability.top_risks",
            "execution_stability.human_brief",
            "execution_stability.drift_count",  # W88 · 节点 ops_center.load 来源
            "execution_stability.blocked_count",  # W88
            "biz_projection_bus.rows[dispatch]",
            "plan_digest_summary.counts.digest_gated",
        ],
    }


# ═══════════════════════════════════════════════════════════════════════
# W89 · Siqqis Vitals Trend · 进程级 ring buffer（最近 N 条 · 不落盘）
# ═══════════════════════════════════════════════════════════════════════
# 设计决策（与 docs/design/v4/W87_W92_vitals_long_chain_sop.md §4.2 对齐）：
#   - 每次 `_build_graph_summary()` 被调用，把当次 top-level vitals + 所有节点 health_score 平均值
#     作为一条样本 push 进 _VITALS_TREND_RING（单调增）· 超出容量旋转淘汰最老。
#   - 不写磁盘：进程重启 → ring 清空（镜侧 30s 内重新攒齐窗口数据）· 避免 I/O · 避免跨进程锁。
#   - 容量：_VITALS_TREND_RING_MAX=40 条 @ 30s 周期 ≈ 20 min 窗口上限（远大于 SOP 要求 5 min）。
#   - 端点 `/api/siqqis/vitals-trend?window=<sec>` 按窗口参数切最近 window 秒样本返回。
import collections
import threading

_VITALS_TREND_RING_MAX = 40  # 最多保留样本数
_VITALS_TREND_RING: "collections.deque" = collections.deque(maxlen=_VITALS_TREND_RING_MAX)
_VITALS_TREND_RING_LOCK = threading.Lock()


def _push_vitals_trend_sample(vitals_block: Dict[str, Any], nodes: List[Dict[str, Any]]) -> None:
    """W89 · 把一次 graph-summary 的 vitals 截面压入 ring buffer（进程级 · 轻量 · 永不抛）。

    样本 schema：
      {
        "t": "2026-04-21T13:00:00Z",
        "exec_permission": "allow|warn|blocked|unknown",
        "status": "pass|warn|fail|unknown",
        "health_avg": 0.921,                 # 9 节点 health_score 平均
        "alerts_total": 0,                   # 9 节点 alerts_count 求和
        "drift_count": 5,
        "blocked_count": 0,
        "active_locks_count": 0,
      }
    """
    try:
        health_vals = []
        alerts_total = 0
        for nd in nodes or []:
            v = (nd or {}).get("vitals") or {}
            h = v.get("health_score")
            if isinstance(h, (int, float)):
                health_vals.append(float(h))
            a = v.get("alerts_count")
            if isinstance(a, (int, float)):
                alerts_total += int(a)
        health_avg = round(sum(health_vals) / len(health_vals), 4) if health_vals else None
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        sample = {
            "t": now_iso,
            "exec_permission": str(vitals_block.get("exec_permission", "") or "unknown"),
            "status": str(vitals_block.get("status", "") or "unknown"),
            "health_avg": health_avg,
            "alerts_total": alerts_total,
            "drift_count": int(vitals_block.get("drift_count", 0) or 0),
            "blocked_count": int(vitals_block.get("blocked_count", 0) or 0),
            "active_locks_count": len(vitals_block.get("active_locks") or []),
        }
        with _VITALS_TREND_RING_LOCK:
            _VITALS_TREND_RING.append(sample)
    except Exception:
        # 永不抛：trend 只是侧记 · 任何异常不能影响主 graph-summary 端点
        pass


def _build_vitals_trend(window_sec: int) -> Dict[str, Any]:
    """W89 · 按窗口切最近 ring buffer 样本 · 返回 series 视图。

    容错：
      - window_sec<=0 → 兜底 300（5 min）
      - ring 为空 → series 空数组 · 镜侧 sparkline 画占位（律 2.4 Micro-Hint）
    """
    try:
        win = max(30, min(3600, int(window_sec)))  # [30s, 1h]
    except Exception:
        win = 300
    now = datetime.now(timezone.utc)
    with _VITALS_TREND_RING_LOCK:
        samples = list(_VITALS_TREND_RING)
    # 窗口过滤：t >= now - win
    filtered: List[Dict[str, Any]] = []
    for s in samples:
        try:
            ts = datetime.fromisoformat(str(s.get("t", "")).replace("Z", "+00:00"))
            if (now - ts).total_seconds() <= win:
                filtered.append(s)
        except Exception:
            continue
    # 投影两条 series（exec_permission 色带 + health_avg 折线）
    exec_perm_series = [{"t": s["t"], "v": s["exec_permission"]} for s in filtered]
    health_series = [
        {"t": s["t"], "v": s["health_avg"]} for s in filtered if isinstance(s.get("health_avg"), (int, float))
    ]
    alerts_series = [{"t": s["t"], "v": int(s.get("alerts_total") or 0)} for s in filtered]
    out = {
        "version": "w89_vitals_trend.v1",
        "window_sec": win,
        "sampled_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "sample_count": len(filtered),
        "ring_capacity": _VITALS_TREND_RING_MAX,
        "sampling_basis": "request_driven",
        "series": {
            "exec_permission": exec_perm_series,
            "health_avg": health_series,
            "alerts_total": alerts_series,
        },
    }
    if not filtered:
        # O1：全空必须说明原因。本面按设计是请求驱动采样（见文件头 §4.2 决策：不落盘、
        # 镜侧自攒窗口），2026-11-24 全仓检索确认无前端消费方 → 不引入后台心跳，只声明事实。
        out["empty_reason"] = "no_data_yet"
        out["empty_message_cn"] = (
            "窗口内无样本：本体脉搏为请求驱动采样（每次 graph-summary 调用压一条），无访问时不累积"
        )
    return out
