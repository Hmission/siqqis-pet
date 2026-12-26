#!/usr/bin/env python3
"""eng-sharingan · 蒸馏线 v0.1 · 认知原子蒸馏

SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
Schema: data/sharingan/sharingan.schema.json (cognitive_atom extension)

职责：
  从成熟 pattern + 关联 reflection 中蒸馏结构化认知原子 (cognitive_atom)，
  写入 data/cognitive_distill/atoms.jsonl，供潜意识注入与规则草稿引用。

管线位置：
  reflect → learn → promote → **distill**
                              ↑ 你在这里

认知原子结构：
  {
    "atom_id": "atom_<8hex>",
    "pattern_id": "pat_xxx",          # 来源 pattern
    "topic": str,                      # ≤80 字
    "lesson": str,                     # 一句话教训 ≤200 字
    "severity": "thorn|bud|rose",      # RBT 来源类型
    "evidence_count": int,             # 继承自 pattern
    "signal_tags": [str],              # 信号标签
    "actionable_hint": str,            # 可行动建议 ≤120 字
    "created_at": ISO8601,
    "expires_at": ISO8601,             # TTL 60 天
    "lineage": {                       # 溯源链
      "reflection_ids": [str],
      "pattern_topic": str,
    },
  }

用法：
  python scripts/agent/cognitive_distiller.py                 # 全量蒸馏
  python scripts/agent/cognitive_distiller.py --top 20        # 仅蒸馏 top 20 高证据 pattern
  python scripts/agent/cognitive_distiller.py --min-evidence 3  # 最低证据阈值
  python scripts/agent/cognitive_distiller.py --gc            # 清理过期原子
  python scripts/agent/cognitive_distiller.py --stats         # 统计报告
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "cognitive_distiller",
            "type": "script",
            "tier": "core",
            "engine_codex_id": "eng-sharingan",
            "pipeline_stage": "distill",
            "pipeline_position": "reflect → learn → promote → **distill**",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/cognitive_distiller.py"},
            "upstream": [
                "data/sharingan/patterns/patterns.jsonl",
                "data/sharingan/reflections/*.json",
            ],
            "downstream": [
                "data/cognitive_distill/atoms.jsonl",
                "scripts/agent/subconscious/sources.py::_load_cognitive_atoms",
                "scripts/governance/calc_711_maturity.py::_score_code_intelligence",
            ],
            "sop_ref": "docs/sop/SHARINGAN_SOP.md",
            "notes": "认知原子蒸馏 · 成熟 pattern → 结构化 atom · TTL 60d · 供潜意识注入 + 711 评分",
        }
    ],
}

# Windows UTF-8
if sys.platform == "win32":
    import os
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
PAT_JSONL = ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
REFL_DIR = ROOT / "data" / "sharingan" / "reflections"
DISTILL_DIR = ROOT / "data" / "cognitive_distill"
ATOMS_JSONL = DISTILL_DIR / "atoms.jsonl"

TTL_DAYS = 60
MAX_LESSON_LEN = 200
MAX_HINT_LEN = 120


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mk_atom_id(pattern_id: str, topic: str) -> str:
    raw = f"{pattern_id}:{topic}"
    return f"atom_{hashlib.sha256(raw.encode()).hexdigest()[:8]}"


def _expires_at(from_iso: str, ttl_days: int = TTL_DAYS) -> str:
    try:
        base = _dt.datetime.fromisoformat(from_iso.replace("Z", "+00:00"))
    except Exception:
        base = _dt.datetime.now(_dt.timezone.utc)
    exp = base + _dt.timedelta(days=ttl_days)
    return exp.strftime("%Y-%m-%dT%H:%M:%SZ")


# ── 数据加载 ──────────────────────────────────────────────

def load_patterns() -> List[Dict[str, Any]]:
    if not PAT_JSONL.exists():
        return []
    results = []
    for line in PAT_JSONL.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line:
            try:
                results.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return results


def load_reflections(ref_ids: List[str]) -> List[Dict[str, Any]]:
    """加载指定 reflection_id 列表的 JSON 文件。"""
    loaded = []
    if not REFL_DIR.exists():
        return loaded
    for rid in ref_ids:
        # reflection 文件名格式: reflection_<id>.json 或直接 <id>.json
        candidates = [
            REFL_DIR / f"reflection_{rid}.json",
            REFL_DIR / f"{rid}.json",
        ]
        for c in candidates:
            if c.exists():
                try:
                    data = json.loads(c.read_text(encoding="utf-8", errors="replace"))
                    loaded.append(data)
                except (json.JSONDecodeError, OSError):
                    pass
                break
    return loaded


def load_existing_atoms() -> List[Dict[str, Any]]:
    if not ATOMS_JSONL.exists():
        return []
    results = []
    for line in ATOMS_JSONL.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line:
            try:
                results.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return results


# ── 蒸馏逻辑 ──────────────────────────────────────────────

def _extract_lesson(rbt: Dict[str, List[str]], severity: str) -> str:
    """从 RBT 中提取一句话教训。"""
    if severity == "thorn" and rbt.get("thorns"):
        # 取第一条 thorn，截取
        return rbt["thorns"][0][:MAX_LESSON_LEN]
    elif severity == "bud" and rbt.get("buds"):
        return rbt["buds"][0][:MAX_LESSON_LEN]
    elif severity == "rose" and rbt.get("roses"):
        return rbt["roses"][0][:MAX_LESSON_LEN]
    return ""


def _classify_severity(rbt: Dict[str, List[str]]) -> str:
    """根据 RBT 分布判断主要信号类型。"""
    nt = len(rbt.get("thorns", []))
    nb = len(rbt.get("buds", []))
    nr = len(rbt.get("roses", []))
    if nt >= nb and nt >= nr:
        return "thorn"
    elif nb >= nr:
        return "bud"
    return "rose"


def _extract_signal_tags(refl: Dict[str, Any]) -> List[str]:
    """从 reflection 提取信号标签。"""
    tags = []
    if refl.get("reflection_tags"):
        tags.extend(refl["reflection_tags"])
    if refl.get("engine_signal"):
        tags.append(refl["engine_signal"])
    source = refl.get("source", "")
    if source and source not in tags:
        tags.append(source)
    return list(dict.fromkeys(tags))  # 去重保序


def _extract_actionable_hint(rbt: Dict[str, List[str]], scores: Dict[str, int]) -> str:
    """生成可行动建议。"""
    parts = []
    if rbt.get("buds"):
        parts.append(rbt["buds"][0][:60])
    if scores.get("actionability", 0) >= 4:
        parts.append("高可行动性·优先处理")
    if scores.get("specificity", 0) >= 4:
        parts.append("高特异性·精准定位")
    hint = " | ".join(parts) if parts else "持续观察"
    return hint[:MAX_HINT_LEN]


def distill_pattern(
    pattern: Dict[str, Any],
    reflections: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """将一个成熟 pattern + 关联 reflections 蒸馏为一个认知原子。"""
    pid = pattern.get("pattern_id", "")
    topic = pattern.get("topic", "")
    evidence = pattern.get("evidence_count", 0)

    if not reflections:
        # 无可用 reflection → 用 pattern 本身信息构造最低限度原子
        atom = {
            "atom_id": _mk_atom_id(pid, topic),
            "pattern_id": pid,
            "topic": topic,
            "lesson": f"模式积累 {evidence} 条证据但缺少详细反思",
            "severity": "bud",
            "evidence_count": evidence,
            "signal_tags": ["pattern_only"],
            "actionable_hint": "补充反思数据后重新蒸馏",
            "created_at": _utc_now(),
            "expires_at": _expires_at(_utc_now()),
            "lineage": {
                "reflection_ids": [],
                "pattern_topic": topic,
            },
        }
        return atom

    # 聚合所有 reflections 的 RBT
    all_thorns: List[str] = []
    all_buds: List[str] = []
    all_roses: List[str] = []
    all_tags: List[str] = []
    max_actionability = 0
    max_specificity = 0
    refl_ids: List[str] = []

    for r in reflections:
        rbt = r.get("rbt", {})
        all_thorns.extend(rbt.get("thorns", []))
        all_buds.extend(rbt.get("buds", []))
        all_roses.extend(rbt.get("roses", []))
        all_tags.extend(_extract_signal_tags(r))
        scores = r.get("scores", {})
        max_actionability = max(max_actionability, scores.get("actionability", 0))
        max_specificity = max(max_specificity, scores.get("specificity", 0))
        rid = r.get("reflection_id", "")
        if rid:
            refl_ids.append(rid)

    aggregated_rbt = {
        "thorns": all_thorns,
        "buds": all_buds,
        "roses": all_roses,
    }
    aggregated_scores = {
        "actionability": max_actionability,
        "specificity": max_specificity,
    }

    severity = _classify_severity(aggregated_rbt)
    lesson = _extract_lesson(aggregated_rbt, severity)
    if not lesson:
        lesson = f"模式 [{topic}] 积累 {evidence} 条证据"

    atom = {
        "atom_id": _mk_atom_id(pid, topic),
        "pattern_id": pid,
        "topic": topic,
        "lesson": lesson,
        "severity": severity,
        "evidence_count": evidence,
        "signal_tags": list(dict.fromkeys(all_tags)),
        "actionable_hint": _extract_actionable_hint(aggregated_rbt, aggregated_scores),
        "created_at": _utc_now(),
        "expires_at": _expires_at(_utc_now()),
        "lineage": {
            "reflection_ids": refl_ids,
            "pattern_topic": topic,
        },
    }
    return atom


# ── 管线 ──────────────────────────────────────────────

def run_distill(
    top_n: int = 0,
    min_evidence: int = 2,
) -> List[Dict[str, Any]]:
    """执行蒸馏管线。返回新生成的原子列表。"""
    patterns = load_patterns()
    existing = load_existing_atoms()
    existing_ids = {a["atom_id"] for a in existing}

    # 过滤 + 排序
    eligible = [p for p in patterns if p.get("evidence_count", 0) >= min_evidence]
    eligible.sort(key=lambda p: p.get("evidence_count", 0), reverse=True)
    if top_n > 0:
        eligible = eligible[:top_n]

    new_atoms: List[Dict[str, Any]] = []
    for pat in eligible:
        pid = pat.get("pattern_id", "")
        eid_refs = pat.get("evidence_refs", [])
        reflections = load_reflections(eid_refs)
        atom = distill_pattern(pat, reflections)
        if atom and atom["atom_id"] not in existing_ids:
            new_atoms.append(atom)
            existing_ids.add(atom["atom_id"])

    return new_atoms


def write_atoms(atoms: List[Dict[str, Any]]) -> int:
    """追加原子到 atoms.jsonl。返回写入数量。"""
    DISTILL_DIR.mkdir(parents=True, exist_ok=True)
    count = 0
    with ATOMS_JSONL.open("a", encoding="utf-8") as f:
        for atom in atoms:
            f.write(json.dumps(atom, ensure_ascii=False) + "\n")
            count += 1
    return count


def gc_expired() -> int:
    """清理过期原子。返回清理数量。"""
    if not ATOMS_JSONL.exists():
        return 0
    now = _dt.datetime.now(_dt.timezone.utc)
    kept = []
    removed = 0
    for line in ATOMS_JSONL.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            atom = json.loads(line)
        except json.JSONDecodeError:
            continue
        exp = atom.get("expires_at", "")
        if exp:
            try:
                exp_dt = _dt.datetime.fromisoformat(exp.replace("Z", "+00:00"))
                if exp_dt < now:
                    removed += 1
                    continue
            except Exception:
                pass
        kept.append(line)

    ATOMS_JSONL.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return removed


def print_stats():
    """打印蒸馏统计。"""
    patterns = load_patterns()
    atoms = load_existing_atoms()
    reflections_count = len(list(REFL_DIR.glob("*.json"))) if REFL_DIR.exists() else 0

    now = _dt.datetime.now(_dt.timezone.utc)
    active_atoms = 0
    expired_atoms = 0
    severity_dist: Dict[str, int] = {"thorn": 0, "bud": 0, "rose": 0}
    for a in atoms:
        exp = a.get("expires_at", "")
        if exp:
            try:
                exp_dt = _dt.datetime.fromisoformat(exp.replace("Z", "+00:00"))
                if exp_dt < now:
                    expired_atoms += 1
                else:
                    active_atoms += 1
            except Exception:
                active_atoms += 1
        else:
            active_atoms += 1
        sev = a.get("severity", "")
        if sev in severity_dist:
            severity_dist[sev] += 1

    eligible = [p for p in patterns if p.get("evidence_count", 0) >= 2]
    distilled_ids = {a.get("pattern_id") for a in atoms}
    undistilled = [p for p in eligible if p.get("pattern_id") not in distilled_ids]

    print(f"=== 认知蒸馏统计 ===")
    print(f"  patterns 总数:     {len(patterns)}")
    print(f"  成熟 pattern:      {len(eligible)} (evidence≥2)")
    print(f"  reflections 总数:  {reflections_count}")
    print(f"  atoms 总数:        {len(atoms)}")
    print(f"    活跃:            {active_atoms}")
    print(f"    过期:            {expired_atoms}")
    print(f"    thorn/bud/rose:  {severity_dist['thorn']}/{severity_dist['bud']}/{severity_dist['rose']}")
    print(f"  未蒸馏 成熟pattern: {len(undistilled)}")


# ── CLI ──────────────────────────────────────────────

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="eng-sharingan · 蒸馏线 · 认知原子蒸馏")
    ap.add_argument("--top", type=int, default=0, help="仅蒸馏 top N 高证据 pattern")
    ap.add_argument("--min-evidence", type=int, default=2, help="最低证据阈值")
    ap.add_argument("--gc", action="store_true", help="清理过期原子")
    ap.add_argument("--stats", action="store_true", help="打印统计报告")
    ap.add_argument("--dry-run", action="store_true", help="只打印不写入")
    args = ap.parse_args(argv)

    try:
        if args.stats:
            print_stats()
            return 0

        if args.gc:
            removed = gc_expired()
            print(f"GC: 清理 {removed} 个过期原子")
            return 0

        new_atoms = run_distill(top_n=args.top, min_evidence=args.min_evidence)
        if not new_atoms:
            print("无新原子可蒸馏（所有成熟 pattern 已蒸馏或未达阈值）")
            return 0

        if args.dry_run:
            for atom in new_atoms:
                print(json.dumps(atom, ensure_ascii=False, indent=2))
            print(f"\n[dry-run] 共 {len(new_atoms)} 个新原子，未写入")
            return 0

        written = write_atoms(new_atoms)
        print(f"OK 蒸馏 {written} 个认知原子 → {ATOMS_JSONL.relative_to(ROOT)}")
        # 摘要
        for atom in new_atoms[:5]:
            sev = atom["severity"]
            print(f"  [{sev}] {atom['topic'][:60]} | evidence={atom['evidence_count']}")
        if len(new_atoms) > 5:
            print(f"  ... 还有 {len(new_atoms) - 5} 个")
        return 0

    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
