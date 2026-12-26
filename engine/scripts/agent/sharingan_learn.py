#!/usr/bin/env python3
"""eng-sharingan · 学习线 v0.1 · 反思聚类 → 候选规则主题

SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
Schema: data/sharingan/sharingan.schema.json

输入：
  · data/sharingan/reflections/*.json
  · docs/proposals/rule_drafts/draft_*.md（frontmatter status + 标题）
  · data/self_heal/ledger.jsonl（每行一 incident）

输出：
  · data/sharingan/patterns/patterns.jsonl  append-only 主索引
  · stdout 摘要：top-N pattern

用法：
  python scripts/agent/sharingan_learn.py                 # 全量重算
  python scripts/agent/sharingan_learn.py --top 10
  python scripts/agent/sharingan_learn.py --min-evidence 2
  python scripts/agent/sharingan_learn.py --live --incident-topic "<描述>" --incident-ref "<引用>"
                                                         # 运行时自进化（缺02）

聚类算法（MVP）：
  · cluster_key = normalize(topic) · 去标点/数字/空白
  · 相同 cluster_key → 合并为同一 pattern
  · evidence_count ≥ min_evidence 才视为"成熟" · 可升格给 promote
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple, Sequence

ROOT = Path(__file__).resolve().parents[2]
REFL_DIR = ROOT / "data" / "sharingan" / "reflections"
PAT_DIR = ROOT / "data" / "sharingan" / "patterns"
PAT_JSONL = PAT_DIR / "patterns.jsonl"
RULE_DRAFTS = ROOT / "docs" / "proposals" / "rule_drafts"
SELF_HEAL_LEDGER = ROOT / "data" / "self_heal" / "ledger.jsonl"

# 归一化：去标点/数字/前后空白/双引号 → 小写关键词序列
_NORMALIZE_RE = re.compile(r"[\W_\d]+", re.UNICODE)


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize(topic: str) -> str:
    if not topic:
        return ""
    # 截前 120 字 · 压缩噪声
    t = topic.strip()[:120]
    # 合并连续标点/数字/空白
    key = _NORMALIZE_RE.sub(" ", t).strip().lower()
    # 只取前 8 个词（防单篇文章长尾干扰）
    tokens = [w for w in key.split() if len(w) >= 2][:8]
    return " ".join(tokens)


def _mk_pattern_id(cluster_key: str) -> str:
    h = hashlib.sha1(cluster_key.encode("utf-8")).hexdigest()[:10]
    return f"pat_{h}"


def load_reflections() -> List[Tuple[str, str, str]]:
    """返回 (topic, evidence_ref, created_at)"""
    out: List[Tuple[str, str, str]] = []
    if not REFL_DIR.exists():
        return out
    for p in set(list(REFL_DIR.glob("reflection_*.json")) + list(REFL_DIR.glob("*_falcon.json"))):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            topic = d.get("candidate_topic") or ""
            if not topic or topic == "本窗口无显著信号":
                continue
            out.append((topic, d.get("reflection_id", p.stem), d.get("created_at", "")))
        except Exception:
            continue
    return out


def load_rule_draft_signals() -> List[Tuple[str, str, str]]:
    """从现存 rule_drafts 的标题 / frontmatter 提取信号"""
    out: List[Tuple[str, str, str]] = []
    if not RULE_DRAFTS.exists():
        return out
    for p in RULE_DRAFTS.glob("draft_*.md"):
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
            # 抓一级标题
            m = re.search(r"^#\s+(.+)$", txt, re.MULTILINE)
            title = m.group(1).strip() if m else p.stem
            # frontmatter status
            fm = re.search(r"^---\n(.*?)\n---", txt, re.DOTALL)
            status = "draft"
            if fm and (sm := re.search(r"status:\s*(\S+)", fm.group(1))):
                status = sm.group(1)
            # 跳过已 dismissed / merged（它们已沉淀，不再是未来规则的候选）
            if status in ("dismissed", "merged"):
                continue
            out.append((title, p.stem, ""))
        except Exception:
            continue
    return out


def load_self_heal_signals() -> List[Tuple[str, str, str]]:
    out: List[Tuple[str, str, str]] = []
    if not SELF_HEAL_LEDGER.exists():
        return out
    for i, line in enumerate(SELF_HEAL_LEDGER.read_text(encoding="utf-8", errors="replace").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            topic = d.get("symptom") or d.get("path") or ""
            if not topic:
                continue
            out.append((topic, f"self_heal_ledger:{i}", d.get("ts", "")))
        except Exception:
            continue
    return out


def cluster(signals: List[Tuple[str, str, str]]) -> List[Dict[str, Any]]:
    groups: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "topics": [],
            "evidence_refs": [],
            "last_seen": "",
        }
    )
    for topic, ref, ts in signals:
        key = normalize(topic)
        if not key:
            continue
        g = groups[key]
        g["topics"].append(topic)
        g["evidence_refs"].append(ref)
        if ts > g["last_seen"]:
            g["last_seen"] = ts

    patterns: List[Dict[str, Any]] = []
    now = _utc_now()
    for key, g in groups.items():
        rep_topic = max(g["topics"], key=len)[:80]  # 最长者作代表
        patterns.append(
            {
                "pattern_id": _mk_pattern_id(key),
                "topic": rep_topic,
                "cluster_key": key,
                "evidence_count": len(g["evidence_refs"]),
                "last_seen": g["last_seen"] or now,
                "evidence_refs": g["evidence_refs"][:20],  # cap 避免失控
                "promoted_to": "",
            }
        )
    patterns.sort(key=lambda p: (-p["evidence_count"], p["last_seen"]), reverse=False)
    patterns.sort(key=lambda p: -p["evidence_count"])  # 稳定按证据多寡降序
    return patterns


def _load_existing_patterns() -> Dict[str, Dict[str, Any]]:
    """加载现有 patterns.jsonl 并以 cluster_key 为索引"""
    if not PAT_JSONL.exists():
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for line in PAT_JSONL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            key = d.get("cluster_key", "")
            if key:
                out[key] = d
        except Exception:
            continue
    return out


def merge_existing_runtime_state(
    patterns: List[Dict[str, Any]],
    existing: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Recluster may refresh evidence; it must not erase promotion state."""
    for pattern in patterns:
        prior = existing.get(pattern.get("cluster_key", ""))
        if prior and prior.get("promoted_to"):
            pattern["promoted_to"] = prior["promoted_to"]
    return patterns


