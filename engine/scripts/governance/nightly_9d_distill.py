"""
9D-DNC: 九维蒸馏夜循环 (9D Distill Night Cycle)。

白天自然积累执行数据（gate/route/return/spot_check/pitfall），
夜间零 LLM 聚合 + 可选深度蒸馏（副脑+32B）。

四步流程：
  S1 聚合  — 按日期+模型身份分组统计 chain_logs + routing_log
  S2 合规  — 真实 confirm_lock/drift_lock 命中率、越权率
  S3 镜像  — 对比不同 selected_mirror 下的 spot_check 通过率
  S4 蒸馏  — 写入 pitfalls/anchors/subconscious 缓存

深度蒸馏（可选，仅在触发条件满足时用副脑+32B）:
  S5 认知蒸馏 — 调用 cognitive_distill 生成规则草稿

修改前置条件:
- data/chain_logs/ 目录存在
- data/agent_inbox/system_state.json 可读
- config/sub_brain.py 副脑单一源可用

修改约束:
- S1-S4 零 LLM 调用，纯文件 I/O
- S5 仅在触发条件下调用本地模型（副脑/32B），不调用云端 API
- 输出写入 data/nightly_distill/，不直接修改 .cursor/rules/
"""

from __future__ import annotations

import json
import logging
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger(__name__)

CHAIN_LOG_DIR = _PROJECT_ROOT / "data" / "chain_logs"
ROUTING_LOG_DIR = _PROJECT_ROOT / "data" / "session_runtime"
FEEDBACK_AGG = _PROJECT_ROOT / "data" / "siqqis_core" / "feedback_aggregation.json"
PITFALLS_FILE = _PROJECT_ROOT / "data" / "agent_memory" / "pitfalls.json"
NIGHTLY_DIR = _PROJECT_ROOT / "data" / "nightly_distill"
SUBCONSCIOUS_CACHE = _PROJECT_ROOT / "data" / "cognitive_distill" / "_subconscious_cache.json"

DEEP_DISTILL_TRIGGERS = {
    "spot_check_fail_rate": 0.20,
    "new_pitfalls_per_day": 3,
    "governance_score_decline_days": 3,
}


def _ensure_dirs():
    NIGHTLY_DIR.mkdir(parents=True, exist_ok=True)


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


# ── S1: 聚合 ─────────────────────────────────────────────────────


def s1_aggregate(date_str: Optional[str] = None) -> Dict[str, Any]:
    """按日期聚合 chain_logs 中的 route/return 事件。零 LLM。"""
    target_date = date_str or _today_str()
    stats: Dict[str, Any] = {
        "date": target_date,
        "total_routes": 0,
        "total_returns": 0,
        "by_agent": defaultdict(lambda: {"routes": 0, "returns": 0}),
        "by_model_profile": defaultdict(int),
        "by_mirror": defaultdict(int),
        "lock_events": {"confirm_lock": 0, "drift_lock": 0},
        "errors": 0,
    }

    if not CHAIN_LOG_DIR.exists():
        return dict(stats)

    for trace_file in CHAIN_LOG_DIR.glob("*.jsonl"):
        for entry in _read_jsonl(trace_file):
            ts = entry.get("ts", entry.get("timestamp", ""))
            if not ts.startswith(target_date):
                continue

            phase = entry.get("phase", "")
            agent = entry.get("agent_id", "unknown")

            if phase == "route":
                stats["total_routes"] += 1
                stats["by_agent"][agent]["routes"] += 1
                sub_pack = entry.get("subconscious_pack") or {}
                gate = sub_pack.get("model_gate") or {}
                mp = gate.get("model_profile", "unknown")
                mirror = sub_pack.get("selected_mirror", "unknown")
                stats["by_model_profile"][mp] += 1
                stats["by_mirror"][mirror] += 1
            elif phase == "return":
                stats["total_returns"] += 1
                stats["by_agent"][agent]["returns"] += 1
            elif phase == "error":
                stats["errors"] += 1

            if entry.get("confirm_lock", {}).get("active"):
                stats["lock_events"]["confirm_lock"] += 1
            if entry.get("drift_lock", {}).get("active"):
                stats["lock_events"]["drift_lock"] += 1

    stats["by_agent"] = dict(stats["by_agent"])
    stats["by_model_profile"] = dict(stats["by_model_profile"])
    stats["by_mirror"] = dict(stats["by_mirror"])
    return stats


