"""
SIQQIS_CORE Siqqis dashboard handlers (SIQQIS_CORE-only bundle SSOT).

Extracted from api/settings_siqqis_dashboard.py — plain async callables, no FastAPI router.
"""

from __future__ import annotations

import functools
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request

from services.siqqis_model_live_cache import get_siqqis_model_live_cache
from services.siqqis_snapshot_cache import get_siqqis_snapshot_cache
from services.siqqis_telemetry_cache import get_siqqis_telemetry_cache
from services.jsonl_tail import tail_jsonl_dicts
from services.model_call_monitor import build_model_call_monitor_payload

from utils.env_bootstrap import bootstrap as _bootstrap

_bootstrap(verbose=False)
from utils.storage_roots import get_local_data_root

BASE_DIR = Path(__file__).resolve().parents[5]
_DATA_ROOT = get_local_data_root()
KERNEL_EVENTS_FILE = _DATA_ROOT / "governance" / "kernel_events.jsonl"

# ── 进程级缓存（TTL=60s，模块级全局变量，绕过 asyncio.to_thread 隔离） ──
_CACHE_TTL = float(os.getenv("SIQQIS_DASHBOARD_CACHE_TTL", "60"))
_cache_store: dict[str, Any] = {}
_cache_ts: dict[str, float] = {}

def _cache_get(key: str) -> Any | None:
    ts = _cache_ts.get(key)
    if ts is not None and time.monotonic() - ts <= _CACHE_TTL:
        return _cache_store.get(key)
    return None

def _cache_set(key: str, val: Any):
    _cache_store[key] = val
    _cache_ts[key] = time.monotonic()


def _star_4(score: float) -> str:
    bounded = max(0.0, min(4.0, float(score or 0.0)))
    full = int(bounded)
    half = bounded - full >= 0.25
    empty = max(0, 4 - full - (1 if half else 0))
    return "★" * full + ("½" if half else "") + "☆" * empty


def _battle_perception_skill_projection() -> dict[str, Any]:
    """PERF-KG-FULLGUARD-07 (2026-06-05): 读 kg_metrics.json 取 battle_perception 预聚合数据，
    不再调用 build_battle_perception_card() — 后者 engine_status(None) 会加载全量 KG (1.55GB)。
    """
    try:
        metrics_path = _DATA_ROOT / "kg_metrics.json"
        if not metrics_path.exists():
            return {
                "enabled": False, "source_schema": "siqqis_core_battle_perception_card.v1",
                "dimension": "感知", "score_after": 0.0, "score_source_5": 0.0,
                "grade": "", "summary": "kg_metrics.json 不存在",
                "reason": "pending_build", "next_action": "等待 kg_metrics.json 构建",
            }
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        bp = metrics.get("battle_perception") or {}
        grade = str(bp.get("grade") or "")
        skill_tree_score = float(bp.get("skill_tree_score") or 0.0)
        # skill_tree_score 已是 4 分制，反推 5 分制供展示
        score_5 = round(skill_tree_score / 4.0 * 5.0, 1) if skill_tree_score > 0 else 0.0
        score_4 = round(max(0.0, min(4.0, skill_tree_score)), 1)
        # PERF-KG-FULLGUARD-07 FIX (2026-07-08): 当 skill_tree_score == 0 时落到 skill_tree_scores.json 兜底
        if skill_tree_score <= 0:
            try:
                _st_path = _DATA_ROOT / "governance" / "skill_tree_scores.json"
                if _st_path.exists():
                    _st = json.loads(_st_path.read_text(encoding="utf-8"))
                    for dim in (_st.get("dimensions") or []):
                        if dim.get("dimension") == "感知":
                            _score = float(dim.get("score") or 0.0)
                            if _score > 0:
                                score_4 = round(max(0.0, min(4.0, _score)), 1)
                                score_5 = round(_score / 4.0 * 5.0, 1)
                                grade = "A" if _score >= 3.5 else "B" if _score >= 2.5 else "C"
                                return {
                                    "enabled": True, "source_schema": "siqqis_core_battle_perception_card.v1",
                                    "dimension": "感知", "score_after": score_4, "score_source_5": score_5,
                                    "grade": grade, "summary": f"战斗感知 {grade}（skill_tree_scan 原始分兜底）",
                                    "reason": "skill_tree_scores.json 兜底", "next_action": "等待 kg_metrics.json 构建同步",
                                }
            except Exception:
                pass
            return {
                "enabled": False, "source_schema": "siqqis_core_battle_perception_card.v1",
                "dimension": "感知", "score_after": 0.0, "score_source_5": 0.0,
                "grade": "", "summary": "skill_tree_scores.json 不可读或感知分为 0",
                "reason": "no_data", "next_action": "先运行 skill_tree_scan 再构建 kg_metrics.json",
            }
        return {
            "enabled": True,
            "source_schema": "siqqis_core_battle_perception_card.v1",
            "dimension": "感知",
            "score_after": score_4,
            "score_source_5": score_5,
            "grade": grade,
            "summary": f"战斗感知 {grade}" if grade else "战斗感知已接入",
            "reason": "战斗感知脊柱已接入（kg_metrics 预聚合）",
            "next_action": "",
        }
    except Exception as exc:
        return {
            "enabled": False, "source_schema": "siqqis_core_battle_perception_card.v1",
            "dimension": "感知", "score_after": 0.0, "score_source_5": 0.0,
            "grade": "", "summary": "战斗感知脊柱读取失败",
            "reason": "kg_metrics read error", "next_action": "检查 kg_metrics.json",
            "degraded_reason": f"{type(exc).__name__}:{str(exc)[:120]}",
        }


