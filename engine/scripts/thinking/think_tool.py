#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
think_tool.py · 思考框架星图 CLI（schema v2 + GoT v1）
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import yaml

_ROOT = Path(__file__).resolve().parents[2]
NODES_DIR = _ROOT / "data" / "thinking_framework" / "nodes"
INDEX_FILE = _ROOT / "data" / "thinking_framework" / "_index_compact.md"
USAGE_FILE = _ROOT / "data" / "thinking_framework" / "usage.jsonl"
EDGES_FILE = _ROOT / "data" / "thinking_framework" / "edges.yaml"
THOUGHT_GRAPH_FILE = _ROOT / "data" / "thinking_framework" / "thought_graph.json"

ALLOWED_OUTCOMES = ("suggested", "adopted", "skipped", "hit", "partial", "miss")


# ── Graph-of-Thought data structures ──────────────────────────────

@dataclass
class ThoughtNode:
    node_id: str
    msg: str
    confidence: float = 1.0
    evidence_refs: list[str] = field(default_factory=list)
    parent_ids: list[str] = field(default_factory=list)
    children_ids: list[str] = field(default_factory=list)
    score: float | None = None
    timestamp: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _load_thought_graph() -> dict[str, Any]:
    if not THOUGHT_GRAPH_FILE.exists():
        return {"schema": "thought_graph.v1", "nodes": {}, "edges": []}
    try:
        return json.loads(THOUGHT_GRAPH_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, Exception):
        return {"schema": "thought_graph.v1", "nodes": {}, "edges": []}


def _save_thought_graph(g: dict[str, Any]) -> None:
    THOUGHT_GRAPH_FILE.parent.mkdir(parents=True, exist_ok=True)
    THOUGHT_GRAPH_FILE.write_text(
        json.dumps(g, ensure_ascii=False, indent=2), encoding="utf-8"
    )
NODE_HINTS = {
    "onion_peel_index": ["分层", "下钻", "索引", "信息很多", "上下文膨胀"],
    "pulse_break_diagnosis": [
        "断脉",
        "没人用",
        "调用少",
        "低调用",
        "分辨根因",
        "没链上",
        "未链上",
        "没什么调用",
        "联想脉搏",
        "思考框架",
        "星图",
    ],
    "reflex_arc_design": ["开工路由收尾", "触点", "焊入", "反射弧"],
    "blast_radius_mapping": ["影响面", "回滚触发", "爆炸半径", "改动太广"],
    "adoption_friction_cut": [
        "采纳摩擦",
        "没人采纳",
        "建议给了",
        "采纳率低",
        "用不上",
        "忘了",
        "漏斗阻力",
    ],
    "state_contract_mapping": ["状态字段", "写端读端", "迁移兼容", "契约映射"],
    "biomimetic_iterative_thinking": [
        "迭代思维",
        "仿生思维",
        "过拟合",
        "停止条件",
        "中心思想",
        "开题",
        "大纲",
        "草稿",
        "成稿",
        "最佳迭代次数",
    ],
    "karpathy_coding_discipline": [
        "karpathy",
        "简单优先",
        "外科手术",
        "外科式改动",
        "think before coding",
        "goal-driven",
        "先想清楚",
    ],
}
KNOWN_TERMS = [
    "分层",
    "下钻",
    "索引",
    "断脉",
    "没人用",
    "调用少",
    "根因",
    "开工",
    "路由",
    "收尾",
    "触点",
    "反射弧",
    "影响面",
    "回滚",
    "爆炸半径",
    "采纳",
    "摩擦",
    "采纳率",
    "状态字段",
    "写端",
    "读端",
    "迁移",
    "兼容",
    "没链上",
    "未链上",
    "没什么调用",
    "低调用",
    "联想脉搏",
    "思考框架",
    "星图",
    "用不上",
    "忘了",
    "建议给了",
    "迭代思维",
    "仿生思维",
    "过拟合",
    "停止条件",
    "中心思想",
    "开题",
    "大纲",
    "草稿",
    "成稿",
    "最佳迭代次数",
    "Karpathy",
    "karpathy",
    "简单优先",
    "外科手术",
    "外科式改动",
    "先想清楚",
    "目标验证",
]


