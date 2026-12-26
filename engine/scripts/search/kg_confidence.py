"""KG 置信口径（产品侧精简单源）：给一批边算可复核的置信画像。

口径：
- coverage = 带 confidence_level 的边 / 全部边；
- ambiguous_ratio = ambiguous / 已分类（extracted + inferred + ambiguous）；
- usage_policy：无边 → unknown；coverage < 0.80 或 ambiguous_ratio >= 0.25 → candidate_only；否则 citable。
查询面（wenpu hotspots/coupling 等）只调用本模块，不各自另立阈值。
"""
from __future__ import annotations

from typing import Any, Dict, List

COVERAGE_POLICY_MIN = 0.80
AMBIGUOUS_MAX = 0.25
EXTRACTED = "extracted"
INFERRED = "inferred"
AMBIGUOUS = "ambiguous"
MISSING = "missing"
CITED = "citable"
CANDIDATE_ONLY = "candidate_only"
UNKNOWN = "unknown"
CLASSIFIED_LEVELS = (EXTRACTED, INFERRED, AMBIGUOUS)


def _level(edge: Dict[str, Any]) -> str:
    raw = str(edge.get("confidence_level") or edge.get("confidence") or "").strip().lower()
    return raw if raw in CLASSIFIED_LEVELS else (MISSING if not raw else raw)


def confidence_profile(edges: List[Dict[str, Any]]) -> Dict[str, Any]:
    items = [e for e in (edges or []) if isinstance(e, dict)]
    total = len(items)
    if total == 0:
        return {
            "usage_policy": UNKNOWN,
            "reason": "无已加载边：不判 citable（缺数据不发绿）",
            "coverage": 0.0,
            "ambiguous_ratio": 0.0,
            "total_edges": 0,
            "classified_edges": 0,
            "unclassified_edges": 0,
            "distribution": {},
            "by_relation": {},
        }
    distribution: Dict[str, int] = {}
    rel_stats: Dict[str, Dict[str, int]] = {}
    classified = ambiguous = 0
    for e in items:
        lvl = _level(e)
        distribution[lvl] = distribution.get(lvl, 0) + 1
        rel = str(e.get("relation") or e.get("type") or "unknown")
        rs = rel_stats.setdefault(rel, {"total": 0, "classified": 0, "ambiguous": 0})
        rs["total"] += 1
        if lvl in CLASSIFIED_LEVELS:
            classified += 1
            rs["classified"] += 1
            if lvl == AMBIGUOUS:
                ambiguous += 1
                rs["ambiguous"] += 1
    coverage = classified / total
    ambiguous_ratio = ambiguous / classified if classified else 0.0
    if coverage < COVERAGE_POLICY_MIN:
        policy, reason = CANDIDATE_ONLY, f"置信覆盖 {coverage:.2f} < {COVERAGE_POLICY_MIN:.2f}（不可引为判据）"
    elif ambiguous_ratio >= AMBIGUOUS_MAX:
        policy, reason = CANDIDATE_ONLY, f"候选边占比 {ambiguous_ratio:.2f} >= {AMBIGUOUS_MAX:.2f}（不可引为判据）"
    else:
        policy, reason = CITED, f"覆盖 {coverage:.2f} / 候选占比 {ambiguous_ratio:.2f}（可引）"
    by_relation: Dict[str, Any] = {}
    for rel, rs in sorted(rel_stats.items()):
        c = rs["classified"] / rs["total"] if rs["total"] else 0.0
        a = rs["ambiguous"] / rs["classified"] if rs["classified"] else 0.0
        by_relation[rel] = {
            "total": rs["total"],
            "classified": rs["classified"],
            "coverage": round(c, 4),
            "ambiguous_ratio": round(a, 4),
            "usage_policy": CITED if (c >= COVERAGE_POLICY_MIN and a < AMBIGUOUS_MAX) else CANDIDATE_ONLY,
        }
    return {
        "usage_policy": policy,
        "reason": reason,
        "coverage": round(coverage, 4),
        "ambiguous_ratio": round(ambiguous_ratio, 4),
        "total_edges": total,
        "classified_edges": classified,
        "unclassified_edges": total - classified,
        "distribution": distribution,
        "by_relation": by_relation,
    }