def _parse_iso_datetime_local(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _last_markdown_table_time(path: Path) -> str:
    try:
        last_value = ""
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("|") and not line.startswith("|时间") and not line.startswith("|---"):
                parts = [p.strip() for p in line.split("|") if p.strip()]
                if parts:
                    last_value = parts[0]
        return last_value
    except OSError:
        return ""


def _append_kernel_event_file(event: dict[str, Any]) -> None:
    KERNEL_EVENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(KERNEL_EVENTS_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def _read_kernel_events_recent(limit: int = 50) -> list[dict[str, Any]]:
    if not KERNEL_EVENTS_FILE.exists():
        return []
    try:
        lines = KERNEL_EVENTS_FILE.read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    events: list[dict[str, Any]] = []
    for line in lines:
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


def _apply_local_efficiency_scorecard(result: dict) -> None:
    """本机 `efficiency_tracker.py` 产出的 JSON 与 SQL 快照可能不同步；有文件时以本机为准覆盖分项分数。

    SQL 仍可能保留旧 overall/cost/quality，导致前端长期显示历史值；合并后刷新页面即可与最近一次 tracker 一致。
    """
    path = _DATA_ROOT / "governance" / "efficiency_scorecard.json"
    try:
        if not path.exists():
            return
        disk = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return
    for key in (
        "overall",
        "cost_index",
        "speed_index",
        "quality_index",
        "trend",
        "trend_diff",
        "bottleneck",
        "top_suggestion",
        "pipeline_monitor",
        "usage_token_source",
        "usage_cost_usd_source",
        "health_band",
        "target_band",
        "target_overall",
        "self_heal_required",
        "self_heal_mode",
        "self_heal_plan",
        "adoption_queue",
        "top_next_action",
        "success_criteria",
    ):
        if key in disk and disk[key] is not None:
            result[key] = disk[key]
    if isinstance(disk.get("moe_fallback_breakdown"), dict):
        result["moe_fallback_breakdown"] = disk["moe_fallback_breakdown"]
    if isinstance(disk.get("scoring_notes"), list) and disk["scoring_notes"]:
        result["scoring_notes"] = disk["scoring_notes"]


def _annotate_efficiency_fallback_display(result: dict) -> None:
    """
    为硅炁效率附注区提供 L1 人话摘要（只读展示，不改 SQL/记分口径）。
    明细仍由 moe_fallback_breakdown / scoring_notes 承载，供前端折叠层展示。
    """
    fb = result.get("moe_fallback_breakdown")
    if not isinstance(fb, dict):
        fb = {}
    notes = result.get("scoring_notes")
    if not isinstance(notes, list):
        notes = []

    total_raw = fb.get("fallback_total")
    try:
        total = int(total_raw) if total_raw is not None else 0
    except (TypeError, ValueError):
        total = 0
    by_kind = fb.get("by_kind") if isinstance(fb.get("by_kind"), dict) else {}
    legacy_ul = fb.get("legacy_unlabeled")
    try:
        legacy_n = int(legacy_ul) if legacy_ul is not None else 0
    except (TypeError, ValueError):
        legacy_n = 0

    kind_positive = False
    for _v in by_kind.values():
        try:
            if int(_v or 0) > 0:
                kind_positive = True
                break
        except (TypeError, ValueError):
            if _v:
                kind_positive = True
                break

    has_detail = bool(total > 0 or legacy_n > 0 or kind_positive or notes)
    result["efficiency_fallback_has_detail"] = has_detail

    if not has_detail:
        result["efficiency_fallback_summary"] = ""
        result["efficiency_fallback_tone"] = "neutral"
        return

    parts: list[str] = []
    if total > 0:
        parts.append(f"近7日存在路由兜底读入 {total} 次，仅供趋势观察，不单独构成执行阻断。")
    elif legacy_n > 0 or by_kind:
        parts.append("效率记分含分项归因，仅供观察口径，展开可看明细。")
    if notes and not parts:
        parts.append("效率记分含背景说明（观察口径），展开可看依据。")
    elif notes:
        parts.append("另有记分背景说明，展开可见。")

    result["efficiency_fallback_summary"] = " ".join(parts).strip()
    result["efficiency_fallback_tone"] = "observe" if has_detail else "neutral"


def siqqis_situation():
    """全局态势简报（快照快路径）— 后台刷新，接口只读内存快照。
    
    PERF-ASYNC-01: 改为 def → Starlette 自动放线程池，不阻塞事件循环。
    """
    try:
        cache = get_siqqis_snapshot_cache()
        data = cache.get_snapshot(refresh=False)
        if isinstance(data, dict):
            return data
        return {"warming": True, "type": "global_brief"}
    except Exception as e:
        return {"error": str(e), "type": "global_brief", "warming": True}


def siqqis_efficiency():
    """效率记分卡 + 711 成熟度 — PERF-ASYNC-01: def → 线程池。"""
    from siqqis_core.data_service import siqqis_core_data as _ad

    try:
        result = dict(_ad.get_latest_efficiency() or {})
    except Exception:
        # SIQQIS_CORE-only 发行包无 PostgreSQL：降级为空记分卡，不 500/501
        result = {}
    _apply_local_efficiency_scorecard(result)
    try:
        m711 = _ad.get_latest_711()
        if m711:
            result["maturity_avg"] = m711.get("average_percentage", 0)
            result["maturity_level"] = (
                "L5"
                if result["maturity_avg"] >= 90
                else (
                    "L4"
                    if result["maturity_avg"] >= 80
                    else "L3" if result["maturity_avg"] >= 70 else "L2" if result["maturity_avg"] >= 50 else "L1"
                )
            )
            result["rating_distribution"] = m711.get("rating_distribution", {})
    except Exception:
        pass
    _annotate_efficiency_fallback_display(result)
    return result


def siqqis_agents_live():
    """智能体实时阵容 — PERF-ASYNC-01: def → 线程池。"""
    agents_data = []

    # 1. 路由表和当前状态
    state_path = Path("data/agent_router_state.json")
    current_agent = None
    routed_at = None
    available = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            current_agent = state.get("current_agent")
            routed_at = state.get("routed_at")
        except Exception:
            pass

    # 2. 路由表
    try:
        from scripts.agent.agent_router_registry import AGENT_REGISTRY

        available = AGENT_REGISTRY  # dict: agent_id -> info
    except Exception:
        pass

    # 3. 711评分（从 SIQQIS_CORE SQL 读取）
    m711 = {}
    try:
        from siqqis_core.data_service import siqqis_core_data as _ad

        m711_data = _ad.get_latest_711()
        if m711_data:
            for m in m711_data.get("modules", []):
                mid = m.get("module_id", m.get("module", ""))
                m711[mid] = {
                    "score_pct": m.get("percentage", m.get("score_pct", 0)),
                    "rating": m.get("rating", "?"),
                }
    except Exception:
        pass

    # 4. 组装
    for aid, info in available.items():
        agents_data.append(
            {
                "id": aid,
                "name": info.get("name", aid),
                "description": info.get("description", ""),
                "keywords": info.get("keywords", [])[:5],
                "is_active": aid == current_agent,
                "maturity": m711.get(aid, None),
            }
        )

    return {
        "agents": agents_data,
        "current_agent": current_agent,
        "routed_at": routed_at,
        "total": len(agents_data),
    }


def siqqis_maturity():
    """711成熟度数据 — PERF-ASYNC-01: def → 线程池。"""
    from siqqis_core.data_service import siqqis_core_data as _ad

    _DIM_CN = {
        "self_describe": "自描述",
        "self_verify": "自验证",
        "self_diagnose": "自诊断",
        "self_heal": "自愈",
        "self_evolve": "自进化",
        "self_organize": "自组织",
        "self_program": "自编程",
    }
    _DIM_LABELS = list(_DIM_CN.values())
    # 与 king_console/web_ui/src/utils/constants.ts MODULE_LABELS 同键同义（漂移时两边对齐）
    _MODULE_LABEL_CN = {
        "database": "数据库",
        "pipeline": "流水线",
        "api_gateway": "网关",
        "agents": "智能体",
        "quality_control": "质检",
        "api": "接口层",
        "core": "核心",
        "services": "服务层",
        "utils": "工具层",
        "contracts": "契约层",
    }

    try:
        data = _ad.get_latest_711()
        if not data:
            return {"modules": [], "average_pct": 0, "rating_distribution": {}}
        modules = []
        for m in data.get("modules", []):
            raw_dims = m.get("scores", m.get("dimensions", {}))
            cn_dims = {_DIM_CN.get(k, k): v for k, v in raw_dims.items()} if isinstance(raw_dims, dict) else raw_dims
            mid = m.get("module_id", m.get("module", "?"))
            modules.append(
                {
                    "module": mid,
                    "label_cn": _MODULE_LABEL_CN.get(mid, mid),
                    "score_pct": m.get("percentage", m.get("score_pct", 0)),
                    "rating": m.get("rating", "?"),
                    "dimensions": cn_dims,
                }
            )

        return {
            "modules": modules,
            "average_pct": data.get("average_percentage", 0),
            "module_count": data.get("module_count", 0),
            "rating_distribution": data.get("rating_distribution", {}),
            "dimensions_labels": _DIM_LABELS,
        }
    except Exception as e:
        return {"error": str(e), "modules": []}


def _load_north_star_governance() -> dict:
    from siqqis_core.services.kernel_orrery_service import load_north_star_governance

    return load_north_star_governance()


def _load_north_star_711() -> dict:
    from siqqis_core.services.kernel_orrery_service import load_north_star_711

    return load_north_star_711()


def _load_north_star_router() -> dict:
    from siqqis_core.services.kernel_orrery_service import load_north_star_router

    return load_north_star_router()


def _derive_north_star_visual(governance: dict, maturity: dict, router: dict) -> dict:
    from siqqis_core.services.kernel_orrery_service import derive_north_star_visual

    return derive_north_star_visual(governance, maturity, router)


def _build_big_dipper_payload(maturity: dict) -> dict:
    from siqqis_core.services.kernel_orrery_service import build_big_dipper_payload

    return build_big_dipper_payload(maturity)


def _build_sovereignty_payload(session_id: str | None = None) -> dict:
    from siqqis_core.services.kernel_orrery_service import build_sovereignty_payload

    return build_sovereignty_payload(session_id=session_id)


def siqqis_north_star():
    """北极星摘要 — PERF-ASYNC-01: def → 线程池。"""
    try:
        governance = _load_north_star_governance()
        maturity = _load_north_star_711()
        router = _load_north_star_router()
        return {
            "north_star": _derive_north_star_visual(governance, maturity, router),
            "governance": governance,
            "maturity": maturity,
            "router": router,
        }
    except Exception as e:
        return {"error": str(e), "north_star": {"state": "offline"}}


def siqqis_sovereignty(session_id: str | None = Query(None, description="按 session 查看主权快照")):
    """主权快照 — PERF-ASYNC-01: def → 线程池。"""
    try:
        return _build_sovereignty_payload(session_id=session_id)
    except Exception as e:
        return {"error": str(e), "schema_version": "sov-2.v1", "focus": {"resolved_session_id": session_id}}


def siqqis_big_dipper():
    """北斗七星摘要 — PERF-ASYNC-01: def → 线程池。"""
    try:
        maturity = _load_north_star_711()
        return _build_big_dipper_payload(maturity)
    except Exception as e:
        return {"error": str(e), "stars": []}


def _skill_tree_freshness(scan_time: str, source_path: str) -> dict[str, Any]:
    """账本新鲜度：沿用 skill_tree_scan._manifest_health_flags 的 >7 天陈旧政策，不新设阈值。

    scan_time 只能来自评分产物；缺失或不可解析时如实标 unknown，不用请求时间冒充采样时间。
    """
    info: dict[str, Any] = {
        "status": "unknown",
        "age_seconds": None,
        "age_days": None,
        "reason": "scan_time 缺失，无法判型",
        "source": source_path,
        "policy": "stale_after_days=7 (skill_tree_scan._manifest_health_flags)",
    }
    raw = str(scan_time or "").strip()
    if not raw:
        info["reason"] = "产物无 scan_time（未刷新或旧账本）"
        return info
    try:
        from datetime import datetime as _dt, timezone as _tz

        dt = _dt.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_tz.utc)
        age = max(0.0, (_dt.now(_tz.utc) - dt).total_seconds())
    except Exception as exc:
        info["reason"] = f"scan_time 解析失败({type(exc).__name__}): {raw[:32]}"
        return info
    info["age_seconds"] = round(age, 1)
    info["age_days"] = round(age / 86400.0, 1)
    if age > 7 * 86400:
        info["status"] = "stale"
        info["reason"] = f"{info['age_days']:.1f} 天未重扫，超 7 天政策线（历史成绩）"
    else:
        info["status"] = "fresh"
        info["reason"] = f"{info['age_days']:.1f} 天内产出"
    return info


def siqqis_skill_tree():
    """技能树12维度数据 — 雷达图（读磁盘缓存，不 spawn 子进程）"""
    def _build():
        skill_file = _DATA_ROOT / "governance" / "skill_tree_scores.json"
        if skill_file.exists():
            try:
                return json.loads(skill_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        # 兜底：子进程（仅缓存未命中时）
        import subprocess
        try:
            r = subprocess.run(
                ["python", "scripts/agent/skill_tree_scan.py", "--json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                cwd=str(Path(".").resolve()),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return json.loads(r.stdout) if r.returncode == 0 else {}
        except Exception:
            return {}

    # ── 完整响应缓存（含 battle_projection 组装），避免每请求重型投射 ──
    _CHAIN_MAP = {
        "感知": ("感知", "可观测链", "#06b6d4"),
        "决策": ("决策", "智能链", "#f97316"),
        "规划": ("规划", "业务链", "#ec4899"),
        "执行": ("执行", "开发链", "#eab308"),
        "验证": ("验证", "信任链", "#22c55e"),
        "恢复": ("恢复", "基础设施链", "#94a3b8"),
        "积累": ("积累", "认知链", "#3b82f6"),
        "治理": ("治理", "治理链", "#f59e0b"),
        "效率": ("效率", "演化链", "#a855f7"),
        "自编程": ("自编程", "自编程", "#e11d48"),
        "双脑协同": ("双脑协同", "双脑协同", "#14b8a6"),
        "记忆总线": ("记忆总线", "记忆总线", "#6366f1"),
    }

    cached = _cache_get("skill_tree_payload")
    if cached is not None:
        return cached

    data = _build()

    dimensions = data.get("dimensions", [])
    labels = []
    scores = []
    max_score = 4.0
    details = []
    battle_projection = _battle_perception_skill_projection()
    score_delta = 0.0
    for dim in dimensions:
        key = dim.get("dimension", "")
        mapping = _CHAIN_MAP.get(key, (key, "", "#888"))
        raw_score = float(dim.get("score", 0) or 0)
        projected_score = raw_score
        stars = dim.get("stars", "")
        checks = list(dim.get("details", []))
        if key == "感知" and battle_projection.get("enabled"):
            projected_score = float(battle_projection.get("score_after") or 0.0)
            score_delta = round(projected_score - raw_score, 1)
            stars = _star_4(projected_score)
            checks = [
                f"战斗感知脊柱 {battle_projection.get('grade') or '-'} · {battle_projection.get('summary') or '已接入'}",
                f"来源 {battle_projection.get('source_schema')} · 5分制={battle_projection.get('score_source_5')}",
            ] + checks
        labels.append(mapping[0])
        scores.append(projected_score)
        details.append(
            {
                "dimension": key,
                "label_cn": mapping[0],
                "chain": mapping[1],
                "color": mapping[2],
                "score": projected_score,
                "score_before": raw_score,
                "max": max_score,
                "stars": stars,
                "checks": checks,
                "source": (
                    "battle_perception_card"
                    if key == "感知" and battle_projection.get("enabled")
                    else "skill_tree_scan"
                ),
            }
        )

    total = round(float(data.get("total_score", 0) or 0) + score_delta, 1)
    total_max = data.get("total_max", 48)
    pct = round(total / total_max * 100, 1) if total_max > 0 else 0
    battle_projection["score_before"] = next(
        (d.get("score_before") for d in details if d.get("dimension") == "感知"), 0.0
    )
    battle_projection["score_delta"] = score_delta

    result = {
        "labels": labels,
        "scores": scores,
        "max_score": max_score,
        "total_score": total,
        "total_max": total_max,
        "percentage": pct,
        "details": details,
        "battle_perception_projection": battle_projection,
        # ── 采样与证据元数据（2026-10-20 治理低分修复 W1.4）──
        # 老消费者的数值键一字未动；新增字段只解释"这分是什么时候、从哪、带什么警告测出来的"
        "scan_time": str(data.get("scan_time") or ""),
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": "data/governance/skill_tree_scores.json",
        "scoring_version": str(data.get("scan_version") or ""),
        "warnings": list(data.get("warnings") or []),
        "health_pct": data.get("health_pct"),
        "manifest_projection": data.get("manifest_projection") or {},
        "data_available": bool(dimensions),
        "unavailable_reason": "" if dimensions else "技能账本缺失或不可读（分数为 0 不代表实测为零）",
    }
    result["freshness"] = _skill_tree_freshness(result["scan_time"], result["source"])
    _cache_set("skill_tree_payload", result)
    return result


def siqqis_task_graph():
    """活跃任务图谱概览 — DAG进度/当前任务/专工分配（缓读取，不 spawn 子进程）PERF-ASYNC-01: def → 线程池。"""
    def _build():
        import subprocess
        try:
            result = subprocess.run(
                [sys.executable, "scripts/agent/task_planner.py", "status"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                cwd=str(BASE_DIR),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            payload = None
            if (result.stdout or "").strip():
                try:
                    payload = json.loads(result.stdout)
                except json.JSONDecodeError:
                    payload = None
            if isinstance(payload, dict):
                if payload.get("ok"):
                    return payload
                # rc=1 是 CLI 表达「无活跃任务图谱」的合法空态，不是故障：
                # 透传其 JSON 并补机器可读原因，不得压成写死文案。
                payload.setdefault("empty_reason", "not_applicable")
                return payload
            return {"ok": False, "error": f"task_planner rc={result.returncode} 输出不可解析"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    cached = _cache_get("task_graph")
    if cached is not None:
        return cached
    data = _build()
    _cache_set("task_graph", data)
    return data


def siqqis_session_memory():
    """今日会话记忆日志 — PERF-ASYNC-01: def → 线程池。"""
    from datetime import datetime

    today = datetime.now().strftime("%Y-%m-%d")
    session_path = BASE_DIR / "docs" / "_cursor_session" / f"{today}.md"
    source_meta = {
        "source_path": str(session_path.relative_to(BASE_DIR)),
        "time_field": "markdown_table_first_column",
        "freshness_basis": "markdown_projection_last_row",
        "mtime_utc": (
            datetime.fromtimestamp(session_path.stat().st_mtime, timezone.utc).isoformat()
            if session_path.exists()
            else ""
        ),
        "logical_time": _last_markdown_table_time(session_path) if session_path.exists() else "",
    }

    if not session_path.exists():
        return {
            "date": today,
            "entries": [],
            "total": 0,
            "empty_reason": "no_data_yet",
            "empty_message_cn": f"{source_meta['source_path']} 尚未生成",
            "meta": source_meta,
        }

    try:
        content = session_path.read_text(encoding="utf-8")
        entries = []
        for line in content.splitlines():
            line = line.strip()
            if line.startswith("|") and not line.startswith("|时间") and not line.startswith("|---"):
                parts = [p.strip() for p in line.split("|") if p.strip()]
                if len(parts) >= 4:
                    entries.append(
                        {
                            "time": parts[0],
                            "summary": parts[1],
                            "agent": parts[2],
                            "status": parts[3],
                            "files": parts[4] if len(parts) > 4 else "",
                        }
                    )

        out = {"date": today, "entries": entries, "total": len(entries), "meta": source_meta}
        if not entries:
            out["empty_reason"] = "no_data_yet"
            out["empty_message_cn"] = "今日会话文件存在但无表格行"
        return out
    except Exception as e:
        return {"date": today, "error": str(e), "entries": [], "meta": source_meta}


def siqqis_evolution_timeline():
    """演化时间轴 — PERF-ASYNC-01: def → 线程池。"""
    events = []

    # 1. 复盘历史
    retro_path = _DATA_ROOT / "king_evolution" / "retrospective_state.json"
    if retro_path.exists():
        try:
            retro = json.loads(retro_path.read_text(encoding="utf-8"))
            for h in retro.get("history", [])[-10:]:
                events.append(
                    {
                        "type": "retrospective",
                        "timestamp": h.get("completed_at", h.get("started_at", "")),
                        "title": "系统复盘",
                        "detail": h.get("summary", ""),
                        "icon": "review",
                    }
                )
        except Exception:
            pass

    # 2. 路由历史（最近20条）
    state_path = _DATA_ROOT / "agent_router_state.json"
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            for h in state.get("history", [])[-20:]:
                events.append(
                    {
                        "type": "routing",
                        "timestamp": h.get("routed_at", h.get("returned_at", "")),
                        "title": f"{h.get('action', '?')} → {h.get('agent_name', h.get('agent_id', '?'))}",
                        "detail": h.get("status", ""),
                        "duration": h.get("duration_seconds"),
                        "icon": "route",
                    }
                )
        except Exception:
            pass

    # 3. 治理告警
    alerts_path = _DATA_ROOT / "governance" / "log_alerts.jsonl"
    if alerts_path.exists():
        try:
            lines = alerts_path.read_text(encoding="utf-8").splitlines()
            for line in lines[-10:]:
                if line.strip():
                    alert = json.loads(line)
                    events.append(
                        {
                            "type": "alert",
                            "timestamp": alert.get("timestamp", ""),
                            "title": alert.get("alert_type", "告警"),
                            "detail": alert.get("message", alert.get("file", "")),
                            "icon": "alert",
                        }
                    )
        except Exception:
            pass

    # 按时间排序
    events.sort(key=lambda e: e.get("timestamp", ""), reverse=True)

    return {"events": events[:30], "total": len(events)}


# ===================================================================
#  硅炁·智能链 — 模型实况 & 系统遥测 & 操控动作 API
# ===================================================================

_INTELLIGENCE_CORE_SPECS = [
    {
        "id": "local_122b",
        "name": "QwenNext 副脑/小脑",
        "aliases": [
            "frob/qwen3-coder-next:80b-a3b-q4_k_m",
            "qwennext",
            "qwen3.5-122b-a10b-gptq-int4",
            "qwen235b",
            "122b",
            "qwen/qwen3-32b",
            "qwen3:32b",
            "qwen/qwen2.5-coder-32b-instruct",
            "coder-32b",
        ],
        "watch_latency_ms": 8000,
        "alert_latency_ms": 16000,
    },
]


def _tail_jsonl_entries(path: Path, limit: int = 600) -> list[dict]:
    """Last ``limit`` JSONL dict rows — tail window read, not full-file scan."""
    max_read_bytes = min(64 * 1024 * 1024, max(2 * 1024 * 1024, limit * 400))
    return tail_jsonl_dicts(path, max_lines=limit, max_read_bytes=max_read_bytes)


def _normalize_intelligence_core_family(entry: dict) -> str | None:
    family = str(entry.get("model_family") or "").strip().lower()
    if family in {"local_32b_general", "local_32b_coder", "local_122b"}:
        return "local_122b"

    model = str(entry.get("model") or "").strip().lower()
    route = str(entry.get("route") or "").strip().lower()
    task_type = str(entry.get("task_type") or "").strip().lower()
    source = str(entry.get("source") or "").strip().lower()

    if (
        "122b" in model
        or "235b" in model
        or "qwen3-coder-next" in model
        or "qwennext" in model
        or "sub_brain" in route
        or task_type in {"local_235b", "local_sub_brain"}
    ):
        return "local_122b"
    if "coder" in model and "32b" in model:
        return "local_122b"
    if ("32b" in model and "coder" not in model) or model == "qwen3:32b":
        return "local_122b"
    if source == "services.local_llm_client" and task_type == "local_vllm":
        return "local_122b"
    return None


def _intelligence_entry_failed(entry: dict) -> bool:
    status = str(entry.get("status") or "").strip().lower()
    error = str(entry.get("error") or "").strip()
    return entry.get("success") is False or status in {"error", "failed", "timeout"} or bool(error)


def _safe_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _load_intelligence_core_entries() -> list[dict]:
    return _tail_jsonl_entries(_DATA_ROOT / "model_usage_unified.jsonl", limit=800)


def _parse_usage_ts(ts: str) -> datetime | None:
    raw = (ts or "").strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _intelligence_history_layers(entries: list[dict]) -> dict:
    relevant = []
    for idx, entry in enumerate(entries):
        family = _normalize_intelligence_core_family(entry)
        if not family:
            continue
        row = dict(entry)
        row["_family"] = family
        row["_dt"] = _parse_usage_ts(str(entry.get("ts") or ""))
        row["_seq"] = idx
        relevant.append(row)

    def _is_legacy_failure(entry: dict) -> bool:
        if not _intelligence_entry_failed(entry):
            return False
        error = str(entry.get("error") or "").lower()
        return (
            "llm api key 未配置" in error
            or "api gateway 配置不存在: sub_brain" in error
            or "直接配置和api gateway均无可用凭证" in error
        )

    def _is_repaired_sample(entry: dict) -> bool:
        if _intelligence_entry_failed(entry):
            return False
        source = str(entry.get("source") or "")
        return source in {"scripts.model.model_gateway", "daemon.llm", "services.local_llm_client"}

    latest_legacy_failure = None
    for entry in relevant:
        if _is_legacy_failure(entry):
            latest_legacy_failure = entry

    repair_cutoff = None
    repair_cutoff_seq = None
    if latest_legacy_failure:
        for entry in relevant:
            newer_than_failure = False
            if latest_legacy_failure.get("_dt") and entry.get("_dt"):
                newer_than_failure = entry["_dt"] >= latest_legacy_failure["_dt"]
            else:
                newer_than_failure = entry.get("_seq", -1) >= latest_legacy_failure.get("_seq", -1)
            if not newer_than_failure:
                continue
            if _is_repaired_sample(entry):
                repair_cutoff = entry.get("_dt")
                repair_cutoff_seq = entry.get("_seq")
                break

    def _format_sample(entry: dict) -> str:
        dt = entry.get("_dt")
        stamp = dt.astimezone(timezone.utc).strftime("%H:%M:%S") if dt else "--:--:--"
        model = _normalize_intelligence_core_family(entry) or "local_other"
        model_name = {
            "local_122b": "QwenNext 副脑/小脑",
        }.get(model, str(entry.get("model") or "未知模型"))
        if _intelligence_entry_failed(entry):
            error = str(entry.get("error") or "未知错误").strip()
            return f"{stamp} | {model_name} | {error[:72]}"
        latency = int(entry.get("latency_ms") or 0)
        source = str(entry.get("source") or "")
        source_label = "路由实样" if source in {"scripts.model.model_gateway", "daemon.llm"} else "本地直连"
        return f"{stamp} | {model_name} | {source_label}成功，{latency}ms"

    legacy_errors = [_format_sample(entry) for entry in relevant if _is_legacy_failure(entry)][-3:]

    repaired_samples = []
    if repair_cutoff or repair_cutoff_seq is not None:
        repaired_samples = [
            _format_sample(entry)
            for entry in relevant
            if (
                _is_repaired_sample(entry)
                and (
                    (repair_cutoff and entry.get("_dt") and entry["_dt"] >= repair_cutoff)
                    or (repair_cutoff_seq is not None and entry.get("_seq", -1) >= repair_cutoff_seq)
                )
            )
        ][-4:]

    return {
        "repair_state": "已验证修复" if repaired_samples else "待验证",
        "repair_cutoff_ts": repair_cutoff.isoformat() if repair_cutoff else None,
        "new_samples": repaired_samples,
        "legacy_errors": legacy_errors,
    }


def _build_intelligence_core_node(spec: dict, entries: list[dict]) -> dict:
    recent = entries[-8:]
    success_count = sum(1 for entry in entries if not _intelligence_entry_failed(entry))
    failure_entries = [entry for entry in entries if _intelligence_entry_failed(entry)]
    failure_count = len(failure_entries)
    last_entry = entries[-1] if entries else {}
    last_error = ""
    for entry in reversed(entries):
        if _intelligence_entry_failed(entry) and entry.get("error"):
            last_error = str(entry.get("error") or "")
            break
    last_error_lower = last_error.lower()

    latency_values = [int(entry.get("latency_ms") or 0) for entry in entries if int(entry.get("latency_ms") or 0) > 0]
    last_latency = latency_values[-1] if latency_values else 0
    avg_latency = round(sum(latency_values) / len(latency_values), 1) if latency_values else 0

    prompt_ratios = []
    for entry in entries:
        ratio = _safe_float(entry.get("prompt_budget_ratio"))
        if ratio is not None:
            prompt_ratios.append(ratio)
    max_prompt_ratio = max(prompt_ratios) if prompt_ratios else None
    over_budget = any(bool(entry.get("input_over_budget")) for entry in entries)

    recent_failures = [entry for entry in recent if _intelligence_entry_failed(entry)]
    recent_successes = [entry for entry in recent if not _intelligence_entry_failed(entry)]
    total = len(entries)

    credentials_block = "api key" in last_error_lower or "未配置" in last_error
    connection_block = (
        "all connection attempts failed" in last_error_lower
        or "connect" in last_error_lower
        or "event loop is closed" in last_error_lower
    )
    timeout_block = "timeout" in last_error_lower

    if total == 0:
        state = "待观测"
    elif failure_count == total and success_count == 0:
        state = "告警"
    elif credentials_block or (recent_failures and not recent_successes):
        state = "告警"
    elif over_budget or last_latency >= spec["alert_latency_ms"]:
        state = "观察"
    elif failure_count > 0 or last_latency >= spec["watch_latency_ms"]:
        state = "观察"
    else:
        state = "稳态"

    if total == 0:
        pressure = "未入流"
    elif credentials_block and success_count == 0:
        pressure = "阻塞"
    elif last_latency >= spec["alert_latency_ms"]:
        pressure = "高压"
    elif last_latency >= spec["watch_latency_ms"] or avg_latency >= spec["watch_latency_ms"] * 0.7:
        pressure = "承压"
    elif total >= 4:
        pressure = "平稳"
    else:
        pressure = "轻载"

    if max_prompt_ratio is None:
        input_posture = "样本不足"
    elif over_budget or max_prompt_ratio >= 1:
        input_posture = "越阈"
    elif max_prompt_ratio >= 0.75:
        input_posture = "逼近阈值"
    else:
        input_posture = "输入克制"

    if total == 0:
        anchor_reason = "近窗无有效调用样本，当前只能看链路是否在入流。"
        suggested_action = "补一轮真实调用样本后，再判断它是稳态还是阻塞。"
    elif credentials_block:
        anchor_reason = "凭证未就绪，链路在入口层被拦下，尚未形成真实推理样本。"
        suggested_action = "先补齐 API Key，再恢复真实流量观察。"
    elif connection_block:
        anchor_reason = "近期出现连接或事件循环波动，链路稳定性先于输入长度成为主因。"
        suggested_action = "检查本地 vLLM 进程、端口连通性与事件循环复用。"
    elif timeout_block:
        anchor_reason = "近期存在超时窗口，说明链路在高峰时段有阻塞迹象。"
        suggested_action = "回看超时时段并错峰发送重任务。"
    elif over_budget:
        anchor_reason = "单次输入已触及预算阈值，长上下文开始直接施压。"
        suggested_action = "压缩提示词分层，只保留必要上下文。"
    elif max_prompt_ratio is not None and max_prompt_ratio >= 0.75:
        anchor_reason = "输入长度逼近阈值，虽未越线，但继续放大会把链路推入高压。"
        suggested_action = "继续监控并提前裁剪非核心上下文。"
    elif last_latency >= spec["alert_latency_ms"]:
        anchor_reason = "末端时延已进入高压区，链路虽然可用，但响应开始拖长。"
        suggested_action = "保持现路由，同时错峰处理大任务。"
    elif last_latency >= spec["watch_latency_ms"]:
        anchor_reason = "近期时延明显抬高，链路已从轻载进入承压窗口。"
        suggested_action = "继续观测近几轮波峰，必要时削峰填谷。"
    elif total < 3:
        anchor_reason = "当前样本偏少，适合继续观察，不宜过早下稳定结论。"
        suggested_action = "补齐更多真实请求，再判定长期姿态。"
    else:
        anchor_reason = "近期调用稳定，未见输入越阈，链路处于可持续供给状态。"
        suggested_action = "保持当前路由策略，继续以轻量巡检为主。"

    return {
        "id": spec["id"],
        "name": spec["name"],
        "state": state,
        "pressure": pressure,
        "input_posture": input_posture,
        "anchor_reason": anchor_reason,
        "suggested_action": suggested_action,
    }


def _build_intelligence_core_patrol(entries: list[dict]) -> dict:
    groups = {spec["id"]: [] for spec in _INTELLIGENCE_CORE_SPECS}
    for entry in entries:
        family = _normalize_intelligence_core_family(entry)
        if family in groups:
            groups[family].append(entry)

    models = [_build_intelligence_core_node(spec, groups.get(spec["id"], [])) for spec in _INTELLIGENCE_CORE_SPECS]

    watch_models = [model for model in models if model["state"] != "稳态"]
    if watch_models:
        focus = "；".join(f"{model['name']}{model['state']}" for model in watch_models)
        overview = f"QwenNext 当前需要关注：{focus}；主风险优先看链路阻塞与时延抬高，再看输入长度是否越阈。"
    else:
        overview = "QwenNext 副脑/小脑当前在可供给窗口内，主风险暂未从输入侧抬头。"

    anchor_reason: list[str] = []
    suggested_action: list[str] = []
    for model in models:
        if model["state"] != "稳态":
            anchor_reason.append(f"{model['name']}：{model['anchor_reason']}")
            suggested_action.append(f"{model['name']}：{model['suggested_action']}")

    if not anchor_reason:
        anchor_reason.append("QwenNext 最近样本未出现输入越阈，当前巡检重心可继续放在连通性与峰值时延。")
    if not suggested_action:
        suggested_action.append("保持当前路由，继续观察 QwenNext 的实时输入预算比。")

    history_layers = _intelligence_history_layers(entries)

    return {
        "title": "智能链核心巡检",
        "overview": overview,
        "models": models,
        "anchor_reason": anchor_reason[:2],
        "suggested_action": suggested_action[:2],
        "history_layers": history_layers,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def siqqis_intelligence_core_patrol():
    """智能链核心巡检 — PERF-ASYNC-01: def → 线程池。"""
    try:
        return _build_intelligence_core_patrol(_load_intelligence_core_entries())
    except Exception as e:
        return {
            "title": "智能链核心巡检",
            "overview": "核心巡检暂时离线，当前无法完成三核态势聚合。",
            "models": [],
            "anchor_reason": [f"巡检聚合失败：{e}"],
            "suggested_action": ["检查 model_usage_unified 日志与智能链聚合逻辑。"],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


def siqqis_model_live(refresh: bool = Query(False, description="强制刷新快照（诊断；常态读缓存）")):
    """智能链·模型实况 — PERF-ASYNC-01: def → 线程池。"""
    cache = get_siqqis_model_live_cache()
    return cache.get_snapshot(refresh=refresh)


def siqqis_model_call_monitor(
    tail: int = Query(2500, ge=100, le=20000, description="JSONL 尾部最大行数"),
    recent: int = Query(20, ge=1, le=100, description="最近调用条数"),
    errors_only: bool = Query(False, description="仅失败样本"),
    source: str = Query("", description="来源包含过滤（小写子串）"),
):
    """智能链·远端模型脉搏 — PERF-ASYNC-01: def → 线程池。"""
    try:
        entries = _tail_jsonl_entries(_DATA_ROOT / "model_usage_unified.jsonl", limit=tail)
        today_utc = datetime.now(timezone.utc).date()
        payload = build_model_call_monitor_payload(
            entries,
            today_utc=today_utc,
            recent_limit=recent,
            errors_only=errors_only,
            source_filter=source,
        )
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        return payload
    except Exception as e:
        return {
            "error": str(e),
            "summary": {},
            "groups": {},
            "source_distribution": [],
            "recent_calls": [],
            "window_size": 0,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


def siqqis_telemetry(refresh: bool = Query(False, description="强制刷新快照（诊断）")):
    """系统遥测 — PERF-ASYNC-01: def → 线程池。"""
    cache = get_siqqis_telemetry_cache()
    payload = cache.get_snapshot(refresh=refresh)
    out = {k: v for k, v in payload.items() if k != "generated_at"}
    return out


async def siqqis_action(request: Request):
    """硅炁·操控动作分发器"""
    import subprocess as _sp

    body = await request.json()
    action = body.get("action", "")
    base_dir = Path(__file__).parent.parent

    ACTIONS = {
        "governance": {
            "cmd": [sys.executable, str(base_dir / "scripts" / "governance_health_check.py"), "--quick"],
            "label": "治理检查",
            "writer_id": "api_settings_siqqis_dashboard_governance",
        },
        "reindex": {
            "cmd": [sys.executable, str(base_dir / "scripts" / "build_all_indexes.py")],
            "label": "重建索引",
        },
        "retro": {
            "cmd": [sys.executable, str(base_dir / "scripts" / "agent_router.py"), "retro-done"],
            "label": "触发复盘",
        },
        "refresh": {
            "cmd": None,
            "label": "刷新",
        },
        "agent-status": {
            "cmd": [sys.executable, str(base_dir / "scripts" / "agent_router.py"), "status"],
            "label": "路由状态",
        },
        "chain-log": {
            "cmd": None,
            "label": "链路日志",
        },
        "model-refresh": {
            "cmd": None,
            "label": "刷新模型状态",
        },
        "cost-report": {
            "cmd": None,
            "label": "成本报告",
        },
    }

    spec = ACTIONS.get(action)
    if not spec:
        return {"ok": False, "message": f"未知操作: {action}"}

    if spec["cmd"] is None:
        return {"ok": True, "message": f"{spec['label']}：请刷新面板查看最新数据"}

    try:
        import os as _os

        _run_env = {**_os.environ}
        if spec.get("writer_id"):
            _run_env["SIQQIS_WRITER_ID"] = spec["writer_id"]
        result = _sp.run(spec["cmd"], capture_output=True, text=True, timeout=60, cwd=str(base_dir), env=_run_env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode == 0:
            output_lines = result.stdout.strip().split("\n")
            summary = output_lines[-1] if output_lines else "完成"
            return {"ok": True, "message": f"{spec['label']}完成: {summary[:100]}"}
        else:
            return {"ok": False, "message": f"{spec['label']}失败: {result.stderr[:200]}"}
    except _sp.TimeoutExpired:
        return {"ok": False, "message": f"{spec['label']}超时(60s)"}
    except Exception as e:
        return {"ok": False, "message": f"{spec['label']}异常: {str(e)[:200]}"}


# ===================================================================
#  硅炁·系统内核事件推送 (B5)
# ===================================================================

_kernel_events: list = []
_KERNEL_EVENT_MAX = 50


def push_kernel_event(level: str, message: str, **extra):
    """供守护进程/return hook调用，推送内核事件"""
    from datetime import datetime, timezone

    evt = {"ts": datetime.now(timezone.utc).isoformat(), "level": level, "message": message, **extra}
    _kernel_events.append(evt)
    if len(_kernel_events) > _KERNEL_EVENT_MAX:
        _kernel_events.pop(0)
    try:
        _append_kernel_event_file(evt)
    except OSError:
        pass


def siqqis_kernel_events():
    """获取最近的系统内核事件 — PERF-ASYNC-01: def → 线程池。"""
    events = _read_kernel_events_recent(limit=80)
    events.extend(list(_kernel_events))
    fallback_used = False
    # 手数层数的自制根（原 `Path(__file__).parent.parent` = services/）会让 chain_logs 支路永久失明，
    # 与 snapshot_core 同源走数据根单点出口。
    from siqqis_core.services.siqqis.snapshot_core import _pick_data

    chain_log_dir = _pick_data("chain_logs")
    if chain_log_dir.exists() and len(events) < 10:
        logs = sorted(chain_log_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:5]
        for lf in logs:
            try:
                lines = lf.read_text(encoding="utf-8").strip().split("\n")
                for line in lines[-2:]:
                    entry = json.loads(line)
                    if entry.get("event") in ("return", "route"):
                        events.append(
                            {
                                "ts": entry.get("ts", ""),
                                "level": "success" if entry.get("status") == "success" else "info",
                                "message": f"{entry.get('agent_name', '?')} {entry.get('event', '?')}",
                                "agent": entry.get("agent_id", ""),
                            }
                        )
            except Exception:
                continue
        fallback_used = True
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for event in sorted(events, key=lambda e: str(e.get("ts", "")), reverse=True):
        event_key = f"{event.get('ts','')}|{event.get('level','')}|{event.get('message','')}"
        if event_key in seen:
            continue
        seen.add(event_key)
        deduped.append(event)
    try:
        _sp = str(KERNEL_EVENTS_FILE.relative_to(BASE_DIR))
    except ValueError:
        try:
            _sp = str(KERNEL_EVENTS_FILE.relative_to(_DATA_ROOT.parent))
        except ValueError:
            _sp = str(KERNEL_EVENTS_FILE)
    meta = {
        "source_path": _sp,
        "time_field": "event.ts",
        "freshness_basis": "persisted_kernel_event_log",
        "fallback_chain_logs_used": fallback_used,
        "memory_buffer_size": len(_kernel_events),
    }
    return {"events": deduped[:20], "meta": meta}


async def siqqis_kernel_push(request: Request):
    """守护进程推送内核事件"""
    body = await request.json()
    push_kernel_event(
        body.get("level", "info"),
        body.get("message", ""),
        **{k: v for k, v in body.items() if k not in ("level", "message")},
    )
    return {"ok": True}