# ── S2: 合规分析 ──────────────────────────────────────────────────


def s2_compliance(date_str: Optional[str] = None) -> Dict[str, Any]:
    """统计 confirm_lock/drift_lock 命中率和越权率。零 LLM。"""
    target_date = date_str or _today_str()
    metrics = {
        "date": target_date,
        "total_route_attempts": 0,
        "blocked_by_confirm_lock": 0,
        "blocked_by_drift_lock": 0,
        "violations": 0,
        "compliance_rate": 1.0,
    }

    if not CHAIN_LOG_DIR.exists():
        return metrics

    for trace_file in CHAIN_LOG_DIR.glob("*.jsonl"):
        for entry in _read_jsonl(trace_file):
            ts = entry.get("ts", entry.get("timestamp", ""))
            if not ts.startswith(target_date):
                continue

            phase = entry.get("phase", "")
            if phase != "route":
                continue

            metrics["total_route_attempts"] += 1
            ok = entry.get("ok", True)
            error = entry.get("error", "")

            if not ok and "confirm_lock" in str(error):
                metrics["blocked_by_confirm_lock"] += 1
            elif not ok and "drift_lock" in str(error):
                metrics["blocked_by_drift_lock"] += 1

            if entry.get("violation"):
                metrics["violations"] += 1

    total = metrics["total_route_attempts"]
    if total > 0:
        metrics["compliance_rate"] = 1.0 - (metrics["violations"] / total)

    return metrics


# ── S3: 镜像效果评估 ──────────────────────────────────────────────


def s3_mirror_evaluation(date_str: Optional[str] = None) -> Dict[str, Any]:
    """按 selected_mirror 分组统计 spot_check 通过率。零 LLM。"""
    target_date = date_str or _today_str()
    mirror_stats: Dict[str, Dict[str, int]] = defaultdict(lambda: {"total": 0, "pass": 0, "fail": 0})

    try:
        from siqqis_core.data_service import SiqqisCoreDataService

        svc = SiqqisCoreDataService()
        events = svc.get_feedback(feedback_type="spot_check", severity=None, hours=48, limit=200)
        for evt in events:
            ts = evt.get("timestamp", evt.get("ts", ""))
            if not str(ts).startswith(target_date):
                continue
            data = evt.get("data") or {}
            mirror = data.get("selected_mirror", "unknown")
            overall = (data.get("overall") or "").lower()
            mirror_stats[mirror]["total"] += 1
            if overall == "pass":
                mirror_stats[mirror]["pass"] += 1
            elif overall in ("fail", "partial"):
                mirror_stats[mirror]["fail"] += 1
    except Exception as e:
        logger.debug("S3 feedback_events 不可用: %s", e)

    result: Dict[str, Any] = {"date": target_date, "by_mirror": {}}
    for mirror, counts in mirror_stats.items():
        total = counts["total"]
        pass_rate = counts["pass"] / total if total > 0 else 0.0
        result["by_mirror"][mirror] = {
            "total": total,
            "pass": counts["pass"],
            "fail": counts["fail"],
            "pass_rate": round(pass_rate, 4),
        }

    return result


# ── S4: 蒸馏写入 ──────────────────────────────────────────────────


