#!/usr/bin/env python3
"""ADR-0030 · Skill Library Engine 晋升观察脚本

SSOT: docs/adr/ADR-0030-skill-library-engine-promotion-thresholds.md

每周采集两项 T1/T2 指标 · 写 data/skill_library/usage_stats.json（覆盖式 · 单份周快照）：
  T1 skill_usage_imbalance : 使用分布方差 · 有 skill 被调用 >10x · 也有 skill 0 调用
  T2 orphan_pattern_rate   : Sharingan patterns 中无法映射到任何 skill description 的比例

无 LLM · 纯文件 IO · 幂等。

CLI:
  python scripts/governance/observe_skill_library_need.py
  python scripts/governance/observe_skill_library_need.py --dry-run
  python scripts/governance/observe_skill_library_need.py --transcripts-root <path>
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / ".cursor" / "skills"
SHARINGAN_PATTERNS_DIR = ROOT / "data" / "sharingan" / "patterns"
OUT_DIR = ROOT / "data" / "skill_library"
OUT_JSON = OUT_DIR / "usage_stats.json"
OUT_JSONL = OUT_DIR / "observation.jsonl"  # W12.2 · 与 p1_evidence_bundle 对账

# 阈值（ADR-0030 §3）
T1_USAGE_VARIANCE_RATIO = 10  # max/min usage ≥10 视为失衡（忽略 min=0 · 用 max/second_min）
T1_MIN_DISTINCT_SKILLS_USED = 3  # 至少 3 个 skill 有调用才算分布有意义
T2_ORPHAN_RATE_THRESHOLD = 0.3  # orphan pattern >30% 视为 T2 命中


# ─── Skill 清单 ────────────────────────────────────────────────────────────

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _parse_yaml_frontmatter(text: str) -> Dict[str, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    out: Dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            k, _, v = line.partition(":")
            out[k.strip()] = v.strip().strip("\"'")
    return out


def load_skills() -> List[Dict[str, Any]]:
    """扫 .cursor/skills/**/SKILL.md · 返回每个 skill 的 slug + frontmatter + description 文本"""
    skills: List[Dict[str, Any]] = []
    if not SKILLS_DIR.exists():
        return skills
    for sk in SKILLS_DIR.rglob("SKILL.md"):
        try:
            text = sk.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        fm = _parse_yaml_frontmatter(text)
        # slug 优先 frontmatter.name · 退回目录名
        slug = fm.get("name") or sk.parent.name
        # 过滤已废弃的
        if "_RETIRED_" in str(sk):
            continue
        skills.append(
            {
                "slug": slug,
                "path": str(sk),
                "dir_name": sk.parent.name,
                "description": fm.get("description", "") or text[:500].lower(),
            }
        )
    return skills


# ─── T1 · skill 使用频次 ───────────────────────────────────────────────────


def _count_skill_usages(
    skills: List[Dict[str, Any]],
    transcripts_root: Optional[Path] = None,
    max_files: int = 200,
) -> Dict[str, int]:
    """扫 agent-transcripts 统计每个 skill 被 mention 的次数。

    双通道识别：
      - 路径命中：`/{slug}/SKILL.md` 或 `\\{slug}\\SKILL.md`
      - slug 词命中：`\b{slug}\b`（需 slug 长度 ≥ 4 字符避免假阳性）
    """
    counts: Dict[str, int] = {s["slug"]: 0 for s in skills}

    transcripts_root = transcripts_root or _default_transcripts_root()
    if transcripts_root is None or not transcripts_root.exists():
        return counts

    files = sorted(transcripts_root.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:max_files]
    for f in files:
        try:
            content = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        lower = content.lower()
        for s in skills:
            slug = s["slug"].lower()
            dname = s["dir_name"].lower()
            hit = False
            if f"/{dname}/skill.md" in lower or f"\\{dname}\\skill.md" in lower:
                hit = True
            elif len(slug) >= 4 and re.search(r"\b" + re.escape(slug) + r"\b", lower):
                hit = True
            if hit:
                counts[s["slug"]] += 1
    return counts


def _default_transcripts_root() -> Optional[Path]:
    """台账根目录：收敛到单一权威 `memory_graph_paths.default_transcripts_root()`。

    2026-09-09 修：原自行硬指旧仓旧宿主路径（~/.cursor/projects/d-cursor-OneTakeMVP/...），
    该路径在 Qoder 机器上永不存在 → T1 distinct_used 常年 0 的真因（非“没人用”，是采数器断线）。
    """
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from scripts.agent.memory_graph_paths import default_transcripts_root

        p = default_transcripts_root()
        return p if p and p.exists() else None
    except Exception:
        env = os.environ.get("AGENT_TRANSCRIPTS_ROOT")
        if env and Path(env).exists():
            return Path(env)
        legacy = Path.home() / ".cursor" / "projects" / "d-cursor-OneTakeMVP" / "agent-transcripts"
        return legacy if legacy.exists() else None


# ─── T2 · orphan pattern 比例 ─────────────────────────────────────────────


def _load_sharingan_patterns() -> List[Dict[str, Any]]:
    """读 Sharingan patterns：jsonl 行产物为主，兼容旧 *.json 单对象。

    2026-09-09 修：原只 glob("*.json")，而 learn 线产物为 patterns.jsonl
    → total_patterns 永远为 0，T2 从不命中（与 T1 distinct_used=0 同幕不同因）。
    """
    out: List[Dict[str, Any]] = []
    if not SHARINGAN_PATTERNS_DIR.exists():
        return out
    for p in sorted(SHARINGAN_PATTERNS_DIR.glob("*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(obj, list):
                out.extend(x for x in obj if isinstance(x, dict))
            elif isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    for p in sorted(SHARINGAN_PATTERNS_DIR.glob("*.jsonl")):
        try:
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
        except Exception:
            continue
    return out


def _pattern_maps_to_skill(pattern: Dict[str, Any], skills: List[Dict[str, Any]]) -> bool:
    """非常宽松的语义匹配 · 只看 pattern.topic 关键字是否出现在任意 skill 的 description/slug 里。"""
    topic = (pattern.get("topic") or pattern.get("candidate_topic") or "").lower()
    if not topic:
        return False
    # 取 topic 前 3 个显著词
    words = [w for w in re.findall(r"[a-z\u4e00-\u9fa5]{3,}", topic)][:5]
    if not words:
        return False
    for s in skills:
        blob = (s["description"] + " " + s["slug"] + " " + s["dir_name"]).lower()
        if any(w in blob for w in words):
            return True
    return False


def orphan_pattern_stats(skills: List[Dict[str, Any]]) -> Dict[str, Any]:
    patterns = _load_sharingan_patterns()
    total = len(patterns)
    orphan = 0
    for pat in patterns:
        if not _pattern_maps_to_skill(pat, skills):
            orphan += 1
    rate = (orphan / total) if total else 0.0
    return {
        "total_patterns": total,
        "orphan_count": orphan,
        "orphan_rate": round(rate, 4),
    }


# ─── 汇总 ─────────────────────────────────────────────────────────────────


def compute_variance_ratio(counts: Dict[str, int]) -> Tuple[float, int, int]:
    """返回 (max/second_min_nonzero, used_count, total)"""
    nonzero = sorted([c for c in counts.values() if c > 0])
    used = len(nonzero)
    total = len(counts)
    if used < 2:
        return 0.0, used, total
    hi = nonzero[-1]
    lo = nonzero[0]
    ratio = hi / max(lo, 1)
    return round(ratio, 2), used, total


def observe(transcripts_root: Optional[Path] = None) -> Dict[str, Any]:
    skills = load_skills()
    counts = _count_skill_usages(skills, transcripts_root=transcripts_root)
    ratio, used, total = compute_variance_ratio(counts)

    t1_hit = used >= T1_MIN_DISTINCT_SKILLS_USED and ratio >= T1_USAGE_VARIANCE_RATIO

    orphan = orphan_pattern_stats(skills)
    t2_hit = orphan["orphan_rate"] >= T2_ORPHAN_RATE_THRESHOLD and orphan["total_patterns"] >= 3

    # 调用次数 top-5 / bottom-5
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)

    return {
        "ts": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "T1": {
            "total_skills": total,
            "distinct_used": used,
            "variance_ratio": ratio,
            "threshold_ratio": T1_USAGE_VARIANCE_RATIO,
            "threshold_min_used": T1_MIN_DISTINCT_SKILLS_USED,
            "hit": t1_hit,
            "top5": ranked[:5],
            "bottom5_unused": [s for s, c in ranked if c == 0][:5],
        },
        "T2": {
            **orphan,
            "threshold": T2_ORPHAN_RATE_THRESHOLD,
            "hit": t2_hit,
        },
        "any_threshold_hit": t1_hit or t2_hit,
        "promote_recommended": t1_hit and t2_hit,  # ADR-0030 §3
        "all_skill_counts": counts,
    }


def write_stats(obs: Dict[str, Any]) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(obs, ensure_ascii=False, indent=2), encoding="utf-8")
    return OUT_JSON


def append_observation_line(obs: Dict[str, Any]) -> Path:
    """追加一行到 observation.jsonl · 供 30d 证据包扫 T1/T2 触发日。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with OUT_JSONL.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obs, ensure_ascii=False) + "\n")
    return OUT_JSONL


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ADR-0030 · Skill Library 晋升观察")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--transcripts-root", help="agent-transcripts 根目录（默认自动）")
    args = ap.parse_args(argv)

    try:
        tr = Path(args.transcripts_root) if args.transcripts_root else None
        obs = observe(transcripts_root=tr)
        if args.dry_run:
            print(json.dumps(obs, ensure_ascii=False, indent=2))
            return 0
        path = write_stats(obs)
        jlp = append_observation_line(obs)
        try:
            from scripts.governance.skill_ownership_audit import write_audit as _skill_owner_audit  # type: ignore

            ownp = _skill_owner_audit()
        except Exception:  # noqa: BLE001
            ownp = None
        extra = f" · ownership_audit→{ownp.relative_to(ROOT)}" if ownp else ""
        print(
            f"[observe_skill] T1={obs['T1']['hit']} T2={obs['T2']['hit']} · "
            f"jsonl→{jlp.relative_to(ROOT)} · "
            f"used={obs['T1']['distinct_used']}/{obs['T1']['total_skills']} · "
            f"variance={obs['T1']['variance_ratio']} · orphan_rate={obs['T2']['orphan_rate']} · → {path}{extra}"
        )
        return 0
    except Exception as exc:
        print(f"[observe_skill] ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
