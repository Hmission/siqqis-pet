#!/usr/bin/env python3
"""
kg_preflight.py — Agent 任务前自动 KG 推断 (L5 执行链升级)

agent 在任何代码搜索之前调用此脚本:
  python scripts/search/kg_preflight.py "修改 review_endpoints.py 的 include_router"
  python scripts/search/kg_preflight.py --strategy "重构用户认证模块"     # 仅策略
  python scripts/search/kg_preflight.py --file agent_router.py --json    # JSON

输出:
  nodes:   匹配到的 KG 节点 [{id, type, path}]
  impact:  影响分析 {root, total_affected, direct_count, indirect_count}
  strategy: kg_sufficient | kg_partial | fallback_grep | fallback_glob
  grep_suggestion:  如果 KG 不足，建议的 grep 命令
  confidence: 0.0-1.0

协议:
  骨架优先 (0.01s) → lite → full 自动升阶
  KG 不可用 → 返回 grep 策略，不崩溃
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# ── 793 治理面导入（L5 升级时被移除，现恢复） ──
from scripts.search.kg_engine import (
    candidate_edge_shape_check,
    edge_annotation,
    living_711_ontology_contract,
    living_context_recommendation,
    load_graph_snapshot,
    raw_twin_shape_check,
    relation_ontology_contract,
    relation_profile,
    semantic_coverage_audit,
    shape_check,
)
from scripts.search.kg_confidence import (
    CANDIDATE_ONLY,
    COVERAGE_POLICY_MIN,
    MISSING,
    confidence_profile,
    core_edge_audit,
)
from scripts.search.kg_repair_event_stream import build_repair_event_stream
from scripts.search.kg_repair_event_stream import load_events as load_repair_events
from scripts.search.kg_repair_executor import build_repair_execution_plan
from scripts.search.kg_repair_self_programming import build_self_programming_proposals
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

POLICY_PATH = _PROJECT_ROOT / "config" / "governance_policy.json"
DEFAULT_POLICY = {
    "enabled": True,
    "mode": "hard",
    "command": "python scripts/search/kg_preflight.py --json",
    "ci_workflow": ".github/workflows/nine-chain-governance-smoke.yml",
    "blocks": ["confirm", "train", "publish", "activate", "merge"],
}


class PreflightResult:
    """KG 预检结果。"""
    __slots__ = ("nodes", "impact", "strategy", "grep_suggestion", "confidence", "tier_used")

    def __init__(self):
        self.nodes: List[Dict] = []
        self.impact: Optional[Dict] = None
        self.strategy: str = "fallback_grep"
        self.grep_suggestion: str = ""
        self.confidence: float = 0.0
        self.tier_used: str = "none"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodes": self.nodes,
            "impact": self.impact,
            "strategy": self.strategy,
            "grep_suggestion": self.grep_suggestion,
            "confidence": self.confidence,
            "tier_used": self.tier_used,
        }


def run_preflight(graph: Dict[str, Any] = None) -> Dict[str, Any]:
    """KG 图结构可信形状校验（battle_perception_card 使用）。
    
    输入 graph dict → 输出 {"ok": True/False, "blockers": ["问题1", ...]}。
    graph 为 None 时视为未加载，返回 ok=True（空图不算阻断）。
    """
    if graph is None:
        return {"ok": True, "blockers": ["no_graph_loaded"]}

    blockers: List[str] = []

    if not isinstance(graph, dict):
        return {"ok": False, "blockers": ["graph_is_not_dict"]}

    nodes = graph.get("nodes")
    edges = graph.get("edges")

    if not isinstance(nodes, list) or len(nodes) == 0:
        blockers.append("nodes_empty_or_missing")
    elif len(nodes) < 10:
        blockers.append(f"node_count_low:{len(nodes)}")

    if not isinstance(edges, list) or len(edges) == 0:
        blockers.append("edges_empty_or_missing")

    if nodes and isinstance(nodes, list):
        # 检查节点是否有 id 字段
        nodes_without_id = sum(1 for n in nodes[:100] if not isinstance(n, dict) or "id" not in n)
        if nodes_without_id > 0:
            blockers.append(f"nodes_missing_id:{nodes_without_id}/{min(len(nodes), 100)}")

        # 检查节点类型
        types = set()
        for n in nodes[:500]:
            if isinstance(n, dict) and n.get("type"):
                types.add(n["type"])
        if not types:
            blockers.append("no_node_types")

        # 收集有效 node_id
        node_ids = set()
        for n in nodes:
            if isinstance(n, dict) and n.get("id"):
                node_ids.add(n["id"])

        # 检查边的有效性
        if edges and isinstance(edges, list) and node_ids:
            edge_count = len(edges)
            orphan_edges = 0
            for e in edges[:200]:
                if not isinstance(e, dict):
                    continue
                src = e.get("source") or e.get("from") or e.get("src")
                tgt = e.get("target") or e.get("to") or e.get("dst")
                if src and src not in node_ids:
                    orphan_edges += 1
                elif tgt and tgt not in node_ids:
                    orphan_edges += 1
            if orphan_edges > edge_count * 0.3 and edge_count > 10:
                blockers.append(f"high_orphan_edge_ratio:{orphan_edges}/{min(edge_count, 200)}")

    return {"ok": len(blockers) == 0, "blockers": blockers}


# ═══════════════════════════════════════════════════════════════════
#  ADR-0250: 语料健康阈值检测 (corpus_health)
# ═══════════════════════════════════════════════════════════════════

_HEALTH_CONFIDENCE_WARN_RATIO = 0.25   # AMBIGUOUS 边占比 > 25% → warning
_HEALTH_CONFIDENCE_CRIT_RATIO = 0.50   # AMBIGUOUS 边占比 > 50% → critical
_HEALTH_ORPHAN_WARN_RATIO = 0.15       # 孤立节点占比 > 15% → warning
_HEALTH_ORPHAN_CRIT_RATIO = 0.30       # 孤立节点占比 > 30% → critical
_HEALTH_MIN_NODE_TYPES = 4             # 最少节点类型数
_HEALTH_MIN_EDGE_RELATIONS = 6         # 最少边关系类型数


def corpus_health(
    graph: Dict[str, Any],
    *,
    confidence_warn_ratio: float = _HEALTH_CONFIDENCE_WARN_RATIO,
    confidence_crit_ratio: float = _HEALTH_CONFIDENCE_CRIT_RATIO,
    orphan_warn_ratio: float = _HEALTH_ORPHAN_WARN_RATIO,
    orphan_crit_ratio: float = _HEALTH_ORPHAN_CRIT_RATIO,
) -> Dict[str, Any]:
    """ADR-0250: 语料健康阈值检测。

    检测知识图谱语料的健康状况，包括:
      - 边信心等级分布 (EXTRACTED/INFERRED/AMBIGUOUS)
      - 节点类型覆盖率
      - 边关系类型覆盖率
      - 孤立节点比例
      - 整体健康评分 (0-100)

    Returns:
        {
            "healthy": bool,
            "health_score": float (0-100),
            "flags": [{"level": "warning|critical", "reason": str}],
            "confidence_distribution": {"EXTRACTED": N, "INFERRED": N, "AMBIGUOUS": N},
            "core_edges": {...},  # W6c：六座 canonical 跨链桥的存在性/可引用性
            "node_type_counts": {...},
            "edge_relation_counts": {...},
            "orphan_ratio": float,
            "recommendations": [str],
        }
    """
    if not graph or not isinstance(graph, dict):
        return {"healthy": False, "health_score": 0, "flags": [{"level": "critical", "reason": "graph not loaded"}]}

    nodes = graph.get("nodes", []) if isinstance(graph.get("nodes"), list) else []
    edges = graph.get("edges", []) if isinstance(graph.get("edges"), list) else []
    flags: List[Dict[str, str]] = []
    score = 100.0

    # ── 1. 边信心等级分布（口径真源：scripts/search/kg_confidence.py）──
    # 查询面（hotspots / 跨模块耦合）与本函数共用同一份实现，避免出现第二个阈值真源。
    profile = confidence_profile(
        edges,
        coverage_min=COVERAGE_POLICY_MIN,
        ambiguous_warn_ratio=confidence_warn_ratio,
    )
    conf_dist: Dict[str, int] = dict(profile["distribution"])
    ambiguous_ratio = float(profile["ambiguous_ratio"])

    # ── 1b. 核心边：六座 canonical 跨链桥（W6c）──
    # 桥名/端点真源 = starmap 基因组 CANONICAL_UI_BRIDGE_FOCUS；KG 里查不到就报 missing，
    # 不合成、不补写置信度。核心边不完整 → 整体 candidate_only（缺数据不发绿）。
    core_edges = core_edge_audit(
        edges,
        coverage_min=COVERAGE_POLICY_MIN,
        ambiguous_warn_ratio=confidence_warn_ratio,
    )

    total_with_conf = conf_dist["EXTRACTED"] + conf_dist["INFERRED"] + conf_dist["AMBIGUOUS"]
    if total_with_conf > 0:
        if ambiguous_ratio >= confidence_crit_ratio:
            flags.append({"level": "critical",
                          "reason": f"AMBIGUOUS edges {ambiguous_ratio:.1%} >= {confidence_crit_ratio:.0%}"})
            score -= 30
        elif ambiguous_ratio >= confidence_warn_ratio:
            flags.append({"level": "warning",
                          "reason": f"AMBIGUOUS edges {ambiguous_ratio:.1%} >= {confidence_warn_ratio:.0%}"})
            score -= 15

    if conf_dist["UNKNOWN"] > len(edges) * 0.5 and len(edges) > 10:
        flags.append({"level": "warning", "reason": f"{conf_dist['UNKNOWN']} edges missing confidence_level (pre-ADR-0250 data)"})
        score -= 10

    # ── 2. 节点类型覆盖率 ──
    type_counts: Dict[str, int] = {}
    for n in nodes:
        if isinstance(n, dict):
            ntype = str(n.get("type", "unknown"))
            type_counts[ntype] = type_counts.get(ntype, 0) + 1

    if len(type_counts) < _HEALTH_MIN_NODE_TYPES:
        flags.append({"level": "warning",
                      "reason": f"Only {len(type_counts)} node types (min {_HEALTH_MIN_NODE_TYPES})"})
        score -= 10

    # ── 3. 边关系类型覆盖率 ──
    rel_counts: Dict[str, int] = {}
    for e in edges:
        rel = str(e.get("relation", e.get("type", "unknown")))
        rel_counts[rel] = rel_counts.get(rel, 0) + 1

    if len(rel_counts) < _HEALTH_MIN_EDGE_RELATIONS:
        flags.append({"level": "warning",
                      "reason": f"Only {len(rel_counts)} edge relations (min {_HEALTH_MIN_EDGE_RELATIONS})"})
        score -= 10

    # ── 4. 孤立节点检测 ──
    if nodes and edges:
        connected_ids: Set[str] = set()
        for e in edges:
            src = str(e.get("source", ""))
            tgt = str(e.get("target", ""))
            if src:
                connected_ids.add(src)
            if tgt:
                connected_ids.add(tgt)

        all_ids = {str(n.get("id", "")) for n in nodes if isinstance(n, dict) and n.get("id")}
        orphan_count = len(all_ids - connected_ids)
        orphan_ratio = orphan_count / len(all_ids) if all_ids else 0

        if orphan_ratio >= orphan_crit_ratio:
            flags.append({"level": "critical",
                          "reason": f"Orphan nodes {orphan_ratio:.1%} >= {orphan_crit_ratio:.0%}"})
            score -= 25
        elif orphan_ratio >= orphan_warn_ratio:
            flags.append({"level": "warning",
                          "reason": f"Orphan nodes {orphan_ratio:.1%} >= {orphan_warn_ratio:.0%}"})
            score -= 10
    else:
        orphan_ratio = 0.0

    # ── 5. 推荐 ──
    recommendations: List[str] = []
    for f in flags:
        if "AMBIGUOUS" in f.get("reason", ""):
            recommendations.append("运行 kg_evo 对 AMBIGUOUS 边进行信心驱动演化升级")
        if "orphan" in f.get("reason", "").lower():
            recommendations.append("运行 orphan_cleanup 清理孤立节点或补充连接")
        if "node types" in f.get("reason", ""):
            recommendations.append("运行 build_all_indexes 扩充节点类型覆盖")
        if "edge relations" in f.get("reason", ""):
            recommendations.append("运行 kg_topology 补全边关系类型")
    if not recommendations and score >= 90:
        recommendations.append("语料健康，无需立即处理")

    # ADR-0406 R3：置信覆盖不足时显式降级为"只做候选发现，不作判据"。
    # 不补写置信度（防把推断写成事实），只把限制变成机器可读的一等字段。
    # 口径唯一实现 = scripts/search/kg_confidence.py（查询面同源）。
    confidence_coverage = float(profile["coverage"])
    usage_policy = str(profile["usage_policy"])
    usage_reason = str(profile["reason"])
    if usage_policy == CANDIDATE_ONLY:
        recommendations.insert(0, "KG 用法：只做候选发现，不作判据（" + usage_reason + "）")
    elif usage_policy == "unknown":
        recommendations.insert(0, "KG 用法：无法判定置信（" + usage_reason + "）")

    # W6c：核心边缺失要说人话——缺的是哪几座桥、别去"补造"。
    if core_edges["missing_pairs"]:
        recommendations.insert(
            0,
            "KG 核心边："
            + f"{core_edges['missing_pairs']}/{core_edges['total_pairs']} 座 canonical 桥在图中缺失"
            + "（不合成、不补写；先有节点再接边）",
        )

    return {
        "healthy": score >= 80,
        "health_score": round(max(0, score), 1),
        "usage_policy": usage_policy,
        "usage_policy_reason": usage_reason,
        "confidence_coverage": round(confidence_coverage, 4),
        # W5b：整图之外再给"按关系"的同口径分解——哪类边不可引要能指出来，
        # 否则 candidate_only 只是一句无法执行的告示。
        "confidence_by_relation": profile["by_relation"],
        "confidence_policy": profile["policy"],
        # W6c：六座 canonical 跨链桥（核心边）的存在性/可引用性/缺失清单。
        "core_edges": core_edges,
        "flags": flags,
        "confidence_distribution": conf_dist,
        "node_type_counts": dict(sorted(type_counts.items(), key=lambda x: -x[1])),
        "edge_relation_counts": dict(sorted(rel_counts.items(), key=lambda x: -x[1])[:30]),
        "orphan_ratio": round(orphan_ratio, 4),
        "total_nodes": len(nodes),
        "total_edges": len(edges),
        "recommendations": recommendations,
        "thresholds": {
            "confidence_warn_ratio": confidence_warn_ratio,
            "confidence_crit_ratio": confidence_crit_ratio,
            "orphan_warn_ratio": orphan_warn_ratio,
            "orphan_crit_ratio": orphan_crit_ratio,
        },
    }


def _parse_task(task: str) -> Dict[str, List[str]]:
    """从任务描述中提取文件、关键词、模块名。"""
    result: Dict[str, List[str]] = {"files": [], "keywords": [], "modules": []}

    file_matches = re.findall(
        r"[\w/\\-]+\.(?:py|tsx?|jsx?|css|html|json|yaml|yml|md|txt|toml|cfg|ini)",
        task,
    )
    result["files"] = [Path(f).name for f in file_matches]

    if not result["files"]:
        id_matches = re.findall(r"\b([a-z_]{4,}[a-z])\b", task)
        stopwords = {"with", "from", "this", "that", "when", "then", "than", "into", "over", "after", "your", "have", "some", "what", "they", "will"}
        result["keywords"] = [w for w in id_matches if w not in stopwords]

    module_matches = re.findall(
        r"(?:scripts|services|api|utils|models|database|core|config)/([\w/]+)",
        task,
    )
    result["modules"] = list(module_matches)

    return result


def _try_tier(tier: str) -> Optional[Any]:
    """尝试以指定 tier 加载 KG 引擎。"""
    try:
        from scripts.search.knowledge_graph_query import GraphEngine, load_graph

        data = load_graph(tier=tier)
        if data and data.get("nodes"):
            return GraphEngine(data)
    except Exception:
        pass
    return None


def preflight(task: str) -> PreflightResult:
    """Agent 任务预检：输入任务描述 -> 输出 KG 推断 + 搜索策略。

    这是 agent 应该优先调用的入口。自动升阶 skeleton -> lite -> full。
    """
    result = PreflightResult()
    parsed = _parse_task(task)

    keywords = parsed["files"] + parsed["keywords"][:3]
    if not keywords:
        words = task.split()
        keywords = [w.strip("'\".,;:!?()[]{}") for w in words[:5] if len(w.strip("'\".,;:!?()[]{}")) > 2]

    if not keywords:
        result.strategy = "fallback_glob"
        result.grep_suggestion = "grep -rn --include='*.py' '' . | head -20"
        result.confidence = 0.0
        return result

    # ── Tier 1: skeleton ──
    engine = _try_tier("skeleton")
    tier = "skeleton"
    if engine:
        for kw in keywords:
            matches = engine.find_node(kw)
            if matches:
                for nid in matches[:5]:
                    summary = engine._node_summary(nid, compact=True)
                    result.nodes.append(summary)
        if result.nodes:
            result.strategy = "kg_partial"
            result.confidence = 0.5
            result.tier_used = "skeleton"
            result.grep_suggestion = (
                "knowledge_graph_query.py --impact " + keywords[0] + " --tier full"
            )

    # ── Tier 2: lite ──
    lite_path = _PROJECT_ROOT / "data" / "kg_lite.json"
    if not result.nodes and lite_path.exists():
        engine = _try_tier("lite")
        tier = "lite"
        if engine:
            for kw in keywords:
                matches = engine.find_node(kw)
                if matches:
                    for nid in matches[:5]:
                        summary = engine._node_summary(nid, compact=True)
                        result.nodes.append(summary)
            if result.nodes:
                result.strategy = "kg_partial"
                result.confidence = 0.7
                result.tier_used = "lite"

    # ── Tier 3: full ──
    if not result.nodes:
        engine = _try_tier("full")
        tier = "full"
        if engine:
            for kw in keywords:
                matches = engine.find_node(kw)
                if matches:
                    code_nodes = [n for n in matches if n.startswith("code_")]
                    sym_nodes = [n for n in matches if n.startswith("sym_")]
                    preferred = code_nodes[:5] or sym_nodes[:5] or matches[:5]
                    for nid in preferred:
                        summary = engine._node_summary(nid, compact=True)
                        result.nodes.append(summary)
                    if code_nodes and not result.impact:
                        try:
                            raw = engine.impact_analysis(code_nodes[0])
                            result.impact = {
                                "root": raw.get("root", ""),
                                "total_affected": raw.get("total_affected", 0),
                                "direct_count": len(raw.get("direct_impact", [])),
                                "indirect_count": len(raw.get("indirect_impact", [])),
                            }
                        except Exception:
                            pass
                    break

    # ── 策略判定 ──
    if result.nodes and result.impact and result.impact.get("total_affected", 0) > 0:
        result.strategy = "kg_sufficient"
        result.confidence = min(0.9, 0.7 + len(result.nodes) * 0.05)
        result.tier_used = tier
        result.grep_suggestion = ""
    elif result.nodes:
        result.strategy = "kg_partial"
        result.confidence = 0.4 + len(result.nodes) * 0.1
        result.tier_used = tier
        paths = [n.get("path", "") for n in result.nodes if n.get("path")]
        if paths:
            result.grep_suggestion = "grep -n " + keywords[0] + " " + " ".join(paths[:3])
    else:
        result.strategy = "fallback_grep"
        result.confidence = 0.0
        result.tier_used = tier
        kw = keywords[0]
        result.grep_suggestion = "grep -rn --include='*.py' " + kw + " . | head -20"

    return result


# ═══════════════════════════════════════════════════════════════════
#  Phase 4: 洋葱推理升级 — preflight 不轻言放弃
# ═══════════════════════════════════════════════════════════════════

_SEMANTIC_EXPANSIONS = {
    "auth": ["authentication", "login", "session", "token", "permission", "oauth"],
    "kg": ["knowledge_graph", "graph", "preflight", "query"],
    "agent": ["router", "gate", "route", "specialist", "task"],
    "storage": ["database", "postgres", "json", "load", "save", "cache"],
    "api": ["endpoint", "router", "fastapi", "request", "response", "handler"],
    "test": ["pytest", "unittest", "verify", "assert", "mock"],
    "config": ["settings", "env", "environment", "yaml", "toml"],
    "build": ["compile", "index", "generate", "webpack", "vite", "npm"],
    "canvas": ["node", "edge", "graph", "workflow", "pipeline"],
    "review": ["audit", "qc", "quality", "check", "inspect"],
}


def _expand_keywords(keywords: List[str]) -> List[str]:
    """语义关键词扩展 — 洋葱第一层剥开。"""
    expanded = set(keywords)
    for kw in keywords:
        kw_lower = kw.lower()
        for base, variants in _SEMANTIC_EXPANSIONS.items():
            if base in kw_lower or any(v in kw_lower for v in variants):
                expanded.update(variants)
    return list(expanded)


def _try_symbol_search(engine, keywords: List[str]) -> List[Dict]:
    """符号级搜索 — 洋葱第二层。查找函数/类/方法定义。"""
    results = []
    for kw in keywords[:5]:
        # 尝试作为符号名查找
        matches = engine.find_node(kw, prefer_symbols=True)
        for nid in matches[:3]:
            summary = engine._node_summary(nid, compact=True)
            if summary not in results:
                results.append(summary)
    return results


def preflight_onion(task: str) -> PreflightResult:
    """洋葱推理预检: 不轻言放弃，逐层展开。

    洋葱层次:
      1. 外层: 精确关键词 → skeleton → lite → full
      2. 中层: 语义扩展关键词 → lite → full
      3. 内层: 符号级搜索 → full
      4. 核心: GitNexus 外援 → 建议
      5. 最后手段: grep

    相比 preflight() 的关键改进:
      - skeleton空结果不放弃，自动语义扩展
      - 提供 GitNexus 搜索建议而非直接 grep
      - 记录完整的洋葱推理路径
    """
    # 第一层: 标准预检
    result = preflight(task)

    # 洋葱路径追踪
    onion_path: List[str] = [f"tier={result.tier_used}:strategy={result.strategy}"]

    # 如果已有结果，直接返回
    if result.strategy in ("kg_sufficient", "kg_partial") and result.nodes:
        return result

    # 第二层: 语义扩展
    parsed = _parse_task(task)
    keywords = parsed.get("keywords") or [task.strip() or "task"]
    expanded_kw = _expand_keywords(keywords)
    if len(expanded_kw) > len(keywords):
        from scripts.search.knowledge_graph_query import load_graph, GraphEngine

        # 尝试 full 层 + 扩展关键词
        try:
            data = load_graph(tier="full")
            if data and data.get("nodes"):
                engine = GraphEngine(data)
                for kw in expanded_kw:
                    if kw in keywords:
                        continue  # 跳过已在第一层查过的
                    matches = engine.find_node(kw)
                    for nid in matches[:5]:
                        summary = engine._node_summary(nid, compact=True)
                        if summary not in result.nodes:
                            result.nodes.append(summary)
                    if result.nodes:
                        break

                if result.nodes:
                    result.strategy = "kg_onion"
                    result.confidence = 0.75
                    result.tier_used = "full"
                    onion_path.append("semantic_expansion→full:hit")
                    # 尝试影响分析
                    if result.nodes and not result.impact:
                        try:
                            nid = next(
                                (n.get("id", "")
                                 for n in result.nodes
                                 if n.get("type") == "code_unit"),
                                result.nodes[0].get("id", ""),
                            )
                            if nid:
                                raw = engine.impact_analysis(nid)
                                result.impact = {
                                    "root": raw.get("root", ""),
                                    "total_affected": raw.get("total_affected", 0),
                                    "direct_count": len(raw.get("direct_impact", [])),
                                    "indirect_count": len(raw.get("indirect_impact", [])),
                                }
                        except Exception:
                            pass
                    return result
                else:
                    onion_path.append("semantic_expansion→full:miss")
        except Exception:
            onion_path.append("semantic_expansion→full:error")

    # 第三层: 符号级搜索
    if not result.nodes:
        try:
            from scripts.search.knowledge_graph_query import load_graph, GraphEngine

            data = load_graph(tier="full")
            if data and data.get("nodes"):
                engine = GraphEngine(data)
                sym_results = _try_symbol_search(engine, keywords)
                if sym_results:
                    result.nodes = sym_results
                    result.strategy = "kg_onion"
                    result.confidence = 0.65
                    result.tier_used = "full"
                    onion_path.append("symbol_search→full:hit")
                    return result
                else:
                    onion_path.append("symbol_search→full:miss")
        except Exception:
            onion_path.append("symbol_search→full:error")

    # 第四层: GitNexus 外援建议
    keyword_str = " ".join(keywords[:3])
    result.grep_suggestion = (
        f"# 洋葱推理 {len(onion_path)} 层均未命中，建议:\n"
        f"# 1. GitNexus search: mcp__gitnexus-mcp__search query=\"{keyword_str}\"\n"
        f"# 2. GitNexus cypher: MATCH (f:Function) WHERE f.name CONTAINS '{keywords[0]}' ...\n"
        f"# 3. grep (最后手段): grep -rn --include='*.py' '{keywords[0]}' . | head -20"
    )

    onion_path.append("fallback:gitnexus+grep")
    # 存储洋葱路径到结果(调试用)
    result.confidence = 0.1  # 至少不是0，表示有推理而非直接放弃

    return result


# ═══════════════════════════════════════════════════════════════════
# §793 治理面函数（L5 升级时被移除，现恢复以修复 import 链断裂）
# 这些函数由 services/knowledge_governance_view_service/_views/_common.py
# 和 tests/search/test_kg_preflight.py 导入使用。
# ═══════════════════════════════════════════════════════════════════


def _node_source_ref(meta: dict[str, Any]) -> str:
    return str(meta.get("source") or meta.get("source_path") or meta.get("doc_id") or meta.get("path") or "")


def _constraint_violation(scope: str, target_id: str, constraint: str, severity: str, reason: str) -> dict[str, Any]:
    return {
        "scope": scope,
        "target_id": target_id,
        "constraint": constraint,
        "severity": severity,
        "reason": reason,
    }


def validate_kg_constraints(graph: dict[str, Any], *, limit: int = 50) -> dict[str, Any]:
    """Lightweight KG contract validation; hard violations block, advisory ones feed governance."""

    nodes = [node for node in graph.get("nodes") or [] if isinstance(node, dict)]
    edges = [edge for edge in graph.get("edges") or [] if isinstance(edge, dict)]
    node_ids = {str(node.get("id") or "") for node in nodes if node.get("id")}
    nodes_by_id = {str(node.get("id") or ""): node for node in nodes if node.get("id")}
    ontology = relation_ontology_contract()
    known_relations = {
        str(relation) for family in ontology.get("families") or [] for relation in family.get("relations") or []
    }
    living_ontology = living_711_ontology_contract()
    semantic_coverage = semantic_coverage_audit(graph)
    known_living_relations = {
        str(relation) for family in living_ontology.get("families") or [] for relation in family.get("relations") or []
    }
    violations: list[dict[str, Any]] = []
    advisory_total = 0
    hard_total = 0

    def add(item: dict[str, Any]) -> None:
        nonlocal advisory_total, hard_total
        if item["severity"] == "hard":
            hard_total += 1
        else:
            advisory_total += 1
        if len(violations) < limit:
            violations.append(item)

    for index, node in enumerate(nodes):
        node_id = str(node.get("id") or "")
        meta = node.get("meta") if isinstance(node.get("meta"), dict) else {}
        if not node_id:
            add(
                _constraint_violation(
                    "node", f"node[{index}]", "node_has_id", "hard", "节点缺少 id，无法形成稳定知识原子"
                )
            )
            continue
        if not _node_source_ref(meta):
            add(_constraint_violation("node", node_id, "node_has_source", "advisory", "缺来源链，不能跨任务复用或训练"))
        if not (meta.get("owner") or meta.get("reviewer") or meta.get("confirmed_by")):
            add(
                _constraint_violation(
                    "node", node_id, "node_has_accountability", "advisory", "缺责任链，不能形成长期问责"
                )
            )
        if not (meta.get("lifecycle") or meta.get("publication_state") or meta.get("approval_status")):
            add(
                _constraint_violation(
                    "node", node_id, "node_has_lifecycle", "advisory", "缺生命周期状态，无法判断发布/废弃边界"
                )
            )
        if not isinstance(meta.get("711_checks"), dict):
            add(
                _constraint_violation(
                    "node", node_id, "node_has_711_checks", "advisory", "缺 711 检查结果，需进入治理队列"
                )
            )
        if not isinstance(node.get("711_state"), dict):
            add(
                _constraint_violation(
                    "node", node_id, "node_has_711_state", "advisory", "缺 711_state 顶层投影，活体知识点不能自治理"
                )
            )
        if not (meta.get("context_funnel") or node.get("context_funnel")) and (
            meta.get("owner") or meta.get("activation_state") or meta.get("lifecycle")
        ):
            add(
                _constraint_violation(
                    "node",
                    node_id,
                    "node_has_context_funnel",
                    "advisory",
                    "高价值知识缺上下文漏斗策略，无法低上下文按需加载",
                )
            )
        if str(node.get("type") or "") in {"capability", "engine", "node_type"} and not (
            meta.get("starmap_node_id") or meta.get("observability_surface") or meta.get("observability")
        ):
            add(
                _constraint_violation(
                    "node",
                    node_id,
                    "capability_has_starmap_observability",
                    "advisory",
                    "能力缺星图/观测面映射，不能进入具身态势",
                )
            )

    for index, edge in enumerate(edges):
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        edge_id = f"{source or 'missing'}->{target or 'missing'}"
        if not source or not target:
            add(
                _constraint_violation("edge", f"edge[{index}]", "edge_has_endpoints", "hard", "关系缺 source 或 target")
            )
            continue
        if source not in node_ids or target not in node_ids:
            add(_constraint_violation("edge", edge_id, "edge_endpoints_exist", "hard", "关系端点不在节点集合中"))
        if not (edge.get("relation") or edge.get("type")):
            add(
                _constraint_violation(
                    "edge", edge_id, "edge_has_relation", "advisory", "关系缺类型，只能作为候选关系展示"
                )
            )
            continue
        relation = str(edge.get("relation") or edge.get("type") or "")
        if relation not in known_relations and relation not in known_living_relations:
            add(
                _constraint_violation(
                    "edge",
                    edge_id,
                    "edge_relation_in_ontology",
                    "advisory",
                    "关系类型不在 kg_relation_ontology.v1 中，需补本体登记或降级候选",
                )
            )
        if relation == "relates":
            add(
                _constraint_violation(
                    "edge",
                    edge_id,
                    "edge_relation_too_generic",
                    "advisory",
                    "泛关联边缺高维语义，需补证据/时序/因果/治理等一等关系",
                )
            )
        annotation = (
            edge.get("annotation")
            if isinstance(edge.get("annotation"), dict)
            else edge_annotation(
                edge,
                source_node=nodes_by_id.get(source),
                target_node=nodes_by_id.get(target),
            )
        )
        candidate_report = candidate_edge_shape_check({**edge, "annotation": annotation})
        if candidate_report.get("conforms") is not True:
            add(
                _constraint_violation(
                    "edge", edge_id, "edge_candidate_shape", "advisory", "候选关系缺证据、置信度、抽取器或三铁律状态"
                )
            )
        if relation in known_living_relations and not isinstance(edge.get("living_annotation"), dict):
            add(
                _constraint_violation(
                    "edge",
                    edge_id,
                    "edge_has_living_annotation",
                    "advisory",
                    "活体关系缺 living_annotation，需说明 711/具身/上下文漏斗投影",
                )
            )
        if relation in {
            "rewards",
            "reinforces",
            "penalizes_drift",
            "evolves_from",
            "distills_rule",
            "updates_sop",
        } and (source not in node_ids or target not in node_ids):
            add(
                _constraint_violation(
                    "edge", edge_id, "reward_event_points_to_kg_atom", "advisory", "reward/evolution 事件必须回指知识点"
                )
            )

    for relation, item in (semantic_coverage.get("core_chain") or {}).items():
        if isinstance(item, dict) and item.get("status") == "missing":
            add(
                _constraint_violation(
                    "graph",
                    f"core_chain:{relation}",
                    "semantic_core_chain_present",
                    "advisory",
                    f"核心语义主链缺 {relation} 候选关系，需由规则候选边补齐后再交人审",
                )
            )

    return {
        "schema": "kg_constraint_validation.v1",
        "conforms": hard_total == 0,
        "mode": "hard_plus_advisory",
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "hard_violation_count": hard_total,
            "advisory_violation_count": advisory_total,
            "sample_count": len(violations),
        },
        "violations": violations,
        "relation_ontology": {
            "schema": ontology.get("schema"),
            "family_count": len(ontology.get("families") or []),
            "known_relation_count": len(known_relations),
        },
        "living_711_advisory": {
            "schema": living_ontology.get("schema"),
            "family_count": len(living_ontology.get("families") or []),
            "known_relation_count": len(known_living_relations),
            "context_funnel_preview": living_context_recommendation("kg_preflight", graph),
        },
        "context_funnel_advisory": living_context_recommendation("kg_preflight semantic coverage", graph),
        "semantic_coverage_advisory": semantic_coverage,
        "relation_profile": relation_profile(edges),
        "writes": False,
        "next_actions": (
            [
                "先修 hard violation，再处理 advisory 治理缺口",
                "advisory 缺口只能生成 candidate/dry_run 修复包",
            ]
            if hard_total or advisory_total
            else []
        ),
    }


def _repair_action_for_violation(violation: dict[str, Any], index: int) -> dict[str, Any]:
    constraint = str(violation.get("constraint") or "unknown")
    target_id = str(violation.get("target_id") or "")
    severity = str(violation.get("severity") or "advisory")
    action_map = {
        "node_has_source": (
            "补来源链",
            "attach_source_ref",
            "补 source/source_path/doc_id/path 后再允许跨任务复用或训练",
        ),
        "node_has_accountability": (
            "补责任链",
            "attach_accountability",
            "补 owner/reviewer/confirmed_by 后再形成长期问责",
        ),
        "node_has_lifecycle": (
            "补生命周期",
            "attach_lifecycle",
            "补 lifecycle/publication_state/approval_status 后再判断发布边界",
        ),
        "node_has_711_checks": ("补 711 检查", "attach_711_checks", "补 711_checks 后再进入 7 自强热区判断"),
        "edge_has_endpoints": ("重建关系端点", "rebuild_edge_endpoints", "补 source/target 或丢弃无效候选关系"),
        "edge_endpoints_exist": ("重建悬空关系", "rebuild_dangling_edge", "端点不存在时先重建索引或降级为候选关系"),
        "edge_has_relation": ("补关系类型", "attach_relation_type", "补 relation/type 后再归入影响链、证据链或责任链"),
        "edge_relation_in_ontology": (
            "登记关系本体",
            "register_relation_ontology",
            "把关系补入 kg_relation_ontology.v1 或降级为候选泛关系",
        ),
        "edge_relation_too_generic": (
            "细化泛关联",
            "refine_generic_relation",
            "用证据、时序、因果、治理或同一性关系替代 relates",
        ),
        "edge_candidate_shape": (
            "补候选边证据",
            "attach_edge_annotation",
            "补 edge annotation 的 evidence/confidence/extractor/three_iron_gates",
        ),
        "node_has_id": ("补稳定 ID", "assign_stable_node_id", "节点无 id 时必须先回到图谱构建器修复"),
        "node_has_711_state": (
            "补活体 711 投影",
            "attach_living_711_state",
            "补 711_state 后知识点才能自描述、自验证、自诊断",
        ),
        "node_has_context_funnel": ("补上下文漏斗", "attach_context_funnel", "标注 pulse/brief/slice/deep 加载策略"),
        "capability_has_starmap_observability": (
            "补星图观测面",
            "attach_starmap_observability",
            "能力必须回指星图节点或观测面",
        ),
        "edge_has_living_annotation": ("补活体边注释", "attach_living_edge_annotation", "补 711/具身/上下文漏斗投影"),
        "reward_event_points_to_kg_atom": (
            "补 reward 回指",
            "attach_reward_atom_ref",
            "reward/evolution 事件必须回指知识点",
        ),
        "semantic_core_chain_present": (
            "补核心语义链",
            "repair_core_semantic_chain",
            "先补 documents/implements/tests/changed_by/verifies 候选路径，再交人审晋级",
        ),
    }
    label, action_type, plan = action_map.get(
        constraint, ("生成治理候选", "open_governance_review", "进入知识治理队列人工复核")
    )
    return {
        "id": f"kg.repair.{index}.{action_type}",
        "label": label,
        "action_type": action_type,
        "target_scope": str(violation.get("scope") or "graph"),
        "target_id": target_id,
        "constraint": constraint,
        "severity": severity,
        "state": "candidate",
        "execution": "dry_run",
        "writes": False,
        "human_review_required": True,
        "plan": plan,
        "rollback": "discard_candidate",
    }


def build_repair_candidate_package(constraint_validation: dict[str, Any], *, limit: int = 12) -> dict[str, Any]:
    """Compile constraint violations into readonly repair candidates."""

    violations = [item for item in constraint_validation.get("violations") or [] if isinstance(item, dict)]
    actions = [_repair_action_for_violation(item, index) for index, item in enumerate(violations[:limit])]
    summary = constraint_validation.get("summary") if isinstance(constraint_validation.get("summary"), dict) else {}
    total_violation_count = int(summary.get("hard_violation_count") or 0) + int(
        summary.get("advisory_violation_count") or 0
    )
    severity_counts: dict[str, int] = {}
    for item in violations:
        key = str(item.get("severity") or "unknown")
        severity_counts[key] = severity_counts.get(key, 0) + 1
    return {
        "schema": "kg_repair_candidate_package.v1",
        "state": "candidate",
        "execution": "dry_run",
        "writes": False,
        "source_schema": str(constraint_validation.get("schema") or ""),
        "violation_count": total_violation_count or len(violations),
        "sample_violation_count": len(violations),
        "severity_counts": severity_counts,
        "actions": actions,
        "human_review_entry": {
            "schema": "kg_human_review_entry.v1",
            "queue": "knowledge_governance_review",
            "entrypoint": "/settings/kg",
            "reason": "约束验证生成的修复候选必须人审后才可写回",
        },
        "rollback_plan": {
            "strategy": "discard_candidate",
            "reason": "本包不写事实，回滚即丢弃候选动作",
        },
        "next_stage": "event_persisted_repair_feedback",
    }


def build_core_chain_review_package(semantic_coverage: dict[str, Any]) -> dict[str, Any]:
    """Preview promotion governance for core semantic chains; no confirmed writes."""

    items = []
    for relation, payload in (semantic_coverage.get("core_chain") or {}).items():
        if not isinstance(payload, dict):
            continue
        items.append(
            {
                "relation": relation,
                "count": int(payload.get("count") or 0),
                "status": str(payload.get("status") or "missing"),
                "sample_paths": payload.get("sample_paths") or [],
                "state": "candidate",
                "execution": "dry_run",
                "writes": False,
                "promotion_requires": ["shape_check", "preflight", "human_review", "append_only_ledger"],
            }
        )
    return {
        "schema": "kg_core_chain_human_review_package.v1",
        "state": "candidate",
        "execution": "dry_run",
        "writes": False,
        "items": items,
        "confirmed_edge_rule": {
            "requires": ["shape_check", "preflight", "human_review", "append_only_ledger"],
            "forbids": ["auto_confirm", "llm_direct_confirm", "frontend_confirm"],
            "writes": False,
        },
    }


def _load_raw_twins(path: str) -> list[dict[str, Any]]:
    if not path:
        return []
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        items = payload.get("items") or payload.get("twins") or payload.get("raw_twins")
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
        return [payload]
    return []


def load_preflight_policy(path: Path = POLICY_PATH) -> dict[str, Any]:
    """Load machine-readable 793 preflight policy from governance_policy.json."""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(DEFAULT_POLICY)
    policy = data.get("kg_preflight") if isinstance(data, dict) else {}
    if not isinstance(policy, dict):
        policy = {}
    merged = dict(DEFAULT_POLICY)
    merged.update(policy)
    return merged


def run_governance_preflight(
    graph: dict[str, Any] | None = None,
    *,
    raw_twins: list[dict[str, Any]] | None = None,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run W7 release hardening without mutating graph or raw-twin candidates.

    这是完整版 preflight（与上面简版 run_preflight 区分）：
    包含 graph shape check、约束验证、语义覆盖、修复候选包、事件流等。
    由 services/knowledge_governance_view_service 和测试使用。
    """

    active_policy = dict(policy or load_preflight_policy())
    snapshot = load_graph_snapshot(provided=graph) if graph is not None else load_graph_snapshot()
    graph_shape = shape_check(snapshot)
    constraint_validation = validate_kg_constraints(snapshot.data)
    semantic_coverage = constraint_validation.get("semantic_coverage_advisory") or semantic_coverage_audit(snapshot)
    core_chain_review_package = build_core_chain_review_package(semantic_coverage)
    repair_candidate_package = build_repair_candidate_package(constraint_validation)
    repair_event_stream = build_repair_event_stream(repair_candidate_package)
    repair_events = load_repair_events()
    repair_execution_plan = build_repair_execution_plan(repair_candidate_package, repair_events)
    self_programming_proposal_package = build_self_programming_proposals(repair_execution_plan, repair_events)
    raw_reports = [raw_twin_shape_check(item) for item in (raw_twins or [])]
    raw_ok = all(report.get("conforms") is True for report in raw_reports)
    constraints_ok = constraint_validation.get("conforms") is True
    enabled = bool(active_policy.get("enabled", True))
    ok = (not enabled) or (graph_shape.get("conforms") is True and raw_ok and constraints_ok)
    blockers: list[dict[str, Any]] = []
    if graph_shape.get("conforms") is not True:
        blockers.append(
            {
                "kind": "graph_shape",
                "reason": "knowledge_graph_trusted_shape_failed",
                "summary": graph_shape.get("summary", {}),
                "violations": (graph_shape.get("violations") or [])[:10],
            }
        )
    if constraints_ok is not True:
        blockers.append(
            {
                "kind": "kg_constraints",
                "reason": "kg_constraint_validation_failed",
                "summary": constraint_validation.get("summary", {}),
                "violations": [
                    item for item in constraint_validation.get("violations", []) if item.get("severity") == "hard"
                ][:10],
            }
        )
    for index, report in enumerate(raw_reports):
        if report.get("conforms") is not True:
            blockers.append(
                {
                    "kind": "raw_twin",
                    "index": index,
                    "reason": "raw_twin_candidate_failed",
                    "violations": report.get("violations") or [],
                }
            )
    return {
        "schema": "siqqis_core_kg_preflight.v1",
        "ok": ok,
        "policy": {
            "enabled": enabled,
            "mode": str(active_policy.get("mode") or "hard"),
            "command": str(active_policy.get("command") or DEFAULT_POLICY["command"]),
            "ci_workflow": str(active_policy.get("ci_workflow") or DEFAULT_POLICY["ci_workflow"]),
            "blocks": list(active_policy.get("blocks") or DEFAULT_POLICY["blocks"]),
        },
        "graph_shape": {
            "schema": graph_shape.get("schema"),
            "conforms": graph_shape.get("conforms") is True,
            "summary": graph_shape.get("summary", {}),
        },
        "constraint_validation": constraint_validation,
        "relation_ontology": relation_ontology_contract(),
        "relation_profile": constraint_validation.get("relation_profile", {}),
        "semantic_coverage": semantic_coverage,
        "core_chain_review_package": core_chain_review_package,
        "context_funnel_advisory": constraint_validation.get("context_funnel_advisory", {}),
        "repair_candidate_package": repair_candidate_package,
        "repair_event_stream": repair_event_stream,
        "repair_execution_plan": repair_execution_plan,
        "self_programming_proposal_package": self_programming_proposal_package,
        "raw_twin_reports": raw_reports,
        "blockers": blockers,
        "next_actions": (
            []
            if ok
            else [
                "先修复 shape_check violations，再允许确认/训练/发布",
                "raw twin 只能 candidate/dry_run/writes=false，通过人审后再晋级",
            ]
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="KG Preflight — Agent 任务前自动 KG 推断")
    parser.add_argument("task", nargs="?", type=str, help="任务描述")
    parser.add_argument("--file", type=str, help="指定文件名")
    parser.add_argument("--keyword", type=str, help="指定关键词")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    parser.add_argument("--strategy", action="store_true", help="仅输出策略建议")
    parser.add_argument("--onion", action="store_true", help="启用洋葱推理 (5层逐层展开, 不轻言放弃)")
    parser.add_argument("--corpus-health", action="store_true", help="ADR-0250: 语料健康阈值检测")
    parser.add_argument("--core-edges", action="store_true", help="W6c: 六座 canonical 跨链桥（核心边）审计")
    args = parser.parse_args()

    if args.file:
        task = args.file
    elif args.keyword:
        task = args.keyword
    elif args.core_edges:
        # W6c: 核心边审计 — 六桥在不在、能不能引用；缺失只报不造。
        from scripts.search.knowledge_graph_query import load_graph

        data = load_graph(tier="lite")
        if not data or not data.get("nodes"):
            print(json.dumps({"error": "KG lite 层加载失败"}, ensure_ascii=False))
            sys.exit(1)
        audit = core_edge_audit(data.get("edges") or [])
        if args.json:
            print(json.dumps(audit, ensure_ascii=False, indent=2))
        else:
            print(
                f"🌉 核心边: {audit['present_pairs']}/{audit['total_pairs']} 座桥在图中"
                f" · 可引 {audit['citable_pairs']} · 候选 {audit['candidate_only_pairs']}"
                f" · 缺失 {audit['missing_pairs']}"
            )
            print(f"   整体口径: {audit['usage_policy']}" + (f"（{audit['reason']}）" if audit['reason'] else ""))
            print(f"   真源: {audit['source']['origin']} ← {audit['source']['path']}")
            for name, pair in audit["pairs"].items():
                detail = (
                    f"缺失（{pair['edge_id']}）"
                    if pair["status"] == MISSING
                    else f"{pair['usage_policy']} · 边={pair['edges']} 覆盖={pair['coverage']:.0%}"
                )
                print(f"   - {name}: {pair['source']} → {pair['target']} · {detail}")
        return
    elif args.corpus_health:
        # ADR-0250: 语料健康阈值检测 — 不需要 task
        from scripts.search.knowledge_graph_query import load_graph

        data = load_graph(tier="lite")
        if not data or not data.get("nodes"):
            print(json.dumps({"error": "KG lite 层加载失败"}, ensure_ascii=False))
            sys.exit(1)
        health = corpus_health(data)
        if args.json:
            print(json.dumps(health, ensure_ascii=False, indent=2))
        else:
            print(f"📊 语料健康: score={health['health_score']}/100 {'✅' if health['healthy'] else '⚠️'}")
            print(f"   边信心分布: {health['confidence_distribution']}")
            print(f"   节点类型: {len(health['node_type_counts'])} 种")
            print(f"   边关系: {len(health['edge_relation_counts'])} 种")
            print(f"   孤立节点比: {health['orphan_ratio']:.1%}")
            _ce = health.get("core_edges") or {}
            print(
                f"   核心边: {_ce.get('present_pairs', 0)}/{_ce.get('total_pairs', 0)} 座桥在图中"
                f" · 缺失 {_ce.get('missing_pairs', 0)}"
            )
            if health['flags']:
                print(f"   ⚠️ 告警:")
                for f in health['flags']:
                    print(f"      [{f['level']}] {f['reason']}")
            if health['recommendations']:
                print(f"   💡 建议:")
                for r in health['recommendations']:
                    print(f"      - {r}")
        return
    elif args.task:
        task = args.task
    else:
        parser.print_help()
        sys.exit(1)

    result = preflight_onion(task) if args.onion else preflight(task)

    if args.strategy:
        print("strategy: " + result.strategy)
        print("confidence: " + str(round(result.confidence, 2)))
        print("tier_used: " + result.tier_used)
        if result.grep_suggestion:
            print("grep_suggestion: " + result.grep_suggestion)
        return

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return

    print("KG Preflight: " + task[:60])
    print("  strategy:  " + result.strategy + " (confidence=" + str(round(result.confidence, 2)) + ", tier=" + result.tier_used + ")")
    if result.nodes:
        print("  nodes:     " + str(len(result.nodes)) + " matched")
        for n in result.nodes:
            print("    - " + str(n.get("path", n.get("id", "?"))) + " [" + str(n.get("type", "?")) + "]")
    if result.impact:
        imp = result.impact
        print("  impact:    " + str(imp.get("direct_count", 0)) + " direct + " + str(imp.get("indirect_count", 0)) + " indirect (" + str(imp.get("total_affected", 0)) + " total)")
    if result.grep_suggestion:
        print("  grep:      " + result.grep_suggestion)


if __name__ == "__main__":
    main()