def s4_distill_write(
    s1: Dict[str, Any],
    s2: Dict[str, Any],
    s3: Dict[str, Any],
) -> Dict[str, Any]:
    """将 S1-S3 结论写盘。零 LLM。"""
    _ensure_dirs()

    date_str = s1.get("date", _today_str())
    summary = {
        "date": date_str,
        "generated_at": datetime.now().isoformat(),
        "aggregate": s1,
        "compliance": s2,
        "mirror_evaluation": s3,
        "recommendations": [],
    }

    # 自动生成建议
    if s2.get("compliance_rate", 1.0) < 0.9:
        summary["recommendations"].append("合规率低于90%，建议检查 confirm_lock/drift_lock 触发条件")

    best_mirror = None
    best_rate = -1.0
    for mirror, info in (s3.get("by_mirror") or {}).items():
        if info.get("total", 0) >= 3 and info.get("pass_rate", 0) > best_rate:
            best_rate = info["pass_rate"]
            best_mirror = mirror
    if best_mirror:
        summary["recommendations"].append(f"最优镜像：{best_mirror}（通过率 {best_rate:.1%}），建议作为默认")
        summary["recommended_mirror"] = best_mirror

    total_routes = s1.get("total_routes", 0)
    total_returns = s1.get("total_returns", 0)
    if total_routes > 0 and total_returns < total_routes * 0.7:
        summary["recommendations"].append(f"return 率偏低（{total_returns}/{total_routes}），检查专工是否正常 return")

    output_path = NIGHTLY_DIR / f"distill_{date_str}.json"
    output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # 清除潜意识缓存，强制下次 route 时重新构建
    if SUBCONSCIOUS_CACHE.exists():
        try:
            SUBCONSCIOUS_CACHE.unlink()
            summary["subconscious_cache_cleared"] = True
        except Exception:
            pass

    return summary


# ── S5: 深度蒸馏（可选，副脑+32B）─────────────────────────────────


def _should_trigger_deep_distill(s2: Dict[str, Any], s3: Dict[str, Any]) -> tuple[bool, str]:
    """判断是否触发深度蒸馏。"""
    reasons = []

    if s2.get("compliance_rate", 1.0) < 0.80:
        reasons.append(f"compliance_rate={s2['compliance_rate']:.2f}<0.80")

    total_spot = sum(info.get("total", 0) for info in (s3.get("by_mirror") or {}).values())
    total_fail = sum(info.get("fail", 0) for info in (s3.get("by_mirror") or {}).values())
    if total_spot > 0 and total_fail / total_spot > DEEP_DISTILL_TRIGGERS["spot_check_fail_rate"]:
        reasons.append(f"spot_check_fail_rate={total_fail/total_spot:.2f}")

    try:
        pitfalls = json.loads(PITFALLS_FILE.read_text(encoding="utf-8")) if PITFALLS_FILE.exists() else []
        today = _today_str()
        today_pitfalls = [p for p in pitfalls if str(p.get("created_at", p.get("created", ""))).startswith(today)]
        if len(today_pitfalls) >= DEEP_DISTILL_TRIGGERS["new_pitfalls_per_day"]:
            reasons.append(f"new_pitfalls_today={len(today_pitfalls)}")
    except Exception:
        pass

    return bool(reasons), "; ".join(reasons)


