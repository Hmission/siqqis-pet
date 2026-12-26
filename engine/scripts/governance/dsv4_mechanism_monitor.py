"""
dsv4_mechanism_monitor.py — DS v4 pro 重校准机制健康监测（零 LLM）

追踪维度：
  D1) spot_check 精简模式使用率：lite vs full 调用分布
  D2) spot_check 精简模式通过率：lite 模式有否导致漏检回归
  D3) 成本分层分布：T0/T1/T2/T3 任务比例走势
  D4) 自我评估校准：agent_confidence vs 实际 spot_check 结果的象限分布
  D5) gate 输出精简度：非 verbose gate 实际去除字段数

数据源：
  - spot_check_traces.jsonl（含 mode/confidence 字段）
  - agent_routing_log/*.jsonl（含 cost_tier 字段）
  - confidence_calibration.jsonl

输出：
  data/governance/dsv4_mechanism_health.json — 全量 JSON 报告
  stdout — 人读摘要

用法：
  python scripts/governance/dsv4_mechanism_monitor.py              # 标准窗口（近7天）
  python scripts/governance/dsv4_mechanism_monitor.py --days 30   # 30天
  python scripts/governance/dsv4_mechanism_monitor.py --json       # 仅 JSON 输出

关联 SSOT：
  docs/platform/SIQQIS_MECHANISM_DSV4_RECALIBRATION.md
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DATA_ROOT = PROJECT_ROOT / "data"
GOV_DIR = DATA_ROOT / "governance"
ROUTING_LOG_DIR = DATA_ROOT / "agent_routing" / "chain_logs"

SPOT_TRACES_PATH = GOV_DIR / "spot_check_traces.jsonl"
CALIBRATION_PATH = GOV_DIR / "confidence_calibration.jsonl"
HEALTH_REPORT_PATH = GOV_DIR / "dsv4_mechanism_health.json"


def _load_jsonl(path: Path, since: Optional[datetime] = None) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if since:
            ts = obj.get("timestamp", "")
            try:
                t = datetime.fromisoformat(ts)
            except (ValueError, TypeError):
                continue
            if t < since:
                continue
        rows.append(obj)
    return rows


def _load_cost_tier_distribution(since: datetime) -> Dict[str, int]:
    tier_counts: Dict[str, int] = {}
    if not ROUTING_LOG_DIR.exists():
        return tier_counts
    for f in sorted(ROUTING_LOG_DIR.glob("*.jsonl"), reverse=True):
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = obj.get("timestamp", "")
                try:
                    t = datetime.fromisoformat(ts)
                except (ValueError, TypeError):
                    continue
                if t < since:
                    continue
                tier = obj.get("cost_tier", "unknown")
                tier_counts[tier] = tier_counts.get(tier, 0) + 1
        except OSError:
            continue
    return tier_counts


def _read_latest_gate_compactness(since: datetime) -> Dict[str, Any]:
    """从 gate full_packet 文件估测精简度（近窗采样，最多读10个）"""
    session_runtime = DATA_ROOT / "session_runtime"
    samples = 0
    total_fields = 0
    removed_keys = {
        "hint": 0, "chain_info": 0, "context_guidance": 0,
        "recon_evidence": 0, "recon_gate": 0, "token_guard": 0,
        "cost_hint": 0, "workspace_policy": 0, "detail_entrypoints": 0,
        "_display": 0,
    }
    if not session_runtime.exists():
        return {"samples": 0, "removed_keys": removed_keys}

    for sess_dir in sorted(session_runtime.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        gate_file = sess_dir / "gate_full_packet.json"
        if not gate_file.exists():
            continue
        try:
            obj = json.loads(gate_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        ts = obj.get("timestamp", "")
        try:
            t = datetime.fromisoformat(ts)
        except (ValueError, TypeError):
            continue
        if t < since:
            continue
        total_fields += len(obj)
        for k in removed_keys:
            if k not in obj:
                removed_keys[k] += 1
        samples += 1
        if samples >= 10:
            break
    return {"samples": samples, "avg_fields": total_fields // max(samples, 1), "removed_keys": removed_keys}


def build_health_report(window_days: int = 7) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=window_days)

    # ── D1: spot_check mode distribution ──
    traces = _load_jsonl(SPOT_TRACES_PATH, since=since)
    lite_count = sum(1 for t in traces if t.get("mode") == "lite")
    full_count = sum(1 for t in traces if t.get("mode") in ("full", None, ""))
    lite_pass = sum(1 for t in traces if t.get("mode") == "lite" and t.get("overall") == "pass")
    lite_fail = sum(1 for t in traces if t.get("mode") == "lite" and t.get("overall") == "fail")
    full_pass = sum(1 for t in traces if t.get("mode") in ("full", None, "") and t.get("overall") == "pass")
    full_fail = sum(1 for t in traces if t.get("mode") in ("full", None, "") and t.get("overall") == "fail")

    # ── D2: confidence calibration ──
    calibrations = _load_jsonl(CALIBRATION_PATH, since=since)
    quadrants: Dict[str, int] = {}
    for c in calibrations:
        q = c.get("quadrant", "unknown")
        quadrants[q] = quadrants.get(q, 0) + 1
    high_conf_pass = quadrants.get("high_conf_pass", 0)
    high_conf_fail = quadrants.get("high_conf_fail", 0)
    low_conf_pass = quadrants.get("low_conf_pass", 0)
    low_conf_fail = quadrants.get("low_conf_fail", 0)
    total_cal = sum(quadrants.values())

    # ── D3: cost tier distribution ──
    tier_dist = _load_cost_tier_distribution(since)
    total_tiers = sum(tier_dist.values())

    # ── D4: gate compactness ──
    gate_stats = _read_latest_gate_compactness(since)

    # ── D5: trend comparison (previous window) ──
    prev_since = since - timedelta(days=window_days)
    prev_traces = _load_jsonl(SPOT_TRACES_PATH, since=prev_since)
    prev_traces = [t for t in prev_traces if t.get("timestamp", "") < since.isoformat()]
    prev_lite = sum(1 for t in prev_traces if t.get("mode") == "lite")
    prev_total = len(prev_traces)

    report: Dict[str, Any] = {
        "timestamp": now.isoformat().replace("+00:00", "Z"),
        "window_days": window_days,
        "since": since.isoformat().replace("+00:00", "Z"),
        "spot_check_mode": {
            "lite": {
                "count": lite_count,
                "pass": lite_pass,
                "fail": lite_fail,
                "pass_rate": round(lite_pass / max(lite_count, 1), 3),
            },
            "full": {
                "count": full_count,
                "pass": full_pass,
                "fail": full_fail,
                "pass_rate": round(full_pass / max(full_count, 1), 3),
            },
            "total": lite_count + full_count,
            "lite_ratio": round(lite_count / max(lite_count + full_count, 1), 3),
            "health": "healthy" if lite_fail == 0 else ("watch" if lite_fail <= 2 else "alert"),
        },
        "confidence_calibration": {
            "total": total_cal,
            "high_conf_pass": high_conf_pass,
            "high_conf_fail": high_conf_fail,
            "low_conf_pass": low_conf_pass,
            "low_conf_fail": low_conf_fail,
            "calibration_quality": (
                "excellent" if total_cal > 0 and high_conf_fail == 0 and high_conf_pass > 0
                else ("good" if total_cal > 0 and high_conf_fail <= total_cal * 0.1 else "insufficient_data")
            ),
        },
        "cost_tier_distribution": {
            "total": total_tiers,
            "T0": tier_dist.get("T0", 0),
            "T1": tier_dist.get("T1", 0),
            "T2": tier_dist.get("T2", 0),
            "T3": tier_dist.get("T3", 0),
            "T2_ratio": round(tier_dist.get("T2", 0) / max(total_tiers, 1), 3),
            "health": (
                "healthy" if tier_dist.get("T2", 0) > tier_dist.get("T3", 0)
                else "watch" if tier_dist.get("T2", 0) > 0 else "insufficient_data"
            ),
        },
        "gate_compactness": gate_stats,
        "trend": {
            "prev_window_total_spot_checks": prev_total,
            "prev_window_lite_ratio": round(prev_lite / max(prev_total, 1), 3),
            "lite_adoption_trend": "rising" if lite_count > prev_lite else ("stable" if lite_count == prev_lite else "falling"),
        },
    }
    return report


def _print_summary(report: Dict[str, Any]) -> None:
    sc = report["spot_check_mode"]
    cc = report["confidence_calibration"]
    ct = report["cost_tier_distribution"]
    gc = report["gate_compactness"]
    tr = report["trend"]

    print(f"=== DS v4 机制健康报告 ({report['window_days']}天) ===")
    print()
    print("[D1] spot_check 模式分布")
    print(f"  lite: {sc['lite']['count']}次 (通过率 {sc['lite']['pass_rate']:.0%})  full: {sc['full']['count']}次")
    print(f"  lite占比: {sc['lite_ratio']:.0%}  趋势: {tr['lite_adoption_trend']}")
    print(f"  健康: {sc['health']}")
    print()
    print("[D2] 自我评估校准（高信/低信 × 通过/失败）")
    print(f"  高信通过:{cc['high_conf_pass']}  高信失败:{cc['high_conf_fail']}  低信通过:{cc['low_conf_pass']}  低信失败:{cc['low_conf_fail']}")
    print(f"  校准质量: {cc['calibration_quality']}")
    print()
    print("[D3] 成本分层分布")
    print(f"  T0:{ct['T0']}  T1:{ct['T1']}  T2:{ct['T2']}  T3:{ct['T3']}  (T2占比 {ct['T2_ratio']:.0%})")
    print(f"  健康: {ct['health']}")
    print()
    print(f"[D4] gate 精简度 (近{min(gc['samples'], 10)}个采样)")
    print(f"  平均字段数: {gc['avg_fields']}")
    removed = {k: v for k, v in gc['removed_keys'].items() if v > 0}
    if removed:
        print(f"  已移除字段: {json.dumps(removed, ensure_ascii=False)}")
    print()
    print(f"报告: {HEALTH_REPORT_PATH}")


def _main():
    parser = argparse.ArgumentParser(description="DS v4 机制健康监测")
    parser.add_argument("--days", type=int, default=7, help="统计窗口天数（默认7）")
    parser.add_argument("--json", action="store_true", help="仅输出 JSON")
    args = parser.parse_args()

    report = build_health_report(window_days=args.days)

    HEALTH_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    HEALTH_REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_summary(report)


if __name__ == "__main__":
    _main()