def live_evolve(
    incident_signals: Sequence[Dict[str, str]],
    *,
    min_evidence: int = 2,
) -> Dict[str, Any]:
    """运行时自进化入口（缺02 · --live 模式）。

    输入 incident_signals 格式：
      [{"topic": "...", "evidence_ref": "...", "ts": "..."}]

    返回：
      {"status": "created"|"skipped_dedup"|"skipped_low_evidence",
       "pattern_id": "..."|None,
       "reason": ""}
    """
    if not incident_signals:
        return {"status": "skipped_low_evidence", "pattern_id": None, "reason": "no incident signals"}

    # 1. 聚类
    pairs: List[Tuple[str, str, str]] = []
    for s in incident_signals:
        pairs.append((s.get("topic", ""), s.get("evidence_ref", ""), s.get("ts", "")))
    clustered = cluster(pairs)

    # 2. 加载现有 patterns 做去重
    existing = _load_existing_patterns()

    now = _utc_now()
    created_count = 0
    for p in clustered:
        ck = p["cluster_key"]
        ec = p["evidence_count"]

        # 2a. 证据计数检查
        if ec < min_evidence:
            continue

        # 2b. 去重检测
        if ck in existing:
            continue

        # 2c. 标记为 live pattern 并追加
        p["promoted_to"] = f"live:{now[:10]}"
        p["last_seen"] = now
        PAT_DIR.mkdir(parents=True, exist_ok=True)
        with PAT_JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

        existing[ck] = p
        created_count += 1

    if created_count > 0:
        return {
            "status": "created",
            "pattern_id": clustered[0]["pattern_id"],
            "reason": f"created {created_count} live pattern(s)",
        }
    return {
        "status": "skipped_dedup",
        "pattern_id": None,
        "reason": "all patterns already exist or below min_evidence threshold",
    }


def write_patterns(patterns: List[Dict[str, Any]]) -> Path:
    PAT_DIR.mkdir(parents=True, exist_ok=True)
    with PAT_JSONL.open("w", encoding="utf-8") as f:
        for p in patterns:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    return PAT_JSONL


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="eng-sharingan · 学习线 聚类")
    ap.add_argument("--top", type=int, default=10, help="stdout 打印前 N 个")
    ap.add_argument(
        "--min-evidence", type=int, default=2, help="成熟阈值 · 只输出 >= 此值的 pattern（不影响全量 jsonl）"
    )
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--live", action="store_true", help="运行时自进化模式（缺02）")
    ap.add_argument("--incident-topic", type=str, default="", help="--live 模式下的 incident 主题描述")
    ap.add_argument("--incident-ref", type=str, default="", help="--live 模式下的证据引用（如 gate_xxx:yyy）")
    args = ap.parse_args(argv)

    # --live 分支：运行时自进化，不走全量聚类
    if args.live:
        if not args.incident_topic and not args.incident_ref:
            print("ERROR: --live 模式下至少需要 --incident-topic 或 --incident-ref")
            return 1
        incident_signals: List[Dict[str, str]] = [{
            "topic": args.incident_topic or "live:unknown",
            "evidence_ref": args.incident_ref or f"live:{_utc_now()}",
            "ts": _utc_now(),
        }]
        result = live_evolve(incident_signals, min_evidence=args.min_evidence)
        status = result.get("status", "unknown")
        if status == "created":
            print(f"LIVE_PATTERN_CREATED  {result.get('reason', '')}")
        elif status == "skipped_dedup":
            print(f"LIVE_PATTERN_SKIPPED(dedup)  {result.get('reason', '')}")
        else:
            print(f"LIVE_PATTERN_SKIPPED(low_evidence)  {result.get('reason', '')}")
        return 0

    signals: List[Tuple[str, str, str]] = []
    signals.extend(load_reflections())
    signals.extend(load_rule_draft_signals())
    signals.extend(load_self_heal_signals())

    if not signals:
        print("WARN: 无信号（reflections/rule_drafts/self_heal_ledger 都空）")
        return 1

    patterns = merge_existing_runtime_state(cluster(signals), _load_existing_patterns())
    mature = [p for p in patterns if p["evidence_count"] >= args.min_evidence]

    print(f"总信号数：{len(signals)}")
    print(f"总 pattern：{len(patterns)}")
    print(f"成熟（≥{args.min_evidence}）：{len(mature)}")
    print("— top —")
    for p in patterns[: args.top]:
        ripe = "★" if p["evidence_count"] >= args.min_evidence else " "
        print(f"  {ripe} [{p['evidence_count']:>2}] {p['pattern_id']}  {p['topic']}")

    if args.dry_run:
        return 0

    out = write_patterns(patterns)
    print(f"OK 写入 {len(patterns)} pattern → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
