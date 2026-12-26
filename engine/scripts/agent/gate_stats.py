"""SIQQIS_CORE-GATE-2: Gate 交互日志与违规统计。
读取 logs/gate_audit.jsonl + logs/runtime_gate.jsonl，输出门禁使用统计。

用法：
  python scripts/agent/gate_stats.py              # 输出统计摘要
  python scripts/agent/gate_stats.py --json       # 输出 JSON 到 data/governance/gate_stats.json
  python scripts/agent/gate_stats.py --days 7     # 仅统计最近 N 天
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Windows UTF-8
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
GATE_AUDIT_FILE = BASE_DIR / "logs" / "gate_audit.jsonl"
RUNTIME_GATE_FILE = BASE_DIR / "logs" / "runtime_gate.jsonl"
OUTPUT_FILE = BASE_DIR / "data" / "governance" / "gate_stats.json"


def _read_jsonl(path: Path, since: datetime | None = None) -> list[dict]:
    """读取 JSONL 文件，可选过滤时间。"""
    if not path.exists():
        return []
    entries = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if since and entry.get("ts"):
                    try:
                        ts = datetime.fromisoformat(entry["ts"].replace("Z", "+00:00"))
                        if ts < since:
                            continue
                    except (ValueError, TypeError):
                        pass
                entries.append(entry)
    except OSError:
        pass
    return entries


def compute_gate_stats(days: int | None = None) -> dict:
    """计算门禁统计数据。"""
    since = None
    if days:
        since = datetime.now(timezone.utc) - timedelta(days=days)

    # ── Gate Audit 统计 ──
    audit_entries = _read_jsonl(GATE_AUDIT_FILE, since)
    total_gate_calls = len(audit_entries)

    result_counts = Counter()
    governance_blocked_count = 0
    daily_counts: dict[str, Counter] = defaultdict(Counter)
    agent_gate_counts = Counter()

    for entry in audit_entries:
        result = entry.get("gate_result", "unknown")
        result_counts[result] += 1

        if entry.get("governance_blocked"):
            governance_blocked_count += 1

        # 每日趋势
        ts_str = entry.get("ts", "")
        if ts_str:
            try:
                day = ts_str[:10]  # YYYY-MM-DD
                daily_counts[day][result] += 1
            except (ValueError, IndexError):
                pass

        # 按智能体统计
        agent = entry.get("current_agent")
        if agent:
            agent_gate_counts[agent] += 1

    idle_count = result_counts.get("idle", 0)
    active_count = result_counts.get("agent_active", 0)
    blocked_count = result_counts.get("governance_blocked", 0)
    violation_rate = round(blocked_count / total_gate_calls, 4) if total_gate_calls > 0 else 0.0

    # ── Runtime Gate 统计 ──
    runtime_entries = _read_jsonl(RUNTIME_GATE_FILE, since)
    total_runtime_checks = len(runtime_entries)
    runtime_allowed = sum(1 for e in runtime_entries if e.get("result", {}).get("allowed"))
    runtime_denied = total_runtime_checks - runtime_allowed

    runtime_by_action = Counter()
    runtime_denied_reasons = Counter()
    for entry in runtime_entries:
        runtime_by_action[entry.get("action", "unknown")] += 1
        result = entry.get("result", {})
        if not result.get("allowed"):
            runtime_denied_reasons[result.get("reason", "unknown")] += 1

    # ── 每日趋势（排序后） ──
    daily_trend = []
    for day in sorted(daily_counts.keys()):
        counts = daily_counts[day]
        daily_trend.append(
            {
                "date": day,
                "total": sum(counts.values()),
                "idle": counts.get("idle", 0),
                "active": counts.get("agent_active", 0),
                "blocked": counts.get("governance_blocked", 0),
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "period_days": days,
        "gate_audit": {
            "total_calls": total_gate_calls,
            "idle_count": idle_count,
            "active_count": active_count,
            "blocked_count": blocked_count,
            "governance_blocked_total": governance_blocked_count,
            "violation_rate": violation_rate,
            "by_agent": dict(agent_gate_counts.most_common(20)),
        },
        "runtime_gate": {
            "total_checks": total_runtime_checks,
            "allowed": runtime_allowed,
            "denied": runtime_denied,
            "by_action": dict(runtime_by_action),
            "denied_reasons": dict(runtime_denied_reasons.most_common(10)),
        },
        "daily_trend": daily_trend,
    }


def print_summary(stats: dict) -> None:
    """打印可读的统计摘要。"""
    ga = stats["gate_audit"]
    rg = stats["runtime_gate"]
    period = f"（最近 {stats['period_days']} 天）" if stats.get("period_days") else "（全量）"

    print(f"\n{'='*60}")
    print(f"  Gate 交互统计 {period}")
    print(f"{'='*60}")
    print(f"\n── Gate Audit（cmd_gate 调用）──")
    print(f"  总调用:    {ga['total_calls']}")
    print(f"  idle:      {ga['idle_count']}")
    print(f"  active:    {ga['active_count']}")
    print(f"  blocked:   {ga['blocked_count']}")
    print(f"  违规率:    {ga['violation_rate']:.2%}")

    if ga["by_agent"]:
        print(f"\n  按智能体:")
        for agent, count in ga["by_agent"].items():
            print(f"    {agent}: {count}")

    print(f"\n── Runtime Gate（运行时权限检查）──")
    print(f"  总检查:    {rg['total_checks']}")
    print(f"  允许:      {rg['allowed']}")
    print(f"  拒绝:      {rg['denied']}")

    if rg["by_action"]:
        print(f"\n  按动作:")
        for action, count in rg["by_action"].items():
            print(f"    {action}: {count}")

    if rg["denied_reasons"]:
        print(f"\n  拒绝原因:")
        for reason, count in rg["denied_reasons"].items():
            print(f"    {reason}: {count}")

    trend = stats.get("daily_trend", [])
    if trend:
        print(f"\n── 每日趋势（最近 {min(len(trend), 10)} 天）──")
        for day in trend[-10:]:
            bar = "█" * min(day["total"], 50)
            print(
                f"  {day['date']}: {bar} {day['total']} (idle={day['idle']}, active={day['active']}, blocked={day['blocked']})"
            )

    print(f"\n{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(description="SIQQIS_CORE-GATE-2: Gate 交互日志与违规统计")
    parser.add_argument("--json", action="store_true", help="输出 JSON 到 data/governance/gate_stats.json")
    parser.add_argument("--days", type=int, default=None, help="仅统计最近 N 天")
    args = parser.parse_args()

    stats = compute_gate_stats(days=args.days)

    if args.json:
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
        print(f"统计已写入: {OUTPUT_FILE}")
    else:
        print_summary(stats)


if __name__ == "__main__":
    main()
