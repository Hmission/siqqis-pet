#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""thinking_framework_query.py · 思考框架星图查询入口。"""

from __future__ import annotations

import argparse
import datetime as _dt
import json

from scripts.thinking.thinking_framework_pulse import (
    get_funnel_review,
    get_graph_health,
    get_next_actions,
    get_pulse_summary,
    suggest_for_context,
)


def cmd_health(args: argparse.Namespace) -> int:
    pulse = get_pulse_summary(top_days=args.days, top_n=args.top, active_hours=args.hours)
    out = {
        "schema_version": 2,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "graph_health": pulse.get("graph_health", {}),
        "quality": pulse.get("quality", {}),
        "zero_used_nodes": pulse.get("zero_used_nodes", []),
        "zero_suggested_nodes": pulse.get("zero_suggested_nodes", []),
        "zero_resolved_nodes": pulse.get("zero_resolved_nodes", []),
        "archive_candidates_45d": pulse.get("archive_candidates_45d", []),
        "adoption_gap_nodes": pulse.get("adoption_gap_nodes", []),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_trend(args: argparse.Namespace) -> int:
    pulse = get_pulse_summary(top_days=args.days, top_n=args.top, active_hours=24)
    out = {
        "schema_version": 2,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "top_used": pulse.get("top_used", []),
        "quality": pulse.get("quality", {}),
        "next_actions": pulse.get("next_actions", []),
        "adoption_gap_nodes": pulse.get("adoption_gap_nodes", []),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_next_actions(args: argparse.Namespace) -> int:
    out = {
        "schema_version": 2,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "window_days": args.days,
        "next_actions": get_next_actions(top_n=args.top, days=args.days),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_suggest(args: argparse.Namespace) -> int:
    out = {
        "schema_version": 2,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "problem": args.context,
        "suggestions": suggest_for_context(args.context, top_n=args.top),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_weekly_brief(args: argparse.Namespace) -> int:
    pulse = get_pulse_summary(top_days=7, top_n=5, active_hours=24)
    quality = pulse.get("quality", {})
    health = pulse.get("graph_health", {})
    out = {
        "schema_version": 2,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "brief": {
            "adoption_rate": quality.get("adoption_rate"),
            "hit_rate": quality.get("hit_rate"),
            "miss_rate": quality.get("miss_rate"),
            "active_nodes_24h": health.get("active_nodes_24h"),
            "health_score": health.get("score"),
            "next_actions": pulse.get("next_actions", [])[:3],
        },
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_funnel_review(args: argparse.Namespace) -> int:
    out = get_funnel_review(days=args.days, top_n=args.top)
    out["generated_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Thinking framework query CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_h = sub.add_parser("health", help="图谱健康摘要")
    p_h.add_argument("--hours", type=int, default=24)
    p_h.add_argument("--days", type=int, default=7)
    p_h.add_argument("--top", type=int, default=5)
    p_h.set_defaults(func=cmd_health)

    p_t = sub.add_parser("trend", help="趋势摘要")
    p_t.add_argument("--days", type=int, default=7)
    p_t.add_argument("--top", type=int, default=5)
    p_t.set_defaults(func=cmd_trend)

    p_n = sub.add_parser("next-actions", help="下一刀建议")
    p_n.add_argument("--days", type=int, default=7)
    p_n.add_argument("--top", type=int, default=5)
    p_n.set_defaults(func=cmd_next_actions)

    p_s = sub.add_parser("suggest", help="上下文推荐节点")
    p_s.add_argument("--context", required=True)
    p_s.add_argument("--top", type=int, default=3)
    p_s.set_defaults(func=cmd_suggest)

    p_w = sub.add_parser("weekly-brief", help="周治理简报摘要")
    p_w.set_defaults(func=cmd_weekly_brief)

    p_f = sub.add_parser("funnel-review", help="漏斗周报 · 按 node_id+adoption_token 聚合")
    p_f.add_argument("--days", type=int, default=7)
    p_f.add_argument("--top", type=int, default=8)
    p_f.set_defaults(func=cmd_funnel_review)
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