def s5_deep_distill(trigger_reason: str) -> Dict[str, Any]:
    """深度蒸馏：先用副脑做模式识别，再用 32B 做规则草案生成。"""
    result = {
        "triggered": True,
        "reason": trigger_reason,
        "sub_brain_analysis": "",
        "rule_drafts": 0,
        "errors": [],
    }

    # 步骤 A：副脑做模式识别（如可用）
    try:
        from services.local_llm_client import call_sub_brain_sync
        from config.sub_brain import SUB_BRAIN_DISPLAY_NAME

        nightly_files = sorted(NIGHTLY_DIR.glob("distill_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        context_parts = []
        for f in nightly_files[:3]:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                context_parts.append(json.dumps(data.get("recommendations", []), ensure_ascii=False))
            except Exception:
                continue

        if context_parts:
            prompt = (
                f"以下是最近{len(context_parts)}天的夜间蒸馏建议摘要：\n"
                + "\n---\n".join(context_parts)
                + "\n\n请识别反复出现的模式，给出≤3条系统性改进建议。"
                "格式：每条一行，前缀序号。只输出建议，不要重复原文。"
            )
            llm_result = call_sub_brain_sync(
                prompt=prompt,
                system_prompt="你是 SIQQIS_CORE 认知演化引擎的深度分析模块。",
                max_tokens=400,
                temperature=0.2,
            )
            if llm_result.ok and llm_result.content:
                result["sub_brain_analysis"] = llm_result.content.strip()
                logger.info("%s 模式识别完成", SUB_BRAIN_DISPLAY_NAME)
    except Exception as e:
        result["errors"].append(f"sub_brain: {e}")
        logger.debug("副脑模式识别不可用: %s", e)

    # 步骤 B：32B 规则草案（通过 cognitive_distill）
    try:
        from siqqis_core.src.siqqis_core.scripts.cognitive_distill import distill_patterns

        distill_result = distill_patterns(hours=24, min_frequency=2, max_drafts=3)
        if distill_result.get("ok"):
            result["rule_drafts"] = distill_result.get("drafts_generated", 0)
            logger.info("认知蒸馏完成，生成 %d 条草案", result["rule_drafts"])
    except Exception as e:
        result["errors"].append(f"cognitive_distill: {e}")
        logger.debug("认知蒸馏不可用: %s", e)

    # 步骤 C：认知原子蒸馏（成熟 pattern → atoms.jsonl）
    try:
        from scripts.agent.cognitive_distiller import run_distill, write_atoms, gc_expired

        new_atoms = run_distill(min_evidence=2)
        if new_atoms:
            written = write_atoms(new_atoms)
            result["cognitive_atoms"] = written
            logger.info("认知原子蒸馏完成，新增 %d 条原子", written)
        expired = gc_expired()
        if expired:
            result["atoms_expired"] = expired
            logger.info("清理过期原子 %d 条", expired)
    except Exception as e:
        result["errors"].append(f"cognitive_distiller: {e}")
        logger.debug("认知原子蒸馏不可用: %s", e)

    # 写盘
    _ensure_dirs()
    deep_path = NIGHTLY_DIR / f"deep_distill_{_today_str()}.json"
    deep_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    return result


# ── 主流程 ────────────────────────────────────────────────────────


def run_nightly_cycle(date_str: Optional[str] = None, force_deep: bool = False) -> Dict[str, Any]:
    """执行完整 9D-DNC 夜循环。

    Args:
        date_str: 目标日期（默认今天）。
        force_deep: 强制触发深度蒸馏。

    Returns:
        完整夜循环结果。
    """
    _ensure_dirs()
    target = date_str or _today_str()
    logger.info("9D-DNC 夜循环启动 (date=%s)", target)

    s1 = s1_aggregate(target)
    logger.info("S1 聚合完成: routes=%d, returns=%d", s1["total_routes"], s1["total_returns"])

    s2 = s2_compliance(target)
    logger.info("S2 合规完成: compliance_rate=%.2f", s2["compliance_rate"])

    s3 = s3_mirror_evaluation(target)
    logger.info("S3 镜像评估完成: %d 种镜像", len(s3.get("by_mirror", {})))

    s4 = s4_distill_write(s1, s2, s3)
    logger.info("S4 蒸馏写盘完成: %d 条建议", len(s4.get("recommendations", [])))

    deep_result = None
    should_deep, deep_reason = _should_trigger_deep_distill(s2, s3)
    if force_deep or should_deep:
        reason = deep_reason if should_deep else "force_deep"
        logger.info("S5 深度蒸馏触发: %s", reason)
        deep_result = s5_deep_distill(reason)
        logger.info(
            "S5 完成: 副脑分析=%d字, 规则草案=%d条",
            len(deep_result.get("sub_brain_analysis", "")),
            deep_result.get("rule_drafts", 0),
        )

    result = {
        "ok": True,
        "date": target,
        "completed_at": datetime.now().isoformat(),
        "s1_aggregate": s1,
        "s2_compliance": s2,
        "s3_mirror": s3,
        "s4_distill": s4,
        "s5_deep": deep_result,
    }

    report_path = NIGHTLY_DIR / f"cycle_report_{target}.json"
    report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("9D-DNC 夜循环完成 → %s", report_path)

    return result


def _main():
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    parser = argparse.ArgumentParser(description="9D-DNC 九维蒸馏夜循环")
    parser.add_argument("--date", default=None, help="目标日期 (YYYY-MM-DD)")
    parser.add_argument("--force-deep", action="store_true", help="强制触发深度蒸馏")
    args = parser.parse_args()

    result = run_nightly_cycle(date_str=args.date, force_deep=args.force_deep)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    _main()
