#!/usr/bin/env python3
"""SIQQIS_CORE 自学习执行链路解析器。

SSOT: docs/platform/SIQQIS_AUTONOMOUS_LEARNING_FRAMEWORK_PLAN.md
Registry: data/sharingan/self_learning/execution_chain_registry.json
Owner engine: eng-sharingan

修改前置条件:
- 先读 docs/platform/SIQQIS_AUTONOMOUS_LEARNING_FRAMEWORK_PLAN.md §6.4 与 docs/platform/SHARINGAN_ENGINE_SSOT.md §八。
- 先读 data/sharingan/self_learning/execution_chain_registry.json，保持字段与本脚本输出一致。
修改约束:
- 不把自学习注册为新的 Engine Codex 引擎；它是 eng-sharingan 内部执行链。
- 本脚本只产出链路决策 artifact，不直接调用 LLM/WebSearch/写规则。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = ROOT / "data" / "sharingan" / "self_learning" / "execution_chain_registry.json"
DECISION_DIR = ROOT / "data" / "sharingan" / "self_learning" / "chain_decisions"
DEAD_ENDS_DIR = ROOT / "data" / "sharingan" / "self_learning" / "dead_ends"

DIFF_JUDGEMENTS = {"already_have", "same_direction_but_thin", "true_gap"}
DIGESTION_TIERS = {"digest_deferred", "digest_gated", "digest_now"}
SOURCE_HEAT = {"low", "medium", "high"}


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_registry() -> Dict[str, Any]:
    try:
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"registry not found: {REGISTRY_PATH.relative_to(ROOT)}")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"registry invalid json: {exc}") from exc


def _branch_trigger_policy(registry: Dict[str, Any]) -> List[str]:
    branches = registry.get("optional_branches") or []
    if not branches:
        return []
    return list(branches[0].get("trigger_policy") or [])


def _decision_id_for_path(path: Path) -> str:
    return "dec_" + hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:16]


def _parse_ts(value: Any) -> _dt.datetime | None:
    if not value:
        return None
    try:
        return _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _resolve_chain_ref(registry: Dict[str, Any], topic_id: str) -> Dict[str, Any]:
    matches = [
        chain
        for chain in (registry.get("chains") or [])
        if chain.get("topic_id") == topic_id and chain.get("status") == "active"
    ]
    if len(matches) == 1:
        return {"chain_id": matches[0].get("chain_id"), "status": "active"}
    return {"chain_id": None, "status": "ambiguous" if matches else "unregistered"}


def _stable_event_id(entry: Dict[str, Any]) -> str:
    explicit = entry.get("event_id") or entry.get("adoption_token")
    if explicit:
        return str(explicit)
    payload = json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "evt_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _write_decision_record(path: Path, decision: Dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(decision, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def decide_branch(
    *,
    topic_id: str,
    diff_judgement: str,
    digestion_tier: str,
    source_heat: str = "low",
    failure_retro: bool = False,
    repeated_pitfall: bool = False,
    evidence_refs: List[str] | None = None,
) -> Dict[str, Any]:
    registry = _load_registry()
    reasons: List[str] = []

    if source_heat == "high":
        reasons.append("hot_claim")
    if diff_judgement == "true_gap":
        reasons.append("unclear_true_gap")
    if diff_judgement == "same_direction_but_thin" and digestion_tier in {"digest_gated", "digest_now"}:
        reasons.append("unclear_same_direction_but_thin")
    if failure_retro:
        reasons.append("failure_retro")
    if repeated_pitfall:
        reasons.append("repeated_pitfall")

    trigger_policy = set(_branch_trigger_policy(registry))
    matched = [reason for reason in reasons if reason in trigger_policy]
    should_call = bool(matched)
    branch = (registry.get("optional_branches") or [{}])[0]
    chain_ref = _resolve_chain_ref(registry, topic_id)

    return {
        "schema": "siqqis_core.self_learning.chain_decision.v2",
        "created_at": _utc_now(),
        "decision_id": "dec_" + uuid.uuid4().hex[:16],
        "subject_id": registry.get("subject_id"),
        "chain_id": chain_ref["chain_id"],
        "chain_ref": chain_ref,
        "lifecycle_status": "created",
        "topic_id": topic_id,
        "diff_judgement": diff_judgement,
        "digestion_tier": digestion_tier,
        "source_heat": source_heat,
        "evidence_refs": evidence_refs or [],
        "evidence_effectiveness": "medium",
        "feedback_loop": {
            "total_hits": 0,
            "total_uses": 0,
            "last_feedback_at": None,
            "hit_topics": [],
        },
        "optional_branch": {
            "branch_id": branch.get("branch_id", "sharingan_insight_chain"),
            "engine_codex_id": branch.get("engine_codex_id", "eng-sharingan"),
            "should_call": should_call,
            "matched_triggers": matched,
            "reason": "matched trigger policy" if should_call else "no high-intensity insight trigger",
        },
        "writeback_contract": branch.get("writeback_contract") or [],
        "hypothesis_policy": "结论无可验证证据时只能标记 hypothesis，不得直接升格工程排期。",
        "downstream_distill": {
            "script": "scripts/agent/cognitive_distiller.py",
            "output": "data/cognitive_distill/atoms.jsonl",
            "description": "自学习链路决策中的 evidence_refs 经写轮眼 promote 后可被 cognitive_distiller 蒸馏为认知原子",
        },
    }


def _write_decision(decision: Dict[str, Any]) -> Path:
    DECISION_DIR.mkdir(parents=True, exist_ok=True)
    safe_topic = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in decision["topic_id"])[:80]
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = DECISION_DIR / f"{ts}_{decision['decision_id']}_{safe_topic}.json"
    out.write_text(json.dumps(decision, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def cmd_inspect(args: argparse.Namespace) -> int:
    registry = _load_registry()
    if args.json:
        print(json.dumps(registry, ensure_ascii=False, indent=2))
    else:
        print(f"chain_id={registry.get('chain_id')} owner={registry.get('owner_engine')}")
        for branch in registry.get("optional_branches") or []:
            triggers = ",".join(branch.get("trigger_policy") or [])
            print(
                f"optional_branch={branch.get('branch_id')} engine={branch.get('engine_codex_id')} triggers={triggers}"
            )
    return 0


def cmd_decide(args: argparse.Namespace) -> int:
    refs = [ref for ref in (args.evidence_ref or []) if ref]
    decision = decide_branch(
        topic_id=args.topic_id,
        diff_judgement=args.diff_judgement,
        digestion_tier=args.digestion_tier,
        source_heat=args.source_heat,
        failure_retro=args.failure_retro,
        repeated_pitfall=args.repeated_pitfall,
        evidence_refs=refs,
    )
    if args.write_artifact:
        out = _write_decision(decision)
        decision["artifact_path"] = out.relative_to(ROOT).as_posix()
    if args.json:
        print(json.dumps(decision, ensure_ascii=False, indent=2))
    else:
        branch = decision["optional_branch"]
        print(
            f"topic={decision['topic_id']} branch={branch['branch_id']} "
            f"should_call={branch['should_call']} triggers={','.join(branch['matched_triggers']) or '-'}"
        )
        if args.write_artifact:
            print(f"artifact={decision['artifact_path']}")
    return 0


def _load_decision_records() -> list[tuple[Path, dict[str, Any]]]:
    """Load decisions with stable IDs for legacy files, without rewriting them."""
    records: list[tuple[Path, dict[str, Any]]] = []
    if not DECISION_DIR.exists():
        return records
    for path in sorted(DECISION_DIR.glob("*.json"), reverse=True):
        try:
            decision = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        decision.setdefault("decision_id", _decision_id_for_path(path))
        decision.setdefault("subject_id", "legacy")
        decision.setdefault("chain_ref", {"chain_id": decision.get("chain_id"), "status": "legacy"})
        decision.setdefault("lifecycle_status", "legacy")
        records.append((path, decision))
    return records


def _load_chain_decisions() -> list[dict[str, Any]]:
    """加载全部 chain_decision 文件"""
    return [decision for _, decision in _load_decision_records()]


def _load_think_tool_usage(days: int = 7) -> list[dict[str, Any]]:
    """加载 think_tool usage.jsonl 最近 N 天 hit 记录"""
    usage_file = ROOT / "data" / "thinking_framework" / "usage.jsonl"
    out: list[dict[str, Any]] = []
    if not usage_file.exists():
        return out
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=days)
    for line in usage_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts_str = entry.get("ts", "")
        try:
            ts = _dt.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        if ts >= cutoff and entry.get("outcome") in ("hit", "adopted", "partial"):
            out.append(entry)
    return out


def _decision_matches_problem(decision: Dict[str, Any], problem: str) -> bool:
    tokens = [
        token.strip().lower()
        for token in problem.replace(":", " ").replace("::", " ").replace("/", " ").split()
        if len(token.strip()) >= 2
    ]
    if not tokens:
        return False
    haystack = f"{decision.get('topic_id', '')} {decision.get('digest_summary', '')}".lower()
    return any(token in haystack for token in tokens)


def update_effectiveness_from_feedback(days: int = 7) -> dict[str, Any]:
    """Consume each usage event once and write back by exact decision path."""
    records = _load_decision_records()
    usage_hits = _load_think_tool_usage(days=days)

    if not records:
        return {"status": "no_chain_decisions", "updated": 0, "unassigned_events": 0}
    if not usage_hits:
        return {"status": "no_feedback_data", "updated": 0, "unassigned_events": 0}

    by_id = {str(decision.get("decision_id")): (path, decision) for path, decision in records}
    changed: dict[Path, Dict[str, Any]] = {}
    unassigned_events = 0
    new_events = 0

    for usage in usage_hits:
        event_id = str(usage.get("_event_id") or _stable_event_id(usage))
        explicit_id = str(usage.get("decision_id") or "")
        if explicit_id:
            target = by_id.get(explicit_id)
            targets = [target] if target else []
        else:
            problem = str(usage.get("problem", "")).strip()
            targets = [
                (path, decision)
                for path, decision in records
                if _decision_matches_problem(decision, problem)
            ]

        if len(targets) != 1:
            unassigned_events += 1
            continue

        path, decision = targets[0]
        feedback = decision.get("feedback_loop") or {}
        if "processed_event_ids" not in feedback:
            if feedback.get("total_hits") or feedback.get("total_uses"):
                feedback["legacy_total_hits"] = feedback.get("total_hits", 0)
                feedback["legacy_total_uses"] = feedback.get("total_uses", 0)
            feedback["total_hits"] = 0
            feedback["total_uses"] = 0
            feedback["processed_event_ids"] = []

        processed = list(feedback.get("processed_event_ids") or [])
        if event_id in processed:
            continue

        processed.append(event_id)
        feedback["processed_event_ids"] = processed
        feedback["total_hits"] = int(feedback.get("total_hits") or 0) + 1
        feedback["total_uses"] = int(feedback.get("total_uses") or 0) + 1
        feedback["last_feedback_at"] = str(usage.get("ts") or _utc_now())
        hit_topics = list(feedback.get("hit_topics") or [])
        topic_id = str(decision.get("topic_id") or "")
        if topic_id and topic_id not in hit_topics:
            hit_topics.append(topic_id)
        feedback["hit_topics"] = hit_topics

        if feedback["total_hits"] >= 3:
            decision["evidence_effectiveness"] = "high"
        elif feedback["total_hits"] >= 1:
            decision["evidence_effectiveness"] = "medium"

        decision["feedback_loop"] = feedback
        decision["lifecycle_status"] = "observed"
        decision.setdefault("schema", "siqqis_core.self_learning.chain_decision.v2")
        changed[path] = decision
        new_events += 1

    for path, decision in changed.items():
        _write_decision_record(path, decision)

    return {
        "status": "done",
        "total_chain_decisions": len(records),
        "hit_records_in_window": len(usage_hits),
        "new_events": new_events,
        "updated": len(changed),
        "unassigned_events": unassigned_events,
    }


def cmd_feedback(args: argparse.Namespace) -> int:
    result = update_effectiveness_from_feedback(days=args.days)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _detect_stagnant_topics(max_idle_rounds: int = 3) -> Dict[str, Any]:
    """检测停滞的 topic：feedback_loop.total_hits == 0 连续 N 轮。

    对标 AutoScientists 的 stagnation detection：
    rotations_since_keep >= 3 → 触发重组。
    适配为串行版：total_hits == 0 连续 max_idle_rounds 轮。
    """
    chain_decisions = _load_chain_decisions()
    if not chain_decisions:
        return {"status": "no_chain_decisions", "stagnant_topics": []}

    # 按 topic_id 分组，每组按 created_at 排序
    from collections import defaultdict
    by_topic: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for dec in chain_decisions:
        topic_id = str(dec.get("topic_id", ""))
        by_topic[topic_id].append(dec)

    stagnant_topics: list[dict[str, Any]] = []
    now = _dt.datetime.now(_dt.timezone.utc)
    threshold_days = max_idle_rounds * 7

    for topic_id, entries in by_topic.items():
        entries.sort(key=lambda e: str(e.get("created_at", "")), reverse=True)
        latest = entries[0]
        total_hits = max(
            int((entry.get("feedback_loop") or {}).get("total_hits") or 0)
            for entry in entries
        )
        if total_hits > 0:
            continue

        feedback_times = [
            ts
            for ts in (
                _parse_ts((entry.get("feedback_loop") or {}).get("last_feedback_at"))
                for entry in entries
            )
            if ts is not None
        ]
        reference = max(feedback_times) if feedback_times else _parse_ts(latest.get("created_at"))
        if reference is None:
            continue

        idle_days = max(0, (now - reference).days)
        if idle_days < threshold_days:
            continue

        stagnant_topics.append({
            "topic_id": topic_id,
            "idle_days": idle_days,
            "idle_rounds": idle_days // 7,
            "total_entries": len(entries),
            "latest_diff_judgement": latest.get("diff_judgement", ""),
            "latest_digestion_tier": latest.get("digestion_tier", ""),
            "latest_feedback_hits": total_hits,
            "latest_created_at": latest.get("created_at", ""),
            "marked_stagnant_at": _utc_now(),
        })

    return {
        "status": "done",
        "total_topics_scanned": len(by_topic),
        "stagnant_count": len(stagnant_topics),
        "stagnant_topics": stagnant_topics,
    }


def _archive_stagnant(stagnant_topics: list[dict[str, Any]]) -> int:
    """将停滞 topic 归档到 dead_ends/ 目录"""
    DEAD_ENDS_DIR.mkdir(parents=True, exist_ok=True)
    archived = 0

    for topic in stagnant_topics:
        topic_id = topic["topic_id"]
        safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in topic_id)[:80]
        # 从 chain_decisions 复制最新条目
        for f in sorted(DECISION_DIR.glob("*.json"), reverse=True):
            try:
                existing = json.loads(f.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if existing.get("topic_id") == topic_id:
                dead_file = DEAD_ENDS_DIR / f"{safe_id}.json"
                existing["stagnant_at"] = _utc_now()
                existing["stagnation_reason"] = f"feedback_loop.total_hits == 0 for {topic['idle_days']} idle days"
                dead_file.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
                archived += 1
                break

    return archived


def cmd_detect_stagnation(args: argparse.Namespace) -> int:
    result = _detect_stagnant_topics(max_idle_rounds=args.max_idle_rounds)

    if args.archive and result.get("stagnant_topics"):
        archived = _archive_stagnant(result["stagnant_topics"])
        result["archived_to_dead_ends"] = archived

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE 自学习执行链路解析器")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_i = sub.add_parser("inspect", help="查看自学习执行链路注册")
    p_i.add_argument("--json", action="store_true")
    p_i.set_defaults(func=cmd_inspect)

    p_d = sub.add_parser("decide", help="判断 topic 是否进入写轮眼洞察子链")
    p_d.add_argument("--topic-id", required=True)
    p_d.add_argument("--diff-judgement", required=True, choices=sorted(DIFF_JUDGEMENTS))
    p_d.add_argument("--digestion-tier", required=True, choices=sorted(DIGESTION_TIERS))
    p_d.add_argument("--source-heat", default="low", choices=sorted(SOURCE_HEAT))
    p_d.add_argument("--failure-retro", action="store_true")
    p_d.add_argument("--repeated-pitfall", action="store_true")
    p_d.add_argument("--evidence-ref", action="append", default=[])
    p_d.add_argument("--write-artifact", action="store_true")
    p_d.add_argument("--json", action="store_true")
    p_d.set_defaults(func=cmd_decide)

    p_fb = sub.add_parser("feedback", help="从 think_tool usage 更新 chain_decision 证据效用")
    p_fb.add_argument("--days", type=int, default=7, help="回溯天数")
    p_fb.set_defaults(func=cmd_feedback)

    p_ds = sub.add_parser("detect-stagnation", help="检测停滞 topic（对标 AutoScientists stagnation detection）")
    p_ds.add_argument("--max-idle-rounds", type=int, default=3, help="连续空闲轮次阈值（默认3）")
    p_ds.add_argument("--archive", action="store_true", help="归档停滞 topic 到 dead_ends/")
    p_ds.set_defaults(func=cmd_detect_stagnation)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
