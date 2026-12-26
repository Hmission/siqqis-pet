"""
SIQQIS_CORE 技能树 manifest 统一评分 — 将 T1/T2/T3 写回 capability_manifest.json。

口径对齐 config/skill_tree_dimensions.json：
  per_capability: 0.3*T1 + 0.4*T2 + 0.3*T3 （T1/T2/T3 为 0/1）
  dimension_total: mean(per_capability_weighted) * 4.0 → 0..4

依赖：
  - health_probes.run_probe 计算 T2（有 health_probe 时）
  - connectivity_verifier.verify_all 刷新边状态并产出 T3（按能力 id 聚合）
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _health_probe_passed(probe: object, runner) -> bool:
    """Existence is T1, never T2 health."""
    if not isinstance(probe, dict) or not probe.get("method"):
        return False
    if probe.get("method") == "file_exists":
        return False
    return bool(runner(probe))


def apply_manifest_scoring(manifest: dict) -> dict:
    """就地更新 manifest：各维度 score、connectivity_graph 边、元数据。返回 manifest。"""
    from scripts.agent.connectivity_verifier import verify_all
    from scripts.agent.health_probes import run_probe

    vreport = verify_all(manifest)
    integrated_by_cap: dict[str, bool] = {}
    for row in vreport.get("results", []) or []:
        cid = row.get("capability_id")
        if cid:
            integrated_by_cap[str(cid)] = bool(row.get("integrated"))

    manifest.setdefault("connectivity_graph", {})
    manifest["_scoring_meta"] = {
        "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "connectivity_total": vreport.get("total_capabilities", 0),
        "connectivity_connected": vreport.get("connected", 0),
        "connectivity_rate": vreport.get("connectivity_rate", 0.0),
    }

    for dim_id, dim_data in manifest.get("dimensions", {}).items():
        caps = dim_data.get("capabilities") or []
        if not caps:
            dim_data["score"] = {
                "T1_exists": 0.0,
                "T2_healthy": 0.0,
                "T3_integrated": 0.0,
                "total": 0.0,
            }
            dim_data["score_detail_lines"] = []
            continue

        triples: list[tuple[float, float, float]] = []
        lines: list[str] = []
        for cap in caps:
            rel = (cap.get("file") or "").strip()
            t1 = 1.0 if rel and (BASE_DIR / rel).exists() else 0.0
            probe = cap.get("health_probe")
            t2 = 1.0 if _health_probe_passed(probe, run_probe) else 0.0
            cid = cap.get("id", "unknown")
            t3 = 1.0 if integrated_by_cap.get(str(cid), False) else 0.0
            triples.append((t1, t2, t3))
            lines.append(f"{cid}: T1={int(t1)} T2={int(t2)} T3={int(t3)} ({rel or '?'})")

        acc = sum(t1 * 0.3 + t2 * 0.4 + t3 * 0.3 for t1, t2, t3 in triples)
        total = round((acc / len(triples)) * 4.0, 2)
        dim_data["score"] = {
            "T1_exists": round(sum(t[0] for t in triples) / len(triples), 3),
            "T2_healthy": round(sum(t[1] for t in triples) / len(triples), 3),
            "T3_integrated": round(sum(t[2] for t in triples) / len(triples), 3),
            "total": total,
        }
        dim_data["score_detail_lines"] = lines[:40]
        if len(lines) > 40:
            dim_data["score_detail_lines"].append(f"... +{len(lines) - 40} more")

    return manifest


def load_manifest(path: Path | None = None) -> dict | None:
    p = path or (BASE_DIR / "config" / "capability_manifest.json")
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("manifest_scoring: failed to load %s: %s", p, e)
        return None
