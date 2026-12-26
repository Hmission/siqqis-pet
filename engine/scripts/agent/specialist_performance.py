"""专工岗位体系：绩效/信用/技能雷达（P2.2 自组织升级）。

从路由日志中提取各专工的历史绩效，构建协作信用快照和技能覆盖雷达。
供硅炁面板、路由仲裁、组织层观测消费。

用法：
  python scripts/agent/specialist_performance.py                # 控制台输出
  python scripts/agent/specialist_performance.py --json         # 写 JSON 报告
  python scripts/agent/specialist_performance.py --agent zhuo-mu-niao  # 单专工
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ROUTING_LOG = _KER() / "agent_routing_log.jsonl"
CHAIN_LOGS_DIR = BASE_DIR / "data" / "chain_logs"
OUTPUT_FILE = BASE_DIR / "data" / "governance" / "specialist_performance.json"

sys.path.insert(0, str(BASE_DIR))

from scripts.agent.agent_router_registry import AGENT_REGISTRY


def load_routing_events() -> list[dict]:
    """Load all routing events from the JSONL log."""
    events = []
    if not ROUTING_LOG.exists():
        return events
    try:
        for line in ROUTING_LOG.read_text(encoding="utf-8").strip().split("\n"):
            if line.strip():
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except Exception:
        pass
    return events


def compute_agent_stats(events: list[dict]) -> dict[str, dict]:
    """Compute per-agent performance statistics."""
    stats: dict[str, dict] = {}

    for agent_id, info in AGENT_REGISTRY.items():
        stats[agent_id] = {
            "name": info["name"],
            "emoji": info.get("emoji", ""),
            "description": info.get("description", ""),
            "route_count": 0,
            "return_count": 0,
            "success_count": 0,
            "force_return_count": 0,
            "handoff_count": 0,
            "avg_duration_s": 0,
            "total_duration_s": 0,
            "keywords": info.get("keywords", []),
            "skill_domains": _extract_skill_domains(info),
            "credit_score": 0,
        }

    route_times: dict[str, list[float]] = defaultdict(list)
    durations: dict[str, list[float]] = defaultdict(list)

    for evt in events:
        action = evt.get("event", "") or evt.get("action", "")
        agent_id = evt.get("agent", "") or evt.get("agent_id", "")
        if agent_id not in stats:
            continue

        if action == "route":
            stats[agent_id]["route_count"] += 1
            ts = evt.get("timestamp") or evt.get("ts") or ""
            if ts:
                route_times[agent_id].append(_parse_ts(ts))

        elif action in ("return", "force_return"):
            stats[agent_id]["return_count"] += 1
            status = evt.get("status", action)
            if status == "success" or action == "return":
                if action != "force_return":
                    stats[agent_id]["success_count"] += 1
            if action == "force_return":
                stats[agent_id]["force_return_count"] += 1

            duration = evt.get("duration_seconds", 0)
            if duration and duration > 0:
                durations[agent_id].append(duration)

        elif action == "handoff":
            from_agent = evt.get("from_agent", "") or evt.get("agent", "")
            if from_agent in stats:
                stats[from_agent]["handoff_count"] += 1

    for agent_id, dur_list in durations.items():
        if dur_list:
            stats[agent_id]["total_duration_s"] = round(sum(dur_list), 1)
            stats[agent_id]["avg_duration_s"] = round(sum(dur_list) / len(dur_list), 1)

    for agent_id in stats:
        stats[agent_id]["credit_score"] = _compute_credit(stats[agent_id])

    return stats


def _extract_skill_domains(info: dict) -> list[str]:
    """Extract high-level skill domains from agent keywords."""
    kw = set(info.get("keywords", []))
    domains = []

    frontend_kw = {"画布", "UI", "CSS", "canvas", "前端组件", "Three.js", "节点", "引脚", "连线"}
    backend_kw = {"API", "后端", "service", "Python服务", "数据库", "database"}
    engine_kw = {"流水线", "pipeline", "引擎", "执行引擎", "工作流引擎"}
    debug_kw = {"debug", "测试", "test", "bug", "排错", "e2e"}
    governance_kw = {"治理", "审计", "质检", "规则", "策略", "governance_score"}
    planning_kw = {"规划", "计划", "plan", "任务分解"}
    docs_kw = {"文档", "INDEX", "知识管理", "doc治理"}
    config_kw = {"配置", "YAML", "config", "gateway", "provider"}

    if kw & frontend_kw:
        domains.append("frontend")
    if kw & backend_kw:
        domains.append("backend")
    if kw & engine_kw:
        domains.append("engine")
    if kw & debug_kw:
        domains.append("debug_test")
    if kw & governance_kw:
        domains.append("governance")
    if kw & planning_kw:
        domains.append("planning")
    if kw & docs_kw:
        domains.append("docs")
    if kw & config_kw:
        domains.append("config")

    return domains


def _compute_credit(stats: dict) -> int:
    """Compute credit score (0-100) based on performance."""
    score = 50

    route_count = stats["route_count"]
    success_count = stats["success_count"]
    force_return = stats["force_return_count"]

    if route_count > 0:
        success_rate = success_count / max(route_count, 1)
        score += int(success_rate * 30)

        force_rate = force_return / max(route_count, 1)
        score -= int(force_rate * 20)

    if route_count >= 10:
        score += 10
    elif route_count >= 5:
        score += 5

    if stats["handoff_count"] > 0 and route_count > 0:
        handoff_rate = stats["handoff_count"] / route_count
        if handoff_rate > 0.5:
            score -= 10

    return max(0, min(100, score))


def _parse_ts(ts_str: str) -> float:
    """Parse ISO timestamp to epoch seconds."""
    try:
        if ts_str.endswith("Z"):
            ts_str = ts_str[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts_str)
        return dt.timestamp()
    except Exception:
        return 0.0


def build_skill_radar(stats: dict[str, dict]) -> dict[str, dict]:
    """Build skill radar data for each agent."""
    radar = {}
    all_domains = ["frontend", "backend", "engine", "debug_test", "governance", "planning", "docs", "config"]

    for agent_id, s in stats.items():
        agent_domains = set(s.get("skill_domains", []))
        radar[agent_id] = {
            "name": s["name"],
            "domains": {d: 1.0 if d in agent_domains else 0.0 for d in all_domains},
            "experience": min(s["route_count"] / 20.0, 1.0),
            "reliability": s["credit_score"] / 100.0,
        }

    return radar


def generate_report(filter_agent: str | None = None) -> dict:
    """Generate full specialist performance report."""
    events = load_routing_events()
    stats = compute_agent_stats(events)

    if filter_agent:
        stats = {k: v for k, v in stats.items() if k == filter_agent}

    radar = build_skill_radar(stats)

    ranked = sorted(stats.items(), key=lambda x: -x[1]["credit_score"])

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_agents": len(stats),
        "total_routing_events": len(events),
        "agents": {k: v for k, v in stats.items()},
        "skill_radar": radar,
        "credit_ranking": [{"agent_id": aid, "name": s["name"], "credit": s["credit_score"]} for aid, s in ranked],
    }


def main():
    parser = argparse.ArgumentParser(description="专工岗位绩效系统")
    parser.add_argument("--agent", default=None, help="仅分析指定专工")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args()

    report = generate_report(filter_agent=args.agent)

    if args.json:
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"绩效报告已写入: {OUTPUT_FILE}")

    print(f"\n专工绩效报告 | {report['total_agents']} 专工 | {report['total_routing_events']} 路由事件")
    print("=" * 70)
    for aid, s in report["agents"].items():
        print(
            f"  {s.get('emoji','')} {s['name']:8s} | 路由:{s['route_count']:3d} 成功:{s['success_count']:3d} "
            f"强返:{s['force_return_count']:2d} 信用:{s['credit_score']:3d}/100 "
            f"域:{','.join(s.get('skill_domains', []))}"
        )
    print("=" * 70)


if __name__ == "__main__":
    main()
