"""session_mind 指标聚合器（A3）。

输入：logs/session_mind_events.jsonl
输出：data/governance/session_mind_metrics.json

核心指标：
- 24h 事件计数（按 kind 分类）
- 下钻命中率 = query[hit=true] / query[总]
- 续杯识别触发率 = first_turn_prompt / write_total
- epoch 翻页次数 = write[epoch_changed=true]
- 最近一次各 kind 的 ts

R1：不造第二中枢；这里只是把审计流数据算成指标视图，不反哺 SSOT。
R4：零 LLM，纯 JSONL 读聚合。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EVENTS_LOG = ROOT / "logs" / "session_mind_events.jsonl"
METRICS_OUT = ROOT / "data" / "governance" / "session_mind_metrics.json"


def _parse_iso(s: str) -> datetime | None:
    if not s:
        return None
    try:
        t = s.replace("Z", "+00:00")
        return datetime.fromisoformat(t)
    except Exception:
        return None


def _load_events() -> List[Dict[str, Any]]:
    if not EVENTS_LOG.exists():
        return []
    events: List[Dict[str, Any]] = []
    try:
        with EVENTS_LOG.open("r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    events.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return events


def compute(window_hours: int = 24) -> Dict[str, Any]:
    """聚合窗口内事件指标。"""
    events = _load_events()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=window_hours)

    recent = []
    for e in events:
        ts = _parse_iso(str(e.get("ts", "")))
        if ts and ts >= cutoff:
            recent.append(e)

    # 按 kind 计数
    kinds: Dict[str, int] = {}
    last_ts_by_kind: Dict[str, str] = {}
    for e in recent:
        k = str(e.get("kind", "unknown"))
        kinds[k] = kinds.get(k, 0) + 1
        ts = str(e.get("ts", ""))
        if ts > last_ts_by_kind.get(k, ""):
            last_ts_by_kind[k] = ts

    # 下钻命中率（query 事件）
    query_total = kinds.get("query", 0)
    query_hit = sum(1 for e in recent if e.get("kind") == "query" and bool(e.get("hit")))
    drill_hit_rate = round(query_hit / query_total, 3) if query_total else None

    # 续杯识别触发率
    write_total = kinds.get("write", 0)
    first_turn = kinds.get("first_turn_prompt", 0)
    resume_trigger_rate = round(first_turn / write_total, 3) if write_total else None

    # epoch 翻页
    epoch_flips = sum(1 for e in recent if e.get("kind") == "write" and bool(e.get("epoch_changed")))

    # 自愈率（patrol_heal / 所有 patrol）
    patrol_total = sum(1 for e in recent if e.get("kind") == "write" and str(e.get("trigger", "")).startswith("patrol"))
    patrol_heal = sum(1 for e in recent if e.get("kind") == "write" and str(e.get("trigger", "")) == "patrol_heal")
    heal_rate = round(patrol_heal / patrol_total, 3) if patrol_total else None

    # router 触发拆分
    router_triggers = {}
    for e in recent:
        if e.get("kind") == "write":
            t = str(e.get("trigger", ""))
            if t.startswith("router_"):
                router_triggers[t] = router_triggers.get(t, 0) + 1

    # 近期 trigger 分布（只看 write）
    trigger_dist: Dict[str, int] = {}
    for e in recent:
        if e.get("kind") == "write":
            t = str(e.get("trigger", "unknown"))
            trigger_dist[t] = trigger_dist.get(t, 0) + 1

    report = {
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "window_hours": window_hours,
        "events_total_all_time": len(events),
        "events_in_window": len(recent),
        "kinds_count": kinds,
        "last_ts_by_kind": last_ts_by_kind,
        "drill_down_hit_rate": drill_hit_rate,  # query hit 比率（Phase 2.3 探针）
        "query_total": query_total,
        "query_hit": query_hit,
        "resume_prompt_trigger_rate": resume_trigger_rate,  # first_turn_prompt / write
        "first_turn_prompt_count": first_turn,
        "epoch_flip_count": epoch_flips,  # write.epoch_changed=true 次数
        "patrol_heal_rate": heal_rate,  # A1 自愈触发率
        "patrol_write_total": patrol_total,
        "patrol_heal_count": patrol_heal,
        "router_triggers": router_triggers,  # A2 三阶段自动写
        "write_trigger_distribution": trigger_dist,
    }
    return report


def write_report(window_hours: int = 24) -> Dict[str, Any]:
    report = compute(window_hours=window_hours)
    METRICS_OUT.parent.mkdir(parents=True, exist_ok=True)
    METRICS_OUT.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return report


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="session_mind 指标聚合（rollup events.jsonl → metrics.json）")
    ap.add_argument("--hours", type=int, default=24, help="统计窗口（小时，默认 24）")
    ap.add_argument("--stdout", action="store_true", help="仅 stdout，不落盘")
    args = ap.parse_args()

    if args.stdout:
        print(json.dumps(compute(window_hours=args.hours), ensure_ascii=False, indent=2))
    else:
        report = write_report(window_hours=args.hours)
        print(
            json.dumps(
                {
                    "ok": True,
                    "path": str(METRICS_OUT),
                    "summary": {
                        "events_in_window": report["events_in_window"],
                        "drill_hit_rate": report["drill_down_hit_rate"],
                        "heal_rate": report["patrol_heal_rate"],
                    },
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