def _now_utc_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_ts(ts: str) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _load_nodes() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not NODES_DIR.exists():
        return out
    for f in sorted(NODES_DIR.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "id" in data:
                out[str(data["id"])] = data
        except yaml.YAMLError as e:
            print(f"[warn] 解析失败 {f.name}: {e}", file=sys.stderr)
    return out


def _load_edges() -> list[dict[str, Any]]:
    if not EDGES_FILE.exists():
        return []
    try:
        data = yaml.safe_load(EDGES_FILE.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _load_usage() -> list[dict[str, Any]]:
    if not USAGE_FILE.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in USAGE_FILE.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _append_usage(entry: dict[str, Any]) -> None:
    entry.setdefault("schema_version", 2)
    USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with USAGE_FILE.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _score(node: dict[str, Any], keywords: list[str]) -> int:
    blob_parts = [
        str(node.get("name", "")),
        str(node.get("one_line", "")),
        " ".join(node.get("when_to_use", []) if isinstance(node.get("when_to_use"), list) else []),
        " ".join(node.get("when_not_to_use", []) if isinstance(node.get("when_not_to_use"), list) else []),
        str(node.get("lineage_tag", "")),
        " ".join(NODE_HINTS.get(str(node.get("id", "")), [])),
    ]
    blob = " ".join(blob_parts).lower()
    return sum(1 for k in keywords if k and k.lower() in blob)


def _adoption_token(node_id: str, problem: str) -> str:
    raw = f"{node_id}|{problem.strip().lower()}"
    h = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"tk-{node_id[:8]}-{h}"


def _extract_keywords(problem: str) -> list[str]:
    text = str(problem or "").strip()
    base = [
        w.strip()
        for w in (
            text.replace("，", " ")
            .replace(",", " ")
            .replace("。", " ")
            .replace("、", " ")
            .replace("；", " ")
            .replace(";", " ")
            .replace("：", " ")
            .replace(":", " ")
            .split()
        )
        if len(w.strip()) >= 2
    ]
    for term in KNOWN_TERMS:
        if term in text and term not in base:
            base.append(term)
    return base


def cmd_list(args: argparse.Namespace) -> int:
    nodes = _load_nodes()
    if not nodes:
        print(json.dumps({"status": "empty", "hint": "nodes 目录没有 yaml"}, ensure_ascii=False))
        return 1
    tier_filter = getattr(args, "tier", None)
    rows = []
    for n in nodes.values():
        if tier_filter and tier_filter not in str(n.get("tier", "")):
            continue
        rows.append(
            {
                "id": n["id"],
                "name": n.get("name", ""),
                "tier": n.get("tier", ""),
                "one_line": n.get("one_line", ""),
            }
        )
    rows.sort(key=lambda x: (str(x["tier"]), x["id"]))
    if args.json:
        print(json.dumps({"count": len(rows), "nodes": rows}, ensure_ascii=False, indent=2))
    else:
        print(f"思考框架星图 · 共 {len(rows)} 个节点")
        print("-" * 72)
        cur_tier = None
        for r in rows:
            if r["tier"] != cur_tier:
                cur_tier = r["tier"]
                print(f"\n[{cur_tier}]")
            print(f"  {r['id']:<28} {r['name']:<16} {r['one_line']}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    nodes = _load_nodes()
    node = nodes.get(args.id)
    if not node:
        close = [nid for nid in nodes if args.id.lower() in nid.lower()]
        print(json.dumps({"status": "not_found", "did_you_mean": close}, ensure_ascii=False))
        return 1
    if args.json:
        print(json.dumps(node, ensure_ascii=False, indent=2))
    else:
        print(yaml.safe_dump(node, allow_unicode=True, sort_keys=False))
    return 0


def cmd_suggest(args: argparse.Namespace) -> int:
    problem = (args.problem or "").strip()
    if not problem:
        print(json.dumps({"status": "need_problem"}, ensure_ascii=False))
        return 1

    # --fallback text → 纯文本模式，跳过 GoT 图数据
    if args.fallback == "text":
        _suggest_keyword_only(problem, args)
        return 0

    # --got 模式：优先匹配 thought_graph 中的已有中间结论
    if args.got:
        g = _load_thought_graph()
        got_hits = []
        for nid, nd in g.get("nodes", {}).items():
            if nd.get("score") is not None and nd["score"] < 0.2:
                continue  # 跳过已剪枝节点
            msg = str(nd.get("msg", ""))
            if any(k.lower() in msg.lower() for k in _extract_keywords(problem)):
                got_hits.append(nd)
        if got_hits:
            out = {
                "mode": "got",
                "problem": problem,
                "found_existing": len(got_hits),
                "hint": "以下已有推理节点匹配当前问题，可续接而非重头开始",
                "existing_nodes": sorted(got_hits, key=lambda x: x.get("timestamp", ""), reverse=True)[:5],
                "continuation_tip": "使用 record --parent <id> 标记子节点关系",
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0

    # 默认关键词匹配 + 短语加权
    _suggest_keyword_only(problem, args)
    return 0


def _suggest_keyword_only(problem: str, args: argparse.Namespace) -> None:
    """纯关键词匹配建议（原有逻辑）"""
    try:
        from scripts.thinking.thinking_framework_pulse import phrase_boost_score as _phrase_boost
    except ImportError:

        def _phrase_boost(_t: str, _nid: str) -> int:
            return 0

    keywords = _extract_keywords(problem)
    nodes = _load_nodes()
    gate_problem = any(k in problem.lower() for k in ("pre-commit", "门禁", "ci", "红灯"))
    token_problem = any(k in problem.lower() for k in ("token", "tokens", "超限", "成本定位"))
    ranked: list[tuple[float, str, dict[str, Any]]] = []
    for nid, node in nodes.items():
        raw_score = _score(node, keywords) + _phrase_boost(problem, nid)
        if raw_score <= 0:
            continue
        blocked = ""
        for item in node.get("when_not_to_use", []) if isinstance(node.get("when_not_to_use"), list) else []:
            if any(k.lower() in str(item).lower() for k in keywords):
                blocked = str(item)
                break
        if gate_problem and nid == "gate_diagnosis":
            raw_score += 3
        if token_problem and nid == "funnel_slicing":
            raw_score += 3
        confidence = min(0.95, 0.45 + 0.08 * raw_score)
        if blocked:
            confidence = max(0.20, confidence - 0.30)
        ranked.append((confidence, nid, {"node": node, "score": raw_score, "blocked_by": blocked}))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    top = ranked[:3]
    if not top:
        print(
            json.dumps(
                {
                    "status": "no_match",
                    "hint": "尝试 list 看全量 · 或扩充节点",
                    "problem": problem,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    suggestions = []
    for i, (confidence, nid, payload) in enumerate(top):
        node = payload["node"]
        suggestions.append(
            {
                "rank": i + 1,
                "id": nid,
                "name": node.get("name", ""),
                "score": payload["score"],
                "confidence": round(confidence, 3),
                "one_line": node.get("one_line", ""),
                "reason": (
                    "命中 when_to_use/one_line 关键词"
                    if not payload["blocked_by"]
                    else "命中关键词但触发 when_not_to_use"
                ),
                "blocked_by": payload["blocked_by"],
                "adoption_token": _adoption_token(nid, problem),
                "adopt_cmd": f'python scripts/thinking/think_tool.py record {nid} --outcome adopted --problem "{problem}" --adoption-token {_adoption_token(nid, problem)}',
            }
        )
    out = {
        "schema_version": 2,
        "problem": problem,
        "keywords": keywords,
        "suggestions": suggestions,
        "next_step": f"python scripts/thinking/think_tool.py show {suggestions[0]['id']}",
    }
    if args.record:
        for s in suggestions:
            _append_usage(
                {
                    "ts": _now_utc_iso(),
                    "node_id": s["id"],
                    "problem": problem,
                    "outcome": "suggested",
                    "by": args.by or "kal",
                    "source": "suggest",
                    "adoption_token": s["adoption_token"],
                    "confidence": s["confidence"],
                    "reason": s["reason"],
                    "blocked_by": s["blocked_by"],
                }
            )
        out["recorded"] = len(suggestions)
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_record(args: argparse.Namespace) -> int:
    nodes = _load_nodes()
    if args.id not in nodes:
        print(json.dumps({"status": "unknown_id", "id": args.id}, ensure_ascii=False))
        return 1
    if args.outcome not in ALLOWED_OUTCOMES:
        print(json.dumps({"status": "bad_outcome", "allowed": list(ALLOWED_OUTCOMES)}, ensure_ascii=False))
        return 1

    # GoT: refine 模式→ 在 thought_graph 中更新已有节点
    if args.refine:
        g = _load_thought_graph()
        existing = g["nodes"].get(args.id)
        if not existing:
            # 如 thought_graph 中无此节点，创建新记录
            pass
        else:
            existing["msg"] = (args.problem or "").strip() or existing.get("msg", "")
            existing["confidence"] = max(existing.get("confidence", 1.0), 0.5)
            existing["timestamp"] = _now_utc_iso()
            _save_thought_graph(g)
            entry = {
                "schema_version": 2,
                "ts": _now_utc_iso(),
                "node_id": args.id,
                "problem": (args.problem or "").strip(),
                "outcome": args.outcome,
                "by": args.by or "kal",
                "note": "refined",
                "source": args.source or "manual",
            }
            _append_usage(entry)
            print(json.dumps({"status": "refined", "entry": entry, "thought_node_updated": True}, ensure_ascii=False, indent=2))
            return 0

    # GoT: parent 参数 → 写入 thought_graph 父子关系
    parent_id = (args.parent or "").strip()
    if parent_id:
        g = _load_thought_graph()
        # 确保父节点存在
        if parent_id not in g["nodes"]:
            # 自动创建父节点桩
            g["nodes"][parent_id] = {
                "node_id": parent_id,
                "msg": f"(auto-created parent for {args.id})",
                "timestamp": _now_utc_iso(),
            }
        # 创建或更新当前节点
        child_entry = {
            "node_id": args.id,
            "msg": (args.problem or "").strip() or f"record: {args.id}",
            "confidence": 1.0,
            "parent_ids": [parent_id],
            "timestamp": _now_utc_iso(),
        }
        g["nodes"][args.id] = child_entry
        if parent_id not in g["nodes"][args.id].get("children_ids", []):
            g["nodes"][parent_id].setdefault("children_ids", []).append(args.id)
        g["edges"].append({"source": parent_id, "target": args.id, "relation": "GENERATED_FROM"})
        _save_thought_graph(g)

    entry = {
        "schema_version": 2,
        "ts": _now_utc_iso(),
        "node_id": args.id,
        "problem": (args.problem or "").strip(),
        "outcome": args.outcome,
        "by": args.by or "kal",
        "note": (args.note or "").strip(),
        "source": args.source or "manual",
    }
    if args.trace_id:
        entry["trace_id"] = args.trace_id
    if args.adoption_token:
        entry["adoption_token"] = args.adoption_token
    if args.reason:
        entry["reason"] = args.reason
    if parent_id:
        entry["parent_id"] = parent_id
    _append_usage(entry)
    print(json.dumps({"status": "recorded", "entry": entry}, ensure_ascii=False, indent=2))
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    if not INDEX_FILE.exists():
        print(json.dumps({"status": "no_index", "path": str(INDEX_FILE)}, ensure_ascii=False))
        return 1
    print(INDEX_FILE.read_text(encoding="utf-8"))
    return 0


def cmd_weekly_review(args: argparse.Namespace) -> int:
    nodes = _load_nodes()
    usage = _load_usage()
    cutoff_days = args.days or 7
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=cutoff_days)
    recent = [u for u in usage if _parse_ts(u.get("ts", "")) and _parse_ts(u.get("ts", "")) >= cutoff]

    counters = {nid: {k: 0 for k in ALLOWED_OUTCOMES} for nid in nodes}
    for u in recent:
        nid = str(u.get("node_id", ""))
        oc = str(u.get("outcome", ""))
        if nid in counters and oc in ALLOWED_OUTCOMES:
            counters[nid][oc] += 1

    rows = []
    for nid, st in counters.items():
        total = sum(st.values())
        adopted = st["adopted"]
        suggested = st["suggested"]
        adopted_rate = round(adopted / suggested, 3) if suggested else None
        success_base = st["hit"] + st["partial"] + st["miss"]
        hit_rate = round(st["hit"] / success_base, 3) if success_base else 0.0
        miss_rate = round(st["miss"] / success_base, 3) if success_base else 0.0
        rows.append(
            {
                "id": nid,
                "total": total,
                "suggested": st["suggested"],
                "adopted": adopted,
                "skipped": st["skipped"],
                "hit": st["hit"],
                "partial": st["partial"],
                "miss": st["miss"],
                "adopted_rate": adopted_rate,
                "hit_rate": hit_rate,
                "miss_rate": miss_rate,
            }
        )
    rows.sort(key=lambda r: (-r["total"], r["id"]))

    top_used = [r for r in rows if r["total"] > 0][:5]
    zero_used = [r["id"] for r in rows if r["total"] == 0]
    high_miss = [r for r in rows if (r["hit"] + r["partial"] + r["miss"]) >= 3 and r["miss_rate"] > 0.5]
    low_adoption = [r for r in rows if r["suggested"] >= 3 and (r["adopted_rate"] or 0.0) < 0.4]

    suggestions: list[str] = []
    if zero_used:
        suggestions.append(f"{len(zero_used)} 个节点本周 0 事件 · 检查索引可见性与适用边界")
    if high_miss:
        suggestions.append(f"{len(high_miss)} 个节点 miss 率 > 50% · 建议重写 when_to_use/action_template")
    if low_adoption:
        suggestions.append(f"{len(low_adoption)} 个节点采纳率低 · 检查推荐理由与触发语义")
    if not recent:
        suggestions.append("本窗口 0 调用 · 星图断脉风险高")

    report = {
        "schema_version": 2,
        "window_days": cutoff_days,
        "window_from": cutoff.isoformat(),
        "total_records": len(recent),
        "top_used": top_used,
        "zero_used": zero_used,
        "high_miss_warnings": high_miss,
        "low_adoption_warnings": low_adoption,
        "suggestions": suggestions,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_funnel_review(args: argparse.Namespace) -> int:
    try:
        from scripts.thinking.thinking_framework_pulse import get_funnel_review
    except ImportError:
        from thinking_framework_pulse import get_funnel_review

    print(
        json.dumps(
            get_funnel_review(days=args.days, top_n=args.top),
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    nodes = _load_nodes()
    edges = _load_edges()
    usage = _load_usage()
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=max(1, args.hours))
    active_nodes = {str(u.get("node_id", "")) for u in usage if (_parse_ts(u.get("ts", "")) or cutoff) >= cutoff}
    node_ids = set(nodes.keys())
    edge_valid = [e for e in edges if str(e.get("source", "")) in node_ids and str(e.get("target", "")) in node_ids]
    connected = set()
    for e in edge_valid:
        connected.add(str(e["source"]))
        connected.add(str(e["target"]))
    orphan_nodes = sorted(node_ids - connected)
    connectivity = round((len(node_ids) - len(orphan_nodes)) / max(1, len(node_ids)), 3)
    activation = round(len(active_nodes & node_ids) / max(1, len(node_ids)), 3)
    health_score = round(100 * (0.65 * connectivity + 0.35 * activation), 1)
    out = {
        "schema_version": 2,
        "nodes_total": len(node_ids),
        "edges_total": len(edge_valid),
        "active_nodes_24h": len(active_nodes & node_ids),
        "orphan_nodes": orphan_nodes,
        "connectivity": connectivity,
        "activation": activation,
        "health_score": health_score,
        "grade": "A" if health_score >= 80 else "B" if health_score >= 60 else "C",
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_trend(args: argparse.Namespace) -> int:
    usage = _load_usage()
    days = max(1, args.days)
    today = _dt.datetime.now(_dt.timezone.utc).date()
    rows = []
    for i in range(days - 1, -1, -1):
        d = today - _dt.timedelta(days=i)
        ds = d.isoformat()
        day_items = [u for u in usage if str(u.get("ts", "")).startswith(ds)]
        rows.append(
            {
                "date": ds,
                "total": len(day_items),
                "suggested": sum(1 for u in day_items if u.get("outcome") == "suggested"),
                "adopted": sum(1 for u in day_items if u.get("outcome") == "adopted"),
                "hit": sum(1 for u in day_items if u.get("outcome") == "hit"),
                "miss": sum(1 for u in day_items if u.get("outcome") == "miss"),
            }
        )
    print(json.dumps({"schema_version": 2, "days": days, "trend": rows}, ensure_ascii=False, indent=2))
    return 0


def cmd_next_actions(args: argparse.Namespace) -> int:
    nodes = _load_nodes()
    usage = _load_usage()
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(1, args.days))
    recent = [u for u in usage if (_parse_ts(u.get("ts", "")) or cutoff) >= cutoff]
    counters = {nid: {"hit": 0, "partial": 0, "miss": 0, "suggested": 0, "adopted": 0} for nid in nodes}
    for u in recent:
        nid = str(u.get("node_id", ""))
        oc = str(u.get("outcome", ""))
        if nid in counters and oc in counters[nid]:
            counters[nid][oc] += 1
    actions = []
    for nid, st in counters.items():
        succ_base = st["hit"] + st["partial"] + st["miss"]
        miss_rate = st["miss"] / succ_base if succ_base else 0.0
        adopt_rate = st["adopted"] / st["suggested"] if st["suggested"] else 0.0
        if st["suggested"] >= 3 and adopt_rate < 0.4:
            actions.append(
                {"node_id": nid, "action": "improve_recommendation_reason", "score": round(1 - adopt_rate, 3)}
            )
        if succ_base >= 3 and miss_rate > 0.5:
            actions.append({"node_id": nid, "action": "rewrite_action_template", "score": round(miss_rate, 3)})
        if sum(st.values()) == 0:
            actions.append({"node_id": nid, "action": "consider_dormant_or_archive", "score": 0.3})
    actions.sort(key=lambda x: (-x["score"], x["node_id"]))
    print(
        json.dumps(
            {"schema_version": 2, "window_days": args.days, "next_actions": actions[: max(1, args.top)]},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


# ── GoT command functions ──────────────────────────────────


def cmd_aggregate(args: argparse.Namespace) -> int:
    """合并两条推理链为一个汇聚节点"""
    g = _load_thought_graph()
    n1 = g["nodes"].get(args.node1)
    n2 = g["nodes"].get(args.node2)
    if not n1:
        print(json.dumps({"status": "node1_not_found", "id": args.node1}, ensure_ascii=False))
        return 1
    if not n2:
        print(json.dumps({"status": "node2_not_found", "id": args.node2}, ensure_ascii=False))
        return 1

    agg_id = str(uuid.uuid4())[:8]
    conf = max(n1.get("confidence", 1.0), n2.get("confidence", 1.0))
    msg = args.msg or f"[AGGREGATE] {n1.get('msg','')} | {n2.get('msg','')}"
    node = ThoughtNode(
        node_id=agg_id,
        msg=msg,
        confidence=round(conf, 3),
        evidence_refs=list(set(n1.get("evidence_refs", []) + n2.get("evidence_refs", []))),
        parent_ids=[args.node1, args.node2],
        timestamp=_now_utc_iso(),
    )
    g["nodes"][agg_id] = node.to_dict()
    g["edges"].append({"source": args.node1, "target": agg_id, "relation": "AGGREGATES"})
    g["edges"].append({"source": args.node2, "target": agg_id, "relation": "AGGREGATES"})
    _save_thought_graph(g)

    print(json.dumps({"status": "aggregated", "aggregated_id": agg_id, "node": node.to_dict()}, ensure_ascii=False, indent=2))
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    """评估推理节点质量"""
    g = _load_thought_graph()
    node = g["nodes"].get(args.id)
    if not node:
        print(json.dumps({"status": "node_not_found", "id": args.id}, ensure_ascii=False))
        return 1
    score_val = max(0.0, min(1.0, args.score))
    node["score"] = score_val
    node["timestamp"] = _now_utc_iso()
    _save_thought_graph(g)

    pruned = score_val < 0.2
    out = {"status": "scored" if not pruned else "pruned", "id": args.id, "score": score_val, "pruned": pruned}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _truncate(msg: str, w: int = 40) -> str:
    """截断展示"""
    s = msg.replace("\n", " ")
    return s if len(s) <= w else s[:w] + "…"


def _build_mermaid(g: dict[str, Any]) -> str:
    """从 thought_graph 生成 Mermaid flowchart TD"""
    lines = ["flowchart TD"]
    nodes = g.get("nodes", {})
    edges = g.get("edges", [])
    for nid, node in nodes.items():
        label = _truncate(node.get("msg", ""), w=36)
        score = node.get("score")
        conf = node.get("confidence", 1.0)
        style = ""
        if score is not None and score < 0.2:
            style = ":::pruned"
        elif conf >= 0.8:
            style = ":::high"
        nid_esc = nid.replace("-", "_")
        lines.append(f'    {nid_esc}["{nid}: {label}"]{style}')
    for e in edges:
        src = e.get("source", "").replace("-", "_")
        tgt = e.get("target", "").replace("-", "_")
        rel = e.get("relation", "→")
        lines.append(f"    {src} --{rel}--> {tgt}")
    lines.append("")
    lines.append("classDef high fill:#d4edda,stroke:#28a745;")
    lines.append("classDef pruned fill:#f8d7da,stroke:#dc3545,stroke-dasharray: 5 5;")
    return "\n".join(lines)


def _build_ascii_topo(g: dict[str, Any]) -> str:
    """生成 ASCII 拓扑图"""
    nodes = g.get("nodes", {})
    edges = g.get("edges", [])
    if not edges:
        return "(无连线)"
    # 按 source 分组
    from collections import defaultdict
    children: dict[str, list[dict]] = defaultdict(list)
    for e in edges:
        children[e.get("source", "")].append(e)
    # 找出根（有入边或全部）
    has_parent: set[str] = set()
    for e in edges:
        has_parent.add(e.get("target", ""))
    roots = [nid for nid in nodes if nid not in has_parent] or list(nodes.keys())[:3]
    out: list[str] = []
    visited: set[str] = set()

    def _draw(nid: str, depth: int, prefix: str, is_last: bool) -> None:
        if nid in visited:
            out.append(f"{prefix}└─({nid}) 已见↑")
            return
        visited.add(nid)
        node = nodes.get(nid, {})
        msg = _truncate(node.get("msg", ""), w=30)
        score = node.get("score")
        sc = f" ⚡{score}" if score is not None else ""
        conn = "└─" if is_last else "├─"
        out.append(f"{prefix}{conn}({nid}) {msg}{sc}")
        kids = children.get(nid, [])
        next_prefix = prefix + ("   " if is_last else "│  ")
        for i, e in enumerate(kids):
            kid_id = e.get("target", "?")
            rel = e.get("relation", "→")
            last = i == len(kids) - 1
            out.append(f"{next_prefix}{'└─' if last else '├─'}{rel} →")
            _draw(kid_id, depth + 1, next_prefix, last)

    for i, r in enumerate(roots[:5]):
        _draw(r, 0, "", i == len(roots[:5]) - 1)
    return "\n".join(out)


def cmd_graph(args: argparse.Namespace) -> int:
    """查看推理图状态（sum, topo, mermaid, show, node）"""
    g = _load_thought_graph()
    if args.node:
        node = g["nodes"].get(args.node)
        if not node:
            print(json.dumps({"status": "node_not_found", "id": args.node}, ensure_ascii=False))
            return 1
        print(json.dumps(node, ensure_ascii=False, indent=2))
        return 0

    if args.mermaid:
        print(_build_mermaid(g))
        return 0

    if args.topo:
        print(_build_ascii_topo(g))
        return 0

    if args.show:
        print(json.dumps(g, ensure_ascii=False, indent=2))
        return 0

    # 默认：统计摘要
    all_nodes = g["nodes"]
    all_edges = g["edges"]
    scored = [n for n in all_nodes.values() if n.get("score") is not None]
    pruned = [n for n in all_nodes.values() if n.get("score") is not None and n["score"] < 0.2]
    summary = {
        "schema": g.get("schema", "unknown"),
        "nodes_total": len(all_nodes),
        "edges_total": len(all_edges),
        "scored": len(scored),
        "pruned": len(pruned),
        "edge_types": list({e["relation"] for e in all_edges if "relation" in e}),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="思考框架星图 CLI")
    sub = p.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="列出全部节点")
    p_list.add_argument("--tier", default=None, help="筛选 L0 / L1 / L2 / L3")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="展开一个节点完整定义")
    p_show.add_argument("id")
    p_show.add_argument("--json", action="store_true")
    p_show.set_defaults(func=cmd_show)

    p_sug = sub.add_parser("suggest", help="按问题关键词推荐节点")
    p_sug.add_argument("--problem", required=True)
    p_sug.add_argument("--record", action="store_true", help="将建议写入 usage.jsonl (outcome=suggested)")
    p_sug.add_argument("--by", default="kal")
    p_sug.add_argument("--got", action="store_true", help="启用 GoT 图式推理（优先匹配已有中间结论）")
    p_sug.add_argument("--fallback", default="", choices=["text"], help="回滚到纯文本模式")
    p_sug.set_defaults(func=cmd_suggest)

    p_rec = sub.add_parser("record", help="记录调用埋点")
    p_rec.add_argument("id")
    p_rec.add_argument("--problem", default="")
    p_rec.add_argument("--outcome", required=True, help="suggested/adopted/skipped/hit/partial/miss")
    p_rec.add_argument("--by", default="kal")
    p_rec.add_argument("--note", default="")
    p_rec.add_argument("--source", default="manual")
    p_rec.add_argument("--trace-id", default="")
    p_rec.add_argument("--adoption-token", default="")
    p_rec.add_argument("--reason", default="")
    p_rec.add_argument("--parent", default="", help="GoT: 父节点 ID（指示本节点从哪个推理链产生）")
    p_rec.add_argument("--refine", action="store_true", help="GoT: 精炼已存在节点的推理结论（更新 msg/confidence）")
    p_rec.set_defaults(func=cmd_record)

    p_idx = sub.add_parser("index", help="打印极简索引 (等同读 _index_compact.md)")
    p_idx.set_defaults(func=cmd_index)

    p_wr = sub.add_parser("weekly-review", help="周回顾 · Top/零调用/高miss/低采纳")
    p_wr.add_argument("--days", type=int, default=7)
    p_wr.set_defaults(func=cmd_weekly_review)

    p_fr = sub.add_parser("funnel-review", help="漏斗周报 · 按 node_id+adoption_token 聚合")
    p_fr.add_argument("--days", type=int, default=7)
    p_fr.add_argument("--top", type=int, default=8)
    p_fr.set_defaults(func=cmd_funnel_review)

    p_health = sub.add_parser("health", help="图谱健康摘要")
    p_health.add_argument("--hours", type=int, default=24)
    p_health.set_defaults(func=cmd_health)

    p_trend = sub.add_parser("trend", help="调用趋势")
    p_trend.add_argument("--days", type=int, default=7)
    p_trend.set_defaults(func=cmd_trend)

    p_next = sub.add_parser("next-actions", help="下一步节点治理建议")
    p_next.add_argument("--days", type=int, default=7)
    p_next.add_argument("--top", type=int, default=5)
    p_next.set_defaults(func=cmd_next_actions)

    # ── GoT 子命令 ──────────────────────────────────────────
    p_agg = sub.add_parser("aggregate", help="GoT: 合并两条推理链为一个汇聚节点")
    p_agg.add_argument("--node1", required=True, help="第一个节点 ID")
    p_agg.add_argument("--node2", required=True, help="第二个节点 ID")
    p_agg.add_argument("--msg", default="", help="汇聚后的推理结论文本（可选，默认自动合并）")
    p_agg.set_defaults(func=cmd_aggregate)

    p_score = sub.add_parser("score", help="GoT: 评估推理节点质量")
    p_score.add_argument("id", help="节点 ID")
    p_score.add_argument("--score", type=float, required=True, help="0.0-1.0 评分")
    p_score.set_defaults(func=cmd_score)

    p_gr = sub.add_parser("graph", help="GoT: 查看推理图状态")
    p_gr.add_argument("--show", action="store_true", help="展示全量推理图")
    p_gr.add_argument("--node", default="", help="查看单个节点详情")
    p_gr.add_argument("--mermaid", action="store_true", help="输出 Mermaid flowchart TD")
    p_gr.add_argument("--topo", action="store_true", help="输出 ASCII 拓扑（树状缩进）")
    p_gr.set_defaults(func=cmd_graph)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
