"""思考框架星图 · 脉搏读取单一真相源（v2）。

兼容 v1 usage 记录，同时读取 schema v2 生命周期事件：
suggested/adopted/skipped/hit/partial/miss。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any
import yaml

_ROOT = Path(__file__).resolve().parents[2]
USAGE_FILE = _ROOT / "data" / "thinking_framework" / "usage.jsonl"
NODES_DIR = _ROOT / "data" / "thinking_framework" / "nodes"
EDGES_FILE = _ROOT / "data" / "thinking_framework" / "edges.yaml"

_RESULT_OUTCOMES = {"hit", "partial", "miss"}
_LIFECYCLE_OUTCOMES = {"suggested", "adopted", "skipped", "hit", "partial", "miss"}
_NODE_HINTS = {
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
_KNOWN_TERMS = [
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

# 中文句往往无空格分词 · 用短语加权补齐「断脉/采纳摩擦」命中（与 think_tool.cmd_suggest 对齐）
_PHRASE_BOOSTS: tuple[tuple[str, str, int], ...] = (
    ("没链上", "pulse_break_diagnosis", 6),
    ("未链上", "pulse_break_diagnosis", 6),
    ("没什么调用", "pulse_break_diagnosis", 6),
    ("低调用", "pulse_break_diagnosis", 5),
    ("调用少", "pulse_break_diagnosis", 5),
    ("没人用", "pulse_break_diagnosis", 4),
    ("断脉", "pulse_break_diagnosis", 5),
    ("联想脉搏", "pulse_break_diagnosis", 5),
    ("思考框架", "pulse_break_diagnosis", 3),
    ("思考框架星图", "pulse_break_diagnosis", 4),
    ("星图", "pulse_break_diagnosis", 2),
    ("用不上", "adoption_friction_cut", 6),
    ("忘了", "adoption_friction_cut", 2),
    ("采纳率低", "adoption_friction_cut", 6),
    ("没人采纳", "adoption_friction_cut", 5),
    ("建议给了", "adoption_friction_cut", 4),
    ("采纳摩擦", "adoption_friction_cut", 5),
    ("迭代思维", "biomimetic_iterative_thinking", 7),
    ("仿生思维", "biomimetic_iterative_thinking", 7),
    ("过拟合", "biomimetic_iterative_thinking", 6),
    ("停止条件", "biomimetic_iterative_thinking", 6),
    ("最佳迭代次数", "biomimetic_iterative_thinking", 5),
    ("中心思想", "biomimetic_iterative_thinking", 4),
    ("开题", "biomimetic_iterative_thinking", 4),
    ("草稿", "biomimetic_iterative_thinking", 3),
    ("成稿", "biomimetic_iterative_thinking", 3),
    ("karpathy", "karpathy_coding_discipline", 7),
    ("Karpathy", "karpathy_coding_discipline", 7),
    ("简单优先", "karpathy_coding_discipline", 6),
    ("外科手术", "karpathy_coding_discipline", 6),
    ("外科式改动", "karpathy_coding_discipline", 6),
    ("先想清楚", "karpathy_coding_discipline", 5),
    ("目标验证", "karpathy_coding_discipline", 4),
)


def normalize_problem_key(problem: str) -> str:
    """Return a stable key for framework adoption-token grouping."""
    text = " ".join(str(problem or "").strip().lower().split())
    return text[:512]


def phrase_boost_score(text: str, node_id: str) -> int:
    """若 problem 含特定短语 · 给对应节点加分（无需空格分词）。"""
    if not text or not node_id:
        return 0
    boost = 0
    for phrase, nid, b in _PHRASE_BOOSTS:
        if nid == node_id and phrase in text:
            boost += b
    return boost


def _now_utc_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def make_adoption_token(node_id: str, problem: str) -> str:
    raw = f"{node_id}|{normalize_problem_key(problem)}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"tk-{str(node_id)[:8]}-{digest}"


def _iter_entries() -> list[dict[str, Any]]:
    if not USAGE_FILE.exists():
        return []
    out: list[dict[str, Any]] = []
    try:
        text = USAGE_FILE.read_text(encoding="utf-8-sig")
    except OSError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def _append_entry(entry: dict[str, Any]) -> None:
    USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with USAGE_FILE.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _is_duplicate(entry: dict[str, Any], minutes: int) -> bool:
    if minutes <= 0:
        return False
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(minutes=minutes)
    node_id = str(entry.get("node_id", ""))
    outcome = str(entry.get("outcome", ""))
    trace_id = str(entry.get("trace_id", ""))
    adoption_token = str(entry.get("adoption_token", ""))
    for recent in _iter_entries():
        ts = _parse_ts(recent)
        if not ts or ts < cutoff:
            continue
        if str(recent.get("node_id", "")) != node_id:
            continue
        if str(recent.get("outcome", "")) != outcome:
            continue
        if trace_id and str(recent.get("trace_id", "")) == trace_id:
            return True
        if adoption_token and str(recent.get("adoption_token", "")) == adoption_token:
            return True
    return False


def record_lifecycle_event(
    node_id: str,
    outcome: str,
    *,
    problem: str = "",
    by: str = "kal",
    source: str = "runtime",
    trace_id: str = "",
    note: str = "",
    adoption_token: str = "",
    confidence: float | None = None,
    reason: str = "",
    metadata: dict[str, Any] | None = None,
    dedup_minutes: int = 30,
) -> dict[str, Any]:
    """Append one schema-v2 lifecycle event with light dedup.

    This is the single writer API for runtime wiring. UI/readers should keep
    consuming through this module instead of writing usage.jsonl directly.
    """
    nodes = _load_nodes()
    if node_id not in nodes:
        return {"recorded": False, "reason": "unknown_node", "node_id": node_id}
    if outcome not in _LIFECYCLE_OUTCOMES:
        return {"recorded": False, "reason": "bad_outcome", "outcome": outcome}
    entry: dict[str, Any] = {
        "schema_version": 2,
        "ts": _now_utc_iso(),
        "node_id": node_id,
        "problem": str(problem or "").strip(),
        "outcome": outcome,
        "by": str(by or "kal"),
        "source": str(source or "runtime"),
    }
    if trace_id:
        entry["trace_id"] = str(trace_id)
    if note:
        entry["note"] = str(note)
    if adoption_token:
        entry["adoption_token"] = str(adoption_token)
    if confidence is not None:
        entry["confidence"] = float(confidence)
    if reason:
        entry["reason"] = str(reason)
    if metadata:
        entry["metadata"] = metadata
    if _is_duplicate(entry, dedup_minutes):
        return {"recorded": False, "reason": "dedup", "entry": entry}
    _append_entry(entry)
    return {"recorded": True, "entry": entry}


def _load_nodes() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not NODES_DIR.exists():
        return out
    for f in sorted(NODES_DIR.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue
        if isinstance(data, dict) and "id" in data:
            out[str(data["id"])] = data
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


def _parse_ts(entry: dict[str, Any]) -> _dt.datetime | None:
    ts = str(entry.get("ts", ""))
    if not ts:
        return None
    try:
        return _dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _within(entry: dict[str, Any], cutoff: _dt.datetime) -> bool:
    dt = _parse_ts(entry)
    return dt is not None and dt >= cutoff


def get_top_used(days: int = 7, n: int = 3, *, entries: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """返回 days 天窗口内 top n 被调用的节点 · 按命中次数降序。

    单条返回格式:
      {"node_id": str, "count": int, "hit_count": int, "last_ts": str, "last_problem": str}
    """
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(days, 0))
    entries = [e for e in (_iter_entries() if entries is None else entries) if _within(e, cutoff)]
    if not entries:
        return []

    count: Counter[str] = Counter()
    hit_count: Counter[str] = Counter()
    last_seen: dict[str, tuple[_dt.datetime, dict[str, Any]]] = {}
    for e in entries:
        nid = str(e.get("node_id", "")).strip()
        if not nid:
            continue
        count[nid] += 1
        if str(e.get("outcome", "")).lower() == "hit":
            hit_count[nid] += 1
        dt = _parse_ts(e) or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)
        prev = last_seen.get(nid)
        if prev is None or dt > prev[0]:
            last_seen[nid] = (dt, e)

    ranked = sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))[: max(n, 0)]
    out: list[dict[str, Any]] = []
    for nid, c in ranked:
        dt, latest_entry = last_seen.get(nid, (None, {}))
        out.append(
            {
                "node_id": nid,
                "count": c,
                "hit_count": hit_count.get(nid, 0),
                "last_ts": dt.isoformat().replace("+00:00", "Z") if dt else "",
                "last_problem": str(latest_entry.get("problem", ""))[:80],
            }
        )
    return out


def _suggest_score(node: dict[str, Any], keywords: list[str]) -> int:
    blob = " ".join(
        [
            str(node.get("id", "")),
            str(node.get("name", "")),
            str(node.get("one_line", "")),
            " ".join(node.get("when_to_use", []) if isinstance(node.get("when_to_use"), list) else []),
            " ".join(_NODE_HINTS.get(str(node.get("id", "")), [])),
        ]
    ).lower()
    return sum(1 for k in keywords if k.lower() in blob)


def suggest_for_context(
    problem: str,
    top_n: int = 2,
    *,
    record: bool = False,
    by: str = "kal",
    source: str = "runtime_suggest",
    trace_id: str = "",
    dedup_minutes: int = 30,
    nodes: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    text = str(problem or "").strip()
    if not text:
        return []
    _nodes = _load_nodes() if nodes is None else nodes
    if not _nodes:
        return []
    keywords = [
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
    for term in _KNOWN_TERMS:
        if term in text and term not in keywords:
            keywords.append(term)
    ranked = []
    for nid, node in _nodes.items():
        s = _suggest_score(node, keywords) + phrase_boost_score(text, nid)
        if s <= 0:
            continue
        ranked.append((s, nid, node))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    out: list[dict[str, Any]] = []
    for score, nid, node in ranked[: max(1, top_n)]:
        confidence = min(0.95, 0.45 + 0.08 * score)
        adoption_token = make_adoption_token(nid, text)
        lifecycle = None
        if record:
            lifecycle = record_lifecycle_event(
                nid,
                "suggested",
                problem=text,
                by=by,
                source=source,
                trace_id=trace_id,
                adoption_token=adoption_token,
                confidence=confidence,
                reason="runtime_context_match",
                dedup_minutes=dedup_minutes,
            )
        out.append(
            {
                "node_id": nid,
                "name": str(node.get("name", "")),
                "score": score,
                "confidence": round(confidence, 3),
                "adoption_token": adoption_token,
                "one_line": str(node.get("one_line", "")),
                "lifecycle": lifecycle,
            }
        )
    return out


def get_graph_health(hours: int = 24, *, nodes: dict[str, dict[str, Any]] | None = None, edges: list[dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    _nodes = _load_nodes() if nodes is None else nodes
    node_ids = set(_nodes.keys())
    _edges = _load_edges() if edges is None else edges
    valid_edges = [e for e in _edges if str(e.get("source", "")) in node_ids and str(e.get("target", "")) in node_ids]
    connected = set()
    for edge in valid_edges:
        connected.add(str(edge["source"]))
        connected.add(str(edge["target"]))
    orphans = sorted(node_ids - connected)

    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=max(hours, 1))
    active = set()
    for e in (_iter_entries() if entries is None else entries):
        ts = _parse_ts(e)
        if not ts or ts < cutoff:
            continue
        nid = str(e.get("node_id", "")).strip()
        if nid:
            active.add(nid)
    connectivity = (len(node_ids) - len(orphans)) / max(1, len(node_ids))
    activation = len(active & node_ids) / max(1, len(node_ids))
    score = round(100 * (0.65 * connectivity + 0.35 * activation), 1)
    return {
        "nodes_total": len(node_ids),
        "edges_total": len(valid_edges),
        "orphans": orphans,
        "active_nodes_24h": len(active & node_ids),
        "connectivity": round(connectivity, 3),
        "activation": round(activation, 3),
        "score": score,
        "grade": "A" if score >= 80 else "B" if score >= 60 else "C",
    }


def get_quality_summary(days: int = 7, *, entries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(days, 1))
    _recs = [e for e in (_iter_entries() if entries is None else entries) if _within(e, cutoff)]
    suggested = [e for e in _recs if str(e.get("outcome", "")).lower() == "suggested"]
    adopted = [e for e in _recs if str(e.get("outcome", "")).lower() == "adopted"]
    resolved = [e for e in _recs if str(e.get("outcome", "")).lower() in _RESULT_OUTCOMES]
    hit = sum(1 for e in resolved if str(e.get("outcome", "")).lower() == "hit")
    miss = sum(1 for e in resolved if str(e.get("outcome", "")).lower() == "miss")
    return {
        "window_days": days,
        "suggested": len(suggested),
        "adopted": len(adopted),
        "adoption_rate": round(len(adopted) / len(suggested), 3) if suggested else None,
        "resolved": len(resolved),
        "hit_rate": round(hit / len(resolved), 3) if resolved else 0.0,
        "miss_rate": round(miss / len(resolved), 3) if resolved else 0.0,
    }


def get_zero_used_nodes(days: int = 7, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> list[str]:
    _nodes = _load_nodes() if nodes is None else nodes
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(days, 1))
    used = {
        str(e.get("node_id", "")).strip()
        for e in (_iter_entries() if entries is None else entries)
        if _within(e, cutoff) and str(e.get("outcome", "")).lower() in _LIFECYCLE_OUTCOMES
    }
    return sorted([nid for nid in _nodes if nid not in used])


def _build_outcome_counters(days: int, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> dict[str, Counter[str]]:
    _nodes = _load_nodes() if nodes is None else nodes
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(days, 1))
    counters = {nid: Counter() for nid in _nodes}
    for entry in (_iter_entries() if entries is None else entries):
        if not _within(entry, cutoff):
            continue
        nid = str(entry.get("node_id", "")).strip()
        oc = str(entry.get("outcome", "")).strip().lower()
        if nid in counters and oc in _LIFECYCLE_OUTCOMES:
            counters[nid][oc] += 1
    return counters


def get_zero_suggested_nodes(days: int = 7, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> list[str]:
    counters = _build_outcome_counters(days, nodes=nodes, entries=entries)
    return sorted([nid for nid, c in counters.items() if c.get("suggested", 0) == 0])


def get_zero_resolved_nodes(days: int = 7, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> list[str]:
    counters = _build_outcome_counters(days, nodes=nodes, entries=entries)
    out: list[str] = []
    for nid, c in counters.items():
        resolved = c.get("hit", 0) + c.get("partial", 0) + c.get("miss", 0)
        if resolved == 0:
            out.append(nid)
    return sorted(out)


def get_archive_candidates(days: int = 45, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    counters = _build_outcome_counters(days, nodes=nodes, entries=entries)
    out: list[dict[str, Any]] = []
    for nid, c in counters.items():
        lifecycle_total = sum(c.values())
        resolved_total = c.get("hit", 0) + c.get("partial", 0) + c.get("miss", 0)
        if resolved_total == 0 and lifecycle_total == 0:
            out.append(
                {
                    "node_id": nid,
                    "resolved_zero_days": days,
                    "lifecycle_zero_days": days,
                    "decision": "archive_candidate",
                }
            )
    return sorted(out, key=lambda item: item["node_id"])


def get_adoption_gap_nodes(days: int = 7, min_suggested: int = 3, max_adopt_rate: float = 0.4, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    counters = _build_outcome_counters(days, nodes=nodes, entries=entries)
    out: list[dict[str, Any]] = []
    for nid, c in counters.items():
        suggested = c.get("suggested", 0)
        adopted = c.get("adopted", 0)
        if suggested < min_suggested:
            continue
        adopt_rate = adopted / suggested if suggested else 0.0
        if adopt_rate < max_adopt_rate:
            out.append(
                {
                    "node_id": nid,
                    "suggested": suggested,
                    "adopted": adopted,
                    "adoption_rate": round(adopt_rate, 3),
                }
            )
    out.sort(key=lambda item: (item["adoption_rate"], -item["suggested"], item["node_id"]))
    return out


def get_next_actions(top_n: int = 5, days: int = 7, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    counters = _build_outcome_counters(days, nodes=nodes, entries=entries)

    actions: list[dict[str, Any]] = []
    adoption_gaps = get_adoption_gap_nodes(days=days, nodes=nodes, entries=entries)
    for item in adoption_gaps:
        actions.append(
            {
                "node_id": item["node_id"],
                "action": "improve_adoption_reason",
                "score": round(1 - float(item["adoption_rate"]), 3),
                "adoption_rate": item["adoption_rate"],
                "suggested": item["suggested"],
                "adopted": item["adopted"],
            }
        )

    for nid, c in counters.items():
        resolved = c.get("hit", 0) + c.get("partial", 0) + c.get("miss", 0)
        miss_rate = c.get("miss", 0) / resolved if resolved else 0.0
        total = sum(c.values())
        if resolved >= 3 and miss_rate > 0.5:
            actions.append({"node_id": nid, "action": "rewrite_action_template", "score": round(miss_rate, 3)})
        if total == 0:  # keep archive suggestion lower priority than adoption gap
            actions.append({"node_id": nid, "action": "consider_dormant_or_archive", "score": 0.3})
    actions.sort(key=lambda x: (-x["score"], x["node_id"]))
    return actions[: max(1, top_n)]


def get_funnel_review(days: int = 7, top_n: int = 8, *, nodes: dict[str, dict[str, Any]] | None = None, entries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return adoption funnel metrics grouped by node_id + adoption_token.

    The raw usage stream is audit data. This reader collapses repeated
    suggested events from the same chain so weekly review reflects true
    adoption and result lifecycle instead of log volume.
    """
    days = max(days, 1)
    top_n = max(top_n, 1)
    _nodes = _load_nodes() if nodes is None else nodes
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=days)
    _recs = [
        entry
        for entry in (_iter_entries() if entries is None else entries)
        if _within(entry, cutoff)
        and str(entry.get("node_id", "")).strip() in _nodes
        and str(entry.get("outcome", "")).strip().lower() in _LIFECYCLE_OUTCOMES
    ]

    chains: dict[tuple[str, str], dict[str, Any]] = {}
    legacy_seq = 0
    for entry in _recs:
        node_id = str(entry.get("node_id", "")).strip()
        outcome = str(entry.get("outcome", "")).strip().lower()
        adoption_token = str(entry.get("adoption_token", "")).strip()
        if adoption_token:
            chain_key = adoption_token
        else:
            legacy_seq += 1
            chain_key = f"legacy:{legacy_seq}"
        chain = chains.setdefault(
            (node_id, chain_key),
            {
                "node_id": node_id,
                "adoption_token": adoption_token,
                "events": Counter(),
                "first_ts": str(entry.get("ts", "")),
                "last_ts": str(entry.get("ts", "")),
                "last_result": "",
                "last_problem": "",
                "legacy_without_token": not adoption_token,
            },
        )
        chain["events"][outcome] += 1
        chain["last_ts"] = str(entry.get("ts", "")) or chain["last_ts"]
        if entry.get("problem"):
            chain["last_problem"] = str(entry.get("problem", ""))
        if outcome in _RESULT_OUTCOMES:
            chain["last_result"] = outcome

    per_node: dict[str, dict[str, Any]] = {
        nid: {
            "node_id": nid,
            "suggested_chains": 0,
            "adopted_chains": 0,
            "skipped_chains": 0,
            "resolved_chains": 0,
            "result_without_adoption": 0,
            "hit_chains": 0,
            "partial_chains": 0,
            "miss_chains": 0,
            "duplicated_suggestions": 0,
            "duplicated_results": 0,
            "legacy_without_token": 0,
        }
        for nid in _nodes
    }

    chains_total = 0
    duplicated_suggestions = 0
    duplicated_results = 0
    for chain in chains.values():
        chains_total += 1
        node_id = chain["node_id"]
        events: Counter[str] = chain["events"]
        row = per_node[node_id]
        if events.get("suggested", 0):
            row["suggested_chains"] += 1
            extra_suggested = max(0, events["suggested"] - 1)
            row["duplicated_suggestions"] += extra_suggested
            duplicated_suggestions += extra_suggested
        if events.get("adopted", 0):
            row["adopted_chains"] += 1
        if events.get("skipped", 0):
            row["skipped_chains"] += 1
        result_total = sum(events.get(item, 0) for item in _RESULT_OUTCOMES)
        if result_total:
            row["resolved_chains"] += 1
            if not events.get("adopted", 0):
                row["result_without_adoption"] += 1
            last_result = str(chain.get("last_result", ""))
            if last_result == "hit":
                row["hit_chains"] += 1
            elif last_result == "partial":
                row["partial_chains"] += 1
            elif last_result == "miss":
                row["miss_chains"] += 1
            extra_results = max(0, result_total - 1)
            row["duplicated_results"] += extra_results
            duplicated_results += extra_results
        if chain.get("legacy_without_token"):
            row["legacy_without_token"] += 1

    rows: list[dict[str, Any]] = []
    for row in per_node.values():
        suggested = int(row["suggested_chains"])
        adopted = int(row["adopted_chains"])
        resolved = int(row["resolved_chains"])
        row["adoption_rate"] = round(adopted / suggested, 3) if suggested else None
        row["resolution_rate"] = round(min(1.0, resolved / adopted), 3) if adopted else None
        row["hit_rate"] = round(row["hit_chains"] / resolved, 3) if resolved else 0.0
        row["miss_rate"] = round(row["miss_chains"] / resolved, 3) if resolved else 0.0
        if sum(v for k, v in row.items() if k.endswith("_chains")) or row["duplicated_suggestions"]:
            rows.append(row)

    rows.sort(
        key=lambda item: (
            -int(item["suggested_chains"]),
            -int(item["adopted_chains"]),
            -int(item["resolved_chains"]),
            item["node_id"],
        )
    )

    actions: list[dict[str, Any]] = []
    for row in rows:
        if int(row["suggested_chains"]) >= 3 and (row["adoption_rate"] or 0.0) < 0.4:
            actions.append(
                {
                    "node_id": row["node_id"],
                    "action": "cut_adoption_friction",
                    "score": round(1 - float(row["adoption_rate"] or 0.0), 3),
                    "suggested_chains": row["suggested_chains"],
                    "adopted_chains": row["adopted_chains"],
                }
            )
        if int(row["adopted_chains"]) >= 1 and int(row["resolved_chains"]) == 0:
            actions.append(
                {
                    "node_id": row["node_id"],
                    "action": "fix_return_writeback",
                    "score": 0.8,
                    "adopted_chains": row["adopted_chains"],
                }
            )
        if int(row["resolved_chains"]) >= 3 and float(row["miss_rate"]) > 0.5:
            actions.append(
                {
                    "node_id": row["node_id"],
                    "action": "rewrite_node_definition",
                    "score": round(float(row["miss_rate"]), 3),
                    "miss_rate": row["miss_rate"],
                }
            )
        if int(row["duplicated_suggestions"]) > 0:
            actions.append(
                {
                    "node_id": row["node_id"],
                    "action": "reduce_duplicate_suggestions",
                    "score": round(min(1.0, int(row["duplicated_suggestions"]) / 10), 3),
                    "duplicated_suggestions": row["duplicated_suggestions"],
                }
            )
    actions.sort(key=lambda item: (-float(item["score"]), item["node_id"], item["action"]))

    suggested_total = sum(int(row["suggested_chains"]) for row in rows)
    adopted_total = sum(int(row["adopted_chains"]) for row in rows)
    resolved_total = sum(int(row["resolved_chains"]) for row in rows)
    result_without_adoption_total = sum(int(row["result_without_adoption"]) for row in rows)
    hit_total = sum(int(row["hit_chains"]) for row in rows)
    miss_total = sum(int(row["miss_chains"]) for row in rows)
    return {
        "schema_version": 2,
        "window_days": days,
        "raw_events": len(_recs),
        "chains_total": chains_total,
        "suggested_chains": suggested_total,
        "adopted_chains": adopted_total,
        "skipped_chains": sum(int(row["skipped_chains"]) for row in rows),
        "resolved_chains": resolved_total,
        "hit_chains": hit_total,
        "partial_chains": sum(int(row["partial_chains"]) for row in rows),
        "miss_chains": miss_total,
        "adoption_rate": round(adopted_total / suggested_total, 3) if suggested_total else None,
        "resolution_rate": round(min(1.0, resolved_total / adopted_total), 3) if adopted_total else None,
        "result_without_adoption": result_without_adoption_total,
        "hit_rate": round(hit_total / resolved_total, 3) if resolved_total else 0.0,
        "miss_rate": round(miss_total / resolved_total, 3) if resolved_total else 0.0,
        "duplicated_suggestions": duplicated_suggestions,
        "duplicated_results": duplicated_results,
        "legacy_without_token": sum(int(row["legacy_without_token"]) for row in rows),
        "per_node": rows[:top_n],
        "top_actions": actions[:top_n],
    }


