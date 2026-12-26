#!/usr/bin/env python3
"""
周复盘补强：多源快照 + 机器可读归因候选（对齐 RETRO_2026_04_WEEKLY_REAL_LOG_REVIEW §7）。

只读聚合：latest_check、capability_manifest、chain_logs 活跃度、近 N 天短记忆文件数。
可选 --write 落盘 data/governance/weekly_capability_gap_report.json。

用法:
  python scripts/governance/weekly_capability_gap_report.py
  python scripts/governance/weekly_capability_gap_report.py --days 7 --json --write
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _chain_log_parsed(base: Path, days: int) -> dict[str, Any]:
    from scripts.governance.chain_log_json_rollup import rollup_chain_logs

    return rollup_chain_logs(base, days, exclude_noise=True, top_n=15)


def _chain_log_stats(base: Path, days: int) -> dict[str, Any]:
    chain = base / "data" / "chain_logs"
    if not chain.exists():
        return {
            "chain_log_files_recent": 0,
            "lines_scanned": 0,
            "lines_substring_route": 0,
            "lines_substring_return": 0,
            "days": days,
        }
    cutoff = time.time() - max(days, 1) * 86400
    files = [f for f in chain.glob("*.jsonl") if f.stat().st_mtime >= cutoff]
    route_hits = return_hits = lines_scanned = 0
    for fp in files:
        try:
            raw = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            lines_scanned += 1
            if '"route"' in line or "'route'" in line:
                route_hits += 1
            if '"return"' in line or "'return'" in line:
                return_hits += 1
    return {
        "chain_log_files_recent": len(files),
        "lines_scanned": lines_scanned,
        "lines_substring_route": route_hits,
        "lines_substring_return": return_hits,
        "days": days,
    }


def _session_memory_file_count(base: Path, days: int) -> dict[str, Any]:
    session_dir = base / "docs" / "_cursor_session"
    if not session_dir.exists():
        return {"session_memory_days": days, "dated_md_files": 0, "dates": []}
    today = date.today()
    want = {(today - timedelta(days=i)).isoformat() for i in range(max(days, 1))}
    found: list[str] = []
    for p in session_dir.glob("*.md"):
        name = p.stem
        if name in want:
            found.append(name)
    found.sort()
    return {"session_memory_days": days, "dated_md_files": len(found), "dates": found}


def _session_context_signal_summary(base: Path, days: int) -> dict[str, Any]:
    ctx = base / ".cursor" / "rules" / "session-context.mdc"
    summary = {
        "present": False,
        "decisions_count": 0,
        "open_loops_count": 0,
        "architecture_updates_count": 0,
        "session_memory_coverage": 0.0,
        "recall_status": "cold",
    }
    if not ctx.exists():
        return summary
    try:
        text = ctx.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return summary
    section = ""
    decisions = open_loops = architecture = 0
    for line in text.splitlines():
        stripped = line.strip()
        if "近期关键决策" in stripped:
            section = "decisions"
            continue
        if "未解决问题" in stripped or "待办事项" in stripped:
            section = "open_loops"
            continue
        if "架构变更" in stripped or "重要结论" in stripped:
            section = "architecture"
            continue
        if re.match(r"^\d+\.\s+.+", stripped):
            if section == "decisions":
                decisions += 1
            elif section == "open_loops":
                open_loops += 1
            elif section == "architecture":
                architecture += 1
    session_days = _session_memory_file_count(base, days)
    coverage = round((session_days.get("dated_md_files", 0) / max(days, 1)), 2)
    recall_status = (
        "strong" if coverage >= 0.6 and decisions > 0 else ("partial" if coverage > 0 or decisions > 0 else "cold")
    )
    return {
        "present": True,
        "decisions_count": decisions,
        "open_loops_count": open_loops,
        "architecture_updates_count": architecture,
        "session_memory_coverage": coverage,
        "recall_status": recall_status,
    }


def _manifest_gaps(manifest: dict[str, Any] | None) -> dict[str, Any]:
    if not manifest:
        return {
            "dimensions_low_total": [],
            "broken_edges_sample": [],
            "broken_edges_count": 0,
            "manifest_present": False,
        }
    dims = manifest.get("dimensions") or {}
    low: list[dict[str, Any]] = []
    if isinstance(dims, dict):
        for dim_id, data in dims.items():
            if not isinstance(data, dict):
                continue
            sc = data.get("score") or {}
            total = sc.get("total")
            t3 = sc.get("T3_integrated")
            if total is not None and float(total) < 3.5:
                low.append(
                    {
                        "dimension_id": dim_id,
                        "total": total,
                        "T3_integrated": t3,
                    }
                )
    cg = manifest.get("connectivity_graph") or {}
    edges = cg.get("edges") or []
    broken: list[dict[str, Any]] = []
    if isinstance(edges, list):
        for e in edges:
            if not isinstance(e, dict):
                continue
            if e.get("verified") is False or e.get("status") == "broken":
                broken.append(
                    {
                        "from": e.get("from"),
                        "to": e.get("to"),
                        "status": e.get("status"),
                    }
                )
    return {
        "manifest_present": True,
        "dimensions_low_total": sorted(low, key=lambda x: float(x.get("total") or 0))[:12],
        "broken_edges_count": len(broken),
        "broken_edges_sample": broken[:24],
    }


def _latest_check_summary(lc: dict[str, Any] | None) -> dict[str, Any]:
    if not lc:
        return {"present": False}
    failed: list[str] = []
    warned: list[str] = []
    for c in lc.get("checks") or []:
        if not isinstance(c, dict):
            continue
        name = c.get("check")
        st = c.get("status")
        if st == "fail" and name:
            failed.append(str(name))
        elif st == "warn" and name:
            warned.append(str(name))
    return {
        "present": True,
        "timestamp": lc.get("timestamp"),
        "governance_score": lc.get("governance_score"),
        "failed_checks": failed,
        "warn_checks": warned,
    }


def _suggested_actions(
    lc_sum: dict[str, Any],
    manifest_gaps: dict[str, Any],
    chain_stats: dict[str, Any],
    chain_parsed: dict[str, Any],
    continuity_signals: dict[str, Any],
) -> list[dict[str, str]]:
    """启发式下一刀，供周报/夜巡消费；非唯一真相。"""
    out: list[dict[str, str]] = []
    if "uncommitted_changes" in (lc_sum.get("failed_checks") or []):
        out.append(
            {
                "id": "P1-1-git-freshness",
                "track": "writeback_governance",
                "hint": (
                    "未提交超阈：先跑 python scripts/governance/inventory_uncommitted_for_governance.py "
                    "核对与 check_uncommitted_changes 同源计数；再分批 commit 或治理收口"
                ),
            }
        )
    if "chain_continuity" in (lc_sum.get("warn_checks") or []):
        out.append(
            {
                "id": "P1-1-chain-continuity",
                "track": "writeback_governance",
                "hint": (
                    "链哈希断裂：看 latest_check checks[].break_buckets / break_samples；"
                    "SSOT docs/platform/CHAIN_CONTINUITY_BREAK_BUCKETS_SSOT.md"
                ),
            }
        )
    if "log_health" in (lc_sum.get("warn_checks") or []):
        out.append(
            {
                "id": "P1-1-log-health",
                "track": "writeback_governance",
                "hint": (
                    "日志巡检告警：在 latest_check.checks 取 check=log_health 的 server_jsonl / violations；"
                    "SSOT docs/platform/LOG_HEALTH_SERVER_JSONL_SSOT.md；"
                    "可跑 python scripts/governance/log_governance.py --check"
                ),
            }
        )
    if manifest_gaps.get("broken_edges_count", 0) > 0:
        out.append(
            {
                "id": "P0-manifest-connectivity",
                "track": "observability_ledger",
                "hint": "修复 manifest connectivity 中 broken 边或更正契约，避免技能树自证被掏空",
            }
        )
    if manifest_gaps.get("dimensions_low_total"):
        out.append(
            {
                "id": "P0-manifest-dimension-score",
                "track": "observability_ledger",
                "hint": "对 T3/total 偏低维度补探针或接入边，统一 manifest 主账本",
            }
        )
    if chain_stats.get("lines_scanned", 0) > 3000:
        out.append(
            {
                "id": "P1-2-chain-volume",
                "track": "log_attribution",
                "hint": "链日志量大：推进 JSON 解析聚类（phase/recommended_chain）替代子串统计",
            }
        )
    failure_top = list(chain_parsed.get("failure_taxonomy_top") or [])
    if failure_top:
        out.append(
            {
                "id": "P0-failure-taxonomy-driver",
                "track": "state_to_route",
                "hint": f"把失败族谱高频项 {failure_top[0][0]} 接入周报主摘要、治理态势与专工默认防呆",
            }
        )
    if continuity_signals.get("recall_status") != "strong" or continuity_signals.get("open_loops_count", 0) > 0:
        out.append(
            {
                "id": "P0-continuity-recall",
                "track": "experience_to_state",
                "hint": "补强 session-context 与短记忆回写，让 open loops / why_decided 稳定进入治理主摘要",
            }
        )
    if not out:
        out.append(
            {
                "id": "baseline-ok",
                "track": "general",
                "hint": "当前快照无触发项；仍建议每周跑 global_retro_recon collect + 本报告",
            }
        )
    return out


def _governance_display(
    lc_sum: dict[str, Any],
    manifest_gaps: dict[str, Any],
    task_cluster_summary: dict[str, Any],
    continuity_signals: dict[str, Any],
) -> dict[str, Any]:
    primary_failure = ""
    failure_top = list(task_cluster_summary.get("failure_taxonomy_top") or [])
    if failure_top:
        primary_failure = str(failure_top[0][0] or "")
    capability_pressure = "low"
    if manifest_gaps.get("broken_edges_count", 0) > 0 or len(manifest_gaps.get("dimensions_low_total") or []) >= 2:
        capability_pressure = "high"
    elif manifest_gaps.get("dimensions_low_total"):
        capability_pressure = "medium"
    continuity_pressure = (
        "high"
        if continuity_signals.get("recall_status") == "cold"
        else ("medium" if continuity_signals.get("open_loops_count", 0) > 0 else "low")
    )
    risk_posture = "stable_committed"
    if primary_failure or capability_pressure == "high" or continuity_pressure == "high":
        risk_posture = "guarded"
    focus = []
    if primary_failure:
        focus.append(f"failure:{primary_failure}")
    if capability_pressure != "low":
        focus.append(f"capability_pressure:{capability_pressure}")
    if continuity_pressure != "low":
        focus.append(f"continuity:{continuity_pressure}")
    if lc_sum.get("failed_checks"):
        focus.append(f"failed_checks:{len(lc_sum.get('failed_checks') or [])}")
    return {
        "risk_posture": risk_posture,
        "primary_failure_taxonomy": primary_failure,
        "capability_pressure": capability_pressure,
        "continuity_pressure": continuity_pressure,
        "focus": focus[:4],
    }


def build_weekly_capability_gap_report(base: Path, days: int = 7) -> dict[str, Any]:
    lc = _load_json(base / "data" / "governance" / "latest_check.json")
    mf = _load_json(base / "config" / "capability_manifest.json")
    lc_sum = _latest_check_summary(lc if isinstance(lc, dict) else None)
    mg = _manifest_gaps(mf if isinstance(mf, dict) else None)
    chain_stats = _chain_log_stats(base, days)
    chain_parsed = _chain_log_parsed(base, days)
    sess = _session_memory_file_count(base, days)
    continuity_signals = _session_context_signal_summary(base, days)
    task_cluster_summary = {
        "phase_top": (chain_parsed.get("phase_top") or [])[:10],
        "status_top": (chain_parsed.get("status_top") or [])[:10],
        "agent_id_top": (chain_parsed.get("agent_id_top") or [])[:10],
        "recommended_chain_top": (chain_parsed.get("recommended_chain_top") or [])[:10],
        "failure_taxonomy_top": (chain_parsed.get("failure_taxonomy_top") or [])[:10],
        "capability_pressure_top": (chain_parsed.get("capability_pressure_top") or [])[:10],
        "task_contract_top": (chain_parsed.get("task_contract_top") or [])[:10],
    }

    return {
        "schema_version": "weekly_capability_gap_report.v1.3",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "window_days": days,
        "latest_check": lc_sum,
        "manifest_gaps": mg,
        "chain_log_activity": chain_stats,
        "chain_log_parsed": chain_parsed,
        "task_cluster_summary": task_cluster_summary,
        "continuity_signals": continuity_signals,
        "governance_display": _governance_display(lc_sum, mg, task_cluster_summary, continuity_signals),
        "session_memory": sess,
        "suggested_next_actions": _suggested_actions(lc_sum, mg, chain_stats, chain_parsed, continuity_signals),
        "retro_ref": "docs/platform/RETRO_2026_04_WEEKLY_REAL_LOG_REVIEW.md",
        "wave_ref": "docs/platform/waves/WAVE_70_AI_CAPABILITY_STRENGTHENING_FROM_WEEKLY_RETRO.md",
        "wave_71_ref": "docs/platform/waves/WAVE_71_NEXT_QUEUE_AFTER_WAVE70.md",
        "skill_tree_hints_script": "scripts/governance/weekly_skill_tree_hints.py",
        "skill_tree_hints_output": "data/governance/weekly_skill_tree_hints.json",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Weekly capability gap snapshot for retro follow-up")
    ap.add_argument("--days", type=int, default=7, help="chain_logs mtime 窗口与短记忆日期窗口")
    ap.add_argument("--json", action="store_true", help="stdout 打印 JSON")
    ap.add_argument(
        "--write",
        action="store_true",
        help="写入 <base>/data/governance/weekly_capability_gap_report.json",
    )
    ap.add_argument("--base", type=Path, default=None, help="仓库根（默认本仓库）")
    args = ap.parse_args()
    root = args.base.resolve() if args.base else BASE
    rep = build_weekly_capability_gap_report(root, days=args.days)
    out_path = root / "data" / "governance" / "weekly_capability_gap_report.json"
    if args.write:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json or args.write:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        lc = rep["latest_check"]
        mg = rep["manifest_gaps"]
        print(
            f"score={lc.get('governance_score')} fail={lc.get('failed_checks')} "
            f"broken_edges={mg.get('broken_edges_count')} "
            f"chain_files={rep['chain_log_activity']['chain_log_files_recent']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
