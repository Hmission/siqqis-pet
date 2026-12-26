"""零碎的治理健康子检查（plan_digest / confidence_calibration / unknown_unknowns）。

从 governance_health_check.py 拆出。每个 check 都是自治的，外部接口：
- check_plan_digest_index(policy)
- check_confidence_calibration(policy)
- check_unknown_unknowns(policy)
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _get_data_root

    DATA_ROOT = _get_data_root()
except Exception:
    DATA_ROOT = BASE_DIR / "data"

_VALID_DIGESTION_TIERS = frozenset({"digest_now", "digest_gated", "digest_deferred"})
_PLAN_DIGEST_STALE_DAYS = 90


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(BASE_DIR)).replace("\\", "/")
    except ValueError:
        return str(path)


def _parse_iso_utc(s: object) -> datetime | None:
    if not s or not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (ValueError, TypeError, OSError):
        return None


def check_plan_digest_index(policy: Dict) -> Dict:
    """演进消化索引：JSON 可解析、digestion_tier 合法、gated 须有 unblock_conditions。"""
    path = DATA_ROOT / "governance" / "plan_digest_index.json"
    check_name = "plan_digest_index"
    if not path.exists():
        return {
            "check": check_name,
            "status": "warn",
            "message": f"缺少 {_display_path(path)}，演进消化索引未初始化",
            "path": _display_path(path),
            "entry_count": 0,
            "digestion_counts": {"digest_now": 0, "digest_gated": 0, "digest_deferred": 0},
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as e:
        return {
            "check": check_name,
            "status": "fail",
            "message": f"plan_digest_index JSON 不可解析: {e}",
            "path": _display_path(path),
        }
    if not isinstance(data, dict):
        return {
            "check": check_name,
            "status": "fail",
            "message": "根类型须为 object",
            "path": _display_path(path),
        }
    entries = data.get("entries")
    if not isinstance(entries, list):
        return {
            "check": check_name,
            "status": "fail",
            "message": "entries 须为非空数组",
            "path": _display_path(path),
        }
    if len(entries) == 0:
        return {
            "check": check_name,
            "status": "warn",
            "message": "entries 为空",
            "path": _display_path(path),
            "entry_count": 0,
            "digestion_counts": {"digest_now": 0, "digest_gated": 0, "digest_deferred": 0},
        }

    bad_tier: List[str] = []
    gated_without_ub: List[str] = []
    review_missing: List[str] = []
    review_stale: List[str] = []
    counts = {"digest_now": 0, "digest_gated": 0, "digest_deferred": 0}
    now_utc = datetime.now(timezone.utc)
    for i, ent in enumerate(entries):
        if not isinstance(ent, dict):
            bad_tier.append(f"[{i}]")
            continue
        eid = str(ent.get("id", i))
        tier = ent.get("digestion_tier")
        if tier not in _VALID_DIGESTION_TIERS:
            bad_tier.append(eid)
        else:
            counts[tier] = counts.get(tier, 0) + 1
        if tier == "digest_gated":
            ub = ent.get("unblock_conditions")
            if not isinstance(ub, list) or not any(str(x).strip() for x in ub):
                gated_without_ub.append(eid)
        lr = _parse_iso_utc(ent.get("last_reviewed_at"))
        if lr is None:
            review_missing.append(eid)
        else:
            lr_utc = lr if lr.tzinfo else lr.replace(tzinfo=timezone.utc)
            age_days = (now_utc - lr_utc).days
            if age_days > _PLAN_DIGEST_STALE_DAYS:
                review_stale.append(f"{eid}({age_days}d)")

    status = "pass"
    messages: List[str] = []
    if bad_tier:
        status = "fail"
        messages.append(f"非法 digestion_tier: {', '.join(bad_tier[:12])}")
    if gated_without_ub:
        if status == "pass":
            status = "warn"
        messages.append(f"digest_gated 缺 unblock_conditions: {', '.join(gated_without_ub[:12])}")
    if review_missing:
        if status == "pass":
            status = "warn"
        messages.append(f"缺 last_reviewed_at: {', '.join(review_missing[:12])}")
    if review_stale:
        if status == "pass":
            status = "warn"
        messages.append(f"last_reviewed_at 超过{_PLAN_DIGEST_STALE_DAYS}天: {', '.join(review_stale[:8])}")

    return {
        "check": check_name,
        "status": status,
        "message": "; ".join(messages) if messages else "plan_digest_index 校验通过",
        "entry_count": len(entries),
        "digestion_counts": counts,
        "stale_review_days": _PLAN_DIGEST_STALE_DAYS,
        "review_missing_ids": review_missing[:20],
        "review_stale_preview": review_stale[:12],
        "path": _display_path(path),
    }


def check_confidence_calibration(policy: Dict) -> Dict:
    """RLIF 工程版：读取 confidence_calibration.jsonl 四象限分布（无文件则 skip）。"""
    check_name = "confidence_calibration"
    path = DATA_ROOT / "governance" / "confidence_calibration.jsonl"
    if not path.exists():
        return {
            "check": check_name,
            "status": "pass",
            "message": "尚无置信度校准样本",
            "samples": 0,
            "quadrants": {},
        }
    quadrants: Dict[str, int] = {}
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    for ln in lines[-300:]:
        try:
            o = json.loads(ln)
        except json.JSONDecodeError:
            continue
        q = str(o.get("quadrant") or "unknown")
        quadrants[q] = quadrants.get(q, 0) + 1
    status = "pass"
    msg = f"samples={sum(quadrants.values())}"
    hf = quadrants.get("high_conf_fail", 0)
    if hf >= 5:
        status = "warn"
        msg += f"; high_conf_fail={hf}（高置信失败偏多，建议复盘 pitfall）"
    return {
        "check": check_name,
        "status": status,
        "message": msg,
        "quadrants": quadrants,
        "samples": sum(quadrants.values()),
    }


def check_unknown_unknowns(policy: dict) -> dict:
    """破无明：三层引擎——交叉验真 + 孤儿探测 + 盲区探针。

    2026-04-22 T-05 修：原本只写 UNC，`api/governance_endpoints.py` 读本地
    → summary 89h 陈旧。改用 `utils.storage_roots.dual_write_data_json` 双写，
    这样 siqqis 面板与 probe 永远同步（详见 W1 DATA_ROOT 一致性公约）。
    """
    try:
        from scripts.governance.cross_validator import run_cross_validation
        from scripts.governance.orphan_detector import run_orphan_detection
        from scripts.governance.blind_spot_probe import run_blind_spot_probe

        cv = run_cross_validation()
        od = run_orphan_detection()
        bs = run_blind_spot_probe()

        drift = cv.get("total_drift_issues", 0)
        orphan = od.get("total_orphan_issues", 0)
        blind = bs.get("total_blind_spot_issues", 0)
        total = drift + orphan + blind

        import math

        ignorance_index = round(math.log10(max(total, 1)) * 25, 1)

        summary = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "drift_issues": drift,
            "orphan_issues": orphan,
            "blind_spot_issues": blind,
            "total_issues": total,
            "ignorance_index": ignorance_index,
            "cross_validation": cv.get("overall", "skip"),
            "orphan_detection": od.get("overall", "skip"),
            "blind_spot_probe": bs.get("overall", "skip"),
        }
        try:
            from scripts.governance.unknown_unknowns_triage import summarize_reports

            triage = summarize_reports(cv, od, bs)
            summary["triage"] = {
                "recommended_next_bucket": triage.get("recommended_next_bucket"),
                "top_buckets": triage.get("top_buckets", [])[:5],
                "top_owners": triage.get("top_owners", [])[:5],
            }
        except Exception as exc:
            summary["triage_error"] = str(exc)[:240]
        try:
            from utils.storage_roots import dual_write_data_json

            dual_write_data_json(
                "governance/unknown_unknowns_summary.json",
                json.dumps(summary, ensure_ascii=False, indent=2),
            )
        except Exception:
            summary_path = DATA_ROOT / "governance" / "unknown_unknowns_summary.json"
            summary_path.parent.mkdir(parents=True, exist_ok=True)
            summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

        if total > 500:
            status = "fail"
        elif total > 100:
            status = "warn"
        else:
            status = "pass"

        return {
            "check": "unknown_unknowns",
            "status": status,
            "detail": f"漂移={drift} 孤儿={orphan} 盲区={blind}",
            "drift": drift,
            "orphans": orphan,
            "blind_spots": blind,
            "total": total,
        }
    except Exception as exc:
        return {
            "check": "unknown_unknowns",
            "status": "error",
            "detail": f"三层引擎执行异常: {exc}",
        }


def check_engine_codex_health(policy: Dict) -> Dict:
    """ENGINE_CODEX 机读块与现役引擎路径完整性（见 check_engine_codex_integrity.py）。"""
    del policy  # 与兄弟 check 签名一致
    try:
        from scripts.governance.check_engine_codex_integrity import CODEX_PATH, run_check

        ok, payload = run_check()
        atlas_summary = {
            "engine_count": payload.get("engine_count", 0),
            "source_doc": str(CODEX_PATH.relative_to(BASE_DIR)).replace("\\", "/"),
            "source_version": payload.get("source_version", "unknown"),
            "generated_by": "scripts/kg/build_engine_atlas_projection.py",
            "by_plane": payload.get("by_plane", {}),
        }
        product_value = payload.get("product_value", {})
        errs = payload.get("errors") or []
        warns = payload.get("warnings") or []
        if not ok:
            return {
                "check": "engine_codex_health",
                "status": "fail",
                "message": "; ".join(errs)[:800],
                "engine_count": payload.get("engine_count", 0),
                "atlas": atlas_summary,
                "product_value": product_value,
                "warnings": warns[:20],
            }
        st = "warn" if warns else "pass"
        return {
            "check": "engine_codex_health",
            "status": st,
            "message": f"engines={payload.get('engine_count', 0)} " + (f"warnings={len(warns)}" if warns else "ok"),
            "engine_count": payload.get("engine_count", 0),
            "by_plane": payload.get("by_plane", {}),
            "atlas": atlas_summary,
            "product_value": product_value,
            "warnings": warns[:20],
        }
    except Exception as exc:
        return {
            "check": "engine_codex_health",
            "status": "error",
            "message": str(exc)[:240],
        }