def get_active_frameworks(hours: int = 24, *, entries: list[dict[str, Any]] | None = None) -> list[str]:
    """返回 hours 小时窗口内被调过的节点列表 · 按最近调用时间降序 · 唯一化。"""
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=max(hours, 0))
    entries = [e for e in (_iter_entries() if entries is None else entries) if _within(e, cutoff)]
    if not entries:
        return []
    latest: dict[str, _dt.datetime] = {}
    for e in entries:
        nid = str(e.get("node_id", "")).strip()
        dt = _parse_ts(e)
        if not nid or dt is None:
            continue
        if nid not in latest or dt > latest[nid]:
            latest[nid] = dt
    return [nid for nid, _ in sorted(latest.items(), key=lambda kv: kv[1], reverse=True)]


def get_lifecycle_status(hours: int = 24, *, entries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Summarize true runtime lifecycle state without inventing activity."""
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=max(hours, 1))
    entries = [e for e in (_iter_entries() if entries is None else entries) if _within(e, cutoff)]
    counters = {key: 0 for key in sorted(_LIFECYCLE_OUTCOMES)}
    per_node: dict[str, dict[str, Any]] = {}
    for entry in entries:
        node_id = str(entry.get("node_id", "")).strip()
        outcome = str(entry.get("outcome", "")).strip().lower()
        if outcome not in _LIFECYCLE_OUTCOMES:
            continue
        counters[outcome] += 1
        if not node_id:
            continue
        row = per_node.setdefault(
            node_id,
            {"node_id": node_id, "suggested": 0, "adopted": 0, "skipped": 0, "resolved": 0, "latest_event": ""},
        )
        if outcome in ("hit", "partial", "miss"):
            row["resolved"] += 1
        else:
            row[outcome] += 1
        row["latest_event"] = outcome

    if counters["hit"] or counters["partial"] or counters["miss"]:
        state = "written_back"
        label = "已回写"
    elif counters["adopted"]:
        state = "adopted"
        label = "已采纳"
    elif counters["suggested"]:
        state = "suggested"
        label = "建议中"
    else:
        state = "unwired"
        label = "未链上"

    return {
        "window_hours": hours,
        "state": state,
        "label": label,
        "counts": counters,
        "per_node": sorted(per_node.values(), key=lambda item: item["node_id"]),
        "latest_events": entries[-8:],
    }


def get_pulse_summary(
    top_days: int = 7,
    top_n: int = 3,
    active_hours: int = 24,
    *,
    nodes: dict[str, dict[str, Any]] | None = None,
    entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """顶层卡/面板统一快照：供 memory_bus / session-mind / UI 直接塞。"""
    top = get_top_used(days=top_days, n=top_n, entries=entries)
    active = get_active_frameworks(hours=active_hours, entries=entries)
    quality = get_quality_summary(days=top_days, entries=entries)
    graph_health = get_graph_health(hours=active_hours, nodes=nodes, entries=entries)
    lifecycle = get_lifecycle_status(hours=active_hours, entries=entries)
    zero_used = get_zero_used_nodes(days=top_days, nodes=nodes, entries=entries)
    zero_suggested = get_zero_suggested_nodes(days=top_days, nodes=nodes, entries=entries)
    zero_resolved = get_zero_resolved_nodes(days=top_days, nodes=nodes, entries=entries)
    archive_candidates_45d = get_archive_candidates(days=45, nodes=nodes, entries=entries)
    adoption_gap_nodes = get_adoption_gap_nodes(days=top_days, nodes=nodes, entries=entries)
    next_actions = get_next_actions(top_n=top_n, days=top_days, nodes=nodes, entries=entries)
    return {
        "schema_version": 2,
        "top_used": top,
        "active_frameworks_last_24h": active,
        "zero_used_nodes": zero_used,
        "zero_suggested_nodes": zero_suggested,
        "zero_resolved_nodes": zero_resolved,
        "archive_candidates_45d": archive_candidates_45d,
        "adoption_gap_nodes": adoption_gap_nodes,
        "quality": quality,
        "graph_health": graph_health,
        "lifecycle": lifecycle,
        "next_actions": next_actions,
        "has_data": bool(top or active or quality.get("suggested") or quality.get("resolved")),
        "windows": {
            "top_days": top_days,
            "active_hours": active_hours,
        },
    }


if __name__ == "__main__":
    print(json.dumps(get_pulse_summary(), ensure_ascii=False, indent=2))
