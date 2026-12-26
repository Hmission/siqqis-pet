"""
E6: 决策链查看器 — 从 agent_router.jsonl 提取路由决策链，支持查询/分析/可视化。
用法：
  python scripts/agent/decision_chain_viewer.py --last 10          # 最近10条决策
  python scripts/agent/decision_chain_viewer.py --agent hei-xiong-jing  # 某智能体决策历史
  python scripts/agent/decision_chain_viewer.py --trace <trace_id> # 单次任务全链
  python scripts/agent/decision_chain_viewer.py --stats            # 路由统计
  python scripts/agent/decision_chain_viewer.py --timeline         # 今日时间线
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_BASE = Path(__file__).resolve().parent.parent.parent
LOG_FILE = _KER() / "agent_routing_log.jsonl"


def _load_logs(limit: int = 0) -> list[dict]:
    """加载路由日志。"""
    if not LOG_FILE.exists():
        return []
    entries = []
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if limit > 0:
        entries = entries[-limit:]
    return entries


def view_last(n: int = 10) -> list[str]:
    """最近 N 条决策记录。"""
    logs = _load_logs(n)
    results = []
    for entry in logs:
        ts = entry.get("timestamp", "?")[:19]
        event = entry.get("event", "?")
        agent = entry.get("agent", entry.get("from", "?"))
        status = entry.get("status", "")
        dur = entry.get("duration_seconds", "")
        dur_str = f" ({dur}s)" if dur else ""
        results.append(f"  {ts} | {event:8s} | {agent:20s} | {status}{dur_str}")
    return results or ["(no log entries)"]


def view_agent(agent_id: str) -> list[str]:
    """某智能体的决策历史。"""
    logs = _load_logs()
    filtered = [e for e in logs if e.get("agent") == agent_id or e.get("from") == agent_id]
    results = []
    for entry in filtered[-20:]:
        ts = entry.get("timestamp", "?")[:19]
        event = entry.get("event", "?")
        status = entry.get("status", "")
        dur = entry.get("duration_seconds", "")
        results.append(f"  {ts} | {event:8s} | {status} | dur={dur}")
    return results or [f"(no entries for {agent_id})"]


def view_trace(trace_id: str) -> list[str]:
    """单次任务的全链路追踪。"""
    logs = _load_logs()
    filtered = [e for e in logs if e.get("trace_id") == trace_id]
    results = []
    for entry in filtered:
        ts = entry.get("timestamp", "?")[:19]
        event = entry.get("event", "?")
        agent = entry.get("agent", entry.get("to", "?"))
        status = entry.get("status", "")
        results.append(f"  {ts} | {event:8s} | {agent:20s} | {status}")
    return results or [f"(no entries for trace {trace_id})"]


def view_stats() -> list[str]:
    """路由统计。"""
    logs = _load_logs()
    if not logs:
        return ["(no log entries)"]

    agent_counts = Counter()
    event_counts = Counter()
    status_counts = Counter()
    total_duration = 0
    duration_count = 0

    for entry in logs:
        agent = entry.get("agent", entry.get("to", "unknown"))
        agent_counts[agent] += 1
        event_counts[entry.get("event", "unknown")] += 1
        if entry.get("status"):
            status_counts[entry["status"]] += 1
        if entry.get("duration_seconds"):
            total_duration += entry["duration_seconds"]
            duration_count += 1

    results = [
        f"总记录: {len(logs)}",
        f"平均执行时长: {total_duration/duration_count:.1f}s" if duration_count else "无时长数据",
        "",
        "按智能体:",
    ]
    for agent, count in agent_counts.most_common(10):
        results.append(f"  {agent:25s} | {count:4d}")

    results.append("\n按事件类型:")
    for event, count in event_counts.most_common():
        results.append(f"  {event:15s} | {count:4d}")

    results.append("\n按状态:")
    for status, count in status_counts.most_common():
        results.append(f"  {status:15s} | {count:4d}")

    return results


def view_timeline() -> list[str]:
    """今日时间线。"""
    logs = _load_logs()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today_logs = [e for e in logs if e.get("timestamp", "").startswith(today)]

    results = [f"今日决策时间线 ({today}):"]
    for entry in today_logs:
        ts = entry.get("timestamp", "?")[11:19]
        event = entry.get("event", "?")
        agent = entry.get("agent", entry.get("to", "?"))
        status = entry.get("status", "")
        symbol = {"route": "→", "return": "←", "handoff": "⇌"}.get(event, "·")
        results.append(f"  {ts} {symbol} {agent} {status}")

    return results if len(results) > 1 else ["(今日无决策记录)"]


def main():
    parser = argparse.ArgumentParser(description="决策链查看器")
    parser.add_argument("--last", type=int, default=0, help="最近 N 条")
    parser.add_argument("--agent", help="按智能体筛选")
    parser.add_argument("--trace", help="按 trace_id 追踪")
    parser.add_argument("--stats", action="store_true", help="统计")
    parser.add_argument("--timeline", action="store_true", help="今日时间线")
    args = parser.parse_args()

    if args.stats:
        lines = view_stats()
    elif args.timeline:
        lines = view_timeline()
    elif args.agent:
        lines = view_agent(args.agent)
    elif args.trace:
        lines = view_trace(args.trace)
    elif args.last:
        lines = view_last(args.last)
    else:
        lines = view_last(10)

    for line in lines:
        print(line)


if __name__ == "__main__":
    main()
