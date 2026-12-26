"""思考框架星图 · 程序化埋点 return 钩子

设计锚: docs/platform/SIQQIS_THINKING_FRAMEWORK_ORRERY_DESIGN.md
SOP 锚: docs/sop/THINKING_FRAMEWORK_PROGRAMMATIC_WIRING_SOP.md
规则锚: .cursor/rules/thinking-framework-index.mdc

─────────────────────────────────────────────────────────────────
问题
─────────────────────────────────────────────────────────────────
星图有 8 个节点 + 极简索引 + CLI + UI 联想脉搏卡片，但没有任何
程序化接线把 agent 调用链路的"实际切法"反写成 usage.jsonl 的埋点。
于是 Siqqis UI 永远显示 "联想安静 · 24h 未被调用"。

─────────────────────────────────────────────────────────────────
做什么
─────────────────────────────────────────────────────────────────
每次 agent return 时：
  1) 从 ctx 抽 return_text（trace.summary / trace.conclusion / trace.goal）
  2) 用关键词映射表扫 return_text，命中则视为"本轮实际用过这个切法"
  3) append 一条 {node_id, outcome=hit, by=<agent_id>, problem=<task_context前 80 字>}
     到 data/thinking_framework/usage.jsonl
  4) 同 trace_id × node_id 30 分钟内去重（防重复埋点污染数据）
  5) 单 return 最多写 2 条（对齐 .cursor/rules/thinking-framework-index.mdc §F5
     "单次思考≤2节点 | 超过=表演"铁律）

─────────────────────────────────────────────────────────────────
非侵入承诺
─────────────────────────────────────────────────────────────────
- 非 blocking（走 deferred 子进程）
- 任意异常 silent catch · 不影响 return
- 关键词表里所有 8 个节点键都是节点 YAML 定义的稳定 id
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger("hooks.framework_usage")

_BASE = Path(__file__).resolve().parent.parent.parent
USAGE_FILE = _BASE / "data" / "thinking_framework" / "usage.jsonl"
NODES_DIR = _BASE / "data" / "thinking_framework" / "nodes"


_KEYWORD_MAP: dict[str, tuple[str, ...]] = {
    "seven_eleven_partition": (
        "711 分块",
        "711分块",
        "seven_eleven",
        "≤7项",
        "≤7 项",
        "≤11行",
        "≤11 行",
        "分块7",
        "分成 7",
        "分 7 块",
        "不超过 7",
    ),
    "onion_peel_index": (
        "剥洋葱",
        "onion_peel",
        "外层关键词",
        "极简索引",
        "外层 label",
        "按需展开",
        "先剥一层",
        "只剥",
    ),
    "funnel_slicing": (
        "漏斗切片",
        "漏斗切",
        "funnel_slicing",
        "漏斗切法",
        "9 链切",
        "链逐段",
        "逐段定位",
        "切成 N 段",
    ),
    "gate_diagnosis": (
        "门禁诊断",
        "gate_diagnosis",
        "红灯先读",
        "读门禁定义",
        "门禁报警",
        "pre-commit 红灯",
    ),
    "projection": (
        "投影法",
        "projection 切法",
        "映射到熟悉 B",
        "A 投射 B",
        "陌生 A→熟悉 B",
        "口径映射",
        "指标口径",
    ),
    "paradigm_transfer": (
        "范式迁移",
        "paradigm_transfer",
        "成熟范式搬",
        "别领域的范式",
        "搬过来适配",
    ),
    "first_principles": (
        "第一性原理",
        "first_principles",
        "拆到原子",
        "不可再拆",
        "从原子重建",
        "回到原子假设",
    ),
    "inversion": (
        "反演法",
        "反演切",
        "inversion",
        "不想怎么成功",
        "想怎么必失败",
        "禁掉失败动作",
        "反向测试",
        "反面推",
    ),
    "evidence_ceiling": (
        "证据天花板",
        "evidence ceiling",
        "证据档位",
        "证据不足",
        "超证据野心",
        "降级为假设",
    ),
    "industry_benchmark": (
        "行业对标",
        "最佳实践",
        "benchmark",
        "可比维度",
        "对标校准",
    ),
    "graph_modeling": (
        "图谱建模",
        "node edge",
        "node/edge/event/view",
        "知识图谱建模",
        "graph modeling",
        "suggested/adopted/resolved",
        "三口径",
    ),
    "reflex_arc_design": (
        "反射弧",
        "触点接线",
        "开工路由收尾",
        "reflex arc",
        "焊入流程",
    ),
    "pulse_break_diagnosis": (
        "断脉诊断",
        "调用少",
        "低调用",
        "没触发还是没留痕",
        "pulse break",
        "没链上",
        "未链上",
        "没什么调用",
        "联想脉搏",
        "思考框架星图",
    ),
    "state_contract_mapping": (
        "状态契约",
        "writer reader",
        "迁移兼容",
        "state contract",
        "读写契约",
    ),
    "blast_radius_mapping": (
        "爆炸半径",
        "影响面",
        "回滚触发",
        "blast radius",
        "cap-impact",
    ),
    "adoption_friction_cut": (
        "采纳摩擦",
        "采纳率低",
        "漏斗阻力",
        "adoption friction",
        "建议采纳命中",
        "用不上",
        "忘了采纳",
        "没人采纳",
        "11 节点 0 调用",
        "0 调用",
    ),
    "biomimetic_iterative_thinking": (
        "仿生迭代思维",
        "仿生思维",
        "迭代思维",
        "中心思想",
        "开题边界",
        "大纲",
        "草稿",
        "成稿",
        "early stop",
        "停止条件",
        "最佳迭代次数",
        "过拟合",
        "回退上一版",
    ),
    "karpathy_coding_discipline": (
        "karpathy",
        "Karpathy",
        "Karpathy 编码纪律",
        "think before coding",
        "simplicity first",
        "surgical changes",
        "goal-driven",
        "简单优先",
        "外科手术",
        "外科式改动",
        "先想清楚",
        "目标驱动验证",
        "目标验证",
    ),
}

_MAX_NODES_PER_RETURN = 2
_DEDUP_WINDOW_MIN = 30
_SUGGESTION_LINK_WINDOW_MIN = 24 * 60


def _now_utc_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _load_valid_node_ids() -> set[str]:
    if not NODES_DIR.exists():
        return set(_KEYWORD_MAP.keys())
    out: set[str] = set()
    try:
        for f in NODES_DIR.glob("*.yaml"):
            out.add(f.stem)
    except OSError:
        return set(_KEYWORD_MAP.keys())
    return out or set(_KEYWORD_MAP.keys())


def _extract_return_text(ctx: dict[str, Any]) -> str:
    trace = ctx.get("trace") or {}
    parts: list[str] = []
    for key in ("summary", "conclusion", "goal", "evidence", "notes"):
        v = trace.get(key) if isinstance(trace, dict) else None
        if isinstance(v, str) and v.strip():
            parts.append(v)
        elif isinstance(v, list):
            parts.extend(str(x) for x in v if x)

    state = ctx.get("state") or {}
    if isinstance(state, dict):
        tc = state.get("task_context")
        if isinstance(tc, str) and tc.strip():
            parts.append(tc)
    return " \n ".join(parts)[:8000]


def _extract_problem(ctx: dict[str, Any]) -> str:
    state = ctx.get("state") or {}
    if isinstance(state, dict):
        tc = state.get("task_context")
        if isinstance(tc, str) and tc.strip():
            return tc.strip()[:80]
    trace = ctx.get("trace") or {}
    if isinstance(trace, dict):
        goal = trace.get("goal")
        if isinstance(goal, str) and goal.strip():
            return goal.strip()[:80]
    return ""


def _read_recent_entries(minutes: int) -> list[dict[str, Any]]:
    if not USAGE_FILE.exists():
        return []
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(minutes=minutes)
    out: list[dict[str, Any]] = []
    try:
        for line in USAGE_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts = str(entry.get("ts", ""))
            try:
                dt = _dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except ValueError:
                continue
            if dt >= cutoff:
                out.append(entry)
    except OSError:
        return []
    return out


def _detect_nodes(text: str, valid_ids: set[str]) -> list[tuple[str, str]]:
    if not text:
        return []
    blob = text.lower()
    hits: list[tuple[str, str, int]] = []
    for node_id, kws in _KEYWORD_MAP.items():
        if node_id not in valid_ids:
            continue
        for kw in kws:
            idx = blob.find(kw.lower())
            if idx >= 0:
                hits.append((node_id, kw, idx))
                break
    hits.sort(key=lambda h: h[2])
    seen: set[str] = set()
    ordered: list[tuple[str, str]] = []
    for nid, kw, _ in hits:
        if nid in seen:
            continue
        seen.add(nid)
        ordered.append((nid, kw))
        if len(ordered) >= _MAX_NODES_PER_RETURN:
            break
    return ordered


def _iter_text_values(value: Any) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _extract_explicit_nodes(ctx: dict[str, Any], valid_ids: set[str]) -> tuple[list[str], str, str]:
    containers = [ctx]
    for key in ("trace", "state"):
        val = ctx.get(key)
        if isinstance(val, dict):
            containers.append(val)

    nodes: list[str] = []
    adoption_token = ""
    lifecycle_event = ""
    for container in containers:
        for key in ("framework_tag", "framework_tags", "framework_node", "framework_nodes"):
            for raw in _iter_text_values(container.get(key)):
                for part in raw.replace(";", ",").split(","):
                    nid = part.strip()
                    if nid in valid_ids and nid not in nodes:
                        nodes.append(nid)
        if not adoption_token:
            adoption_token = str(
                container.get("framework_adoption_token") or container.get("adoption_token") or ""
            ).strip()
        if not lifecycle_event:
            lifecycle_event = str(container.get("framework_lifecycle_event") or "").strip().lower()
    return nodes[:_MAX_NODES_PER_RETURN], adoption_token, lifecycle_event


def _find_recent_suggestion(
    node_id: str,
    trace_id: str,
    adoption_token: str,
    problem_key: str = "",
) -> dict[str, Any] | None:
    try:
        from scripts.thinking.thinking_framework_pulse import normalize_problem_key
    except ImportError:

        def normalize_problem_key(value: str) -> str:
            return " ".join(str(value or "").strip().lower().split())[:512]

    target_problem_key = normalize_problem_key(problem_key)
    for entry in reversed(_read_recent_entries(_SUGGESTION_LINK_WINDOW_MIN)):
        if str(entry.get("outcome", "")).lower() != "suggested":
            continue
        if node_id and str(entry.get("node_id", "")) != node_id:
            continue
        if adoption_token and str(entry.get("adoption_token", "")) == adoption_token:
            return entry
        if trace_id and str(entry.get("trace_id", "")) == trace_id:
            return entry
        if target_problem_key and normalize_problem_key(str(entry.get("problem", ""))) == target_problem_key:
            return entry
    return None


def _return_outcome(ctx: dict[str, Any], explicit_event: str) -> str:
    if explicit_event in {"hit", "partial", "miss"}:
        return explicit_event
    trace = ctx.get("trace") or {}
    if isinstance(trace, dict):
        val = str(trace.get("framework_outcome") or "").strip().lower()
        if val in {"hit", "partial", "miss"}:
            return val
    status = str(ctx.get("status") or "").strip().lower()
    if status in {"failed", "error", "fail"}:
        return "miss"
    if status in {"partial", "needs_review"}:
        return "partial"
    return "hit"


def _append_entry(entry: dict[str, Any]) -> None:
    USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(USAGE_FILE, "a", encoding="utf-8") as fp:
        fp.write(json.dumps(entry, ensure_ascii=False) + "\n")


def framework_usage_hook(ctx: dict[str, Any]) -> dict[str, Any] | None:
    """Return 钩子：优先显式 token/tag，其次关键词，写完整生命周期。"""
    try:
        if os.environ.get("SIQQIS_FRAMEWORK_USAGE_HOOK", "on").lower() in ("off", "0", "false", "no"):
            return None

        valid_ids = _load_valid_node_ids()
        trace_id = str(ctx.get("trace_id") or ctx.get("activation_id") or "unknown")
        explicit_nodes, explicit_token, explicit_event = _extract_explicit_nodes(ctx, valid_ids)
        text = _extract_return_text(ctx)
        detected = [(nid, "explicit_tag") for nid in explicit_nodes]
        if not detected and text:
            detected = _detect_nodes(text, valid_ids)
        if not detected:
            return None

        agent_id = str(ctx.get("agent_id") or "kal")
        problem = _extract_problem(ctx)
        result_outcome = _return_outcome(ctx, explicit_event)

        from scripts.thinking.thinking_framework_pulse import (
            make_adoption_token,
            normalize_problem_key,
            record_lifecycle_event,
        )

        written: list[str] = []
        lifecycle_events: list[dict[str, Any]] = []
        adoption_tokens: dict[str, str] = {}
        for node_id, kw in detected:
            problem_key = normalize_problem_key(problem)
            suggested = _find_recent_suggestion(node_id, trace_id, explicit_token, problem_key)
            adoption_token = (
                explicit_token
                or str((suggested or {}).get("adoption_token") or "")
                or make_adoption_token(node_id, problem_key)
            )
            adoption_tokens[node_id] = adoption_token

            if explicit_event == "skipped":
                res = record_lifecycle_event(
                    node_id,
                    "skipped",
                    problem=problem,
                    by=agent_id,
                    source="return_hook",
                    trace_id=trace_id,
                    adoption_token=adoption_token,
                    note=f"trace={trace_id[:8]} | kw={kw} | via=framework_usage_hook",
                    dedup_minutes=_SUGGESTION_LINK_WINDOW_MIN,
                )
                lifecycle_events.append({"node_id": node_id, "outcome": "skipped", **res})
                if res.get("recorded"):
                    written.append(node_id)
                continue

            adopted = record_lifecycle_event(
                node_id,
                "adopted",
                problem=problem,
                by=agent_id,
                source="return_hook",
                trace_id=trace_id,
                adoption_token=adoption_token,
                note=f"trace={trace_id[:8]} | kw={kw} | via=framework_usage_hook",
                dedup_minutes=_SUGGESTION_LINK_WINDOW_MIN,
            )
            lifecycle_events.append({"node_id": node_id, "outcome": "adopted", **adopted})
            result = record_lifecycle_event(
                node_id,
                result_outcome,
                problem=problem,
                by=agent_id,
                source="return_hook",
                trace_id=trace_id,
                adoption_token=adoption_token,
                note=f"trace={trace_id[:8]} | kw={kw} | via=framework_usage_hook",
                dedup_minutes=_SUGGESTION_LINK_WINDOW_MIN,
            )
            lifecycle_events.append({"node_id": node_id, "outcome": result_outcome, **result})
            try:
                recorded = bool(adopted.get("recorded")) or bool(result.get("recorded"))
                if not recorded:
                    continue
                written.append(node_id)
            except OSError as e:
                logger.debug("framework_usage_hook append failed: %s", e)

        if not written:
            return {"framework_usage": "dedup_skipped", "detected": [n for n, _ in detected]}
        return {
            "framework_usage": "recorded",
            "nodes": written,
            "count": len(written),
            "framework_tag": written[0],
            "framework_lifecycle_event": result_outcome if explicit_event != "skipped" else "skipped",
            "framework_adoption_token": adoption_tokens.get(written[0], ""),
            "lifecycle_events": lifecycle_events,
        }
    except Exception as e:
        logger.debug("framework_usage_hook error: %s", e)
        return None
