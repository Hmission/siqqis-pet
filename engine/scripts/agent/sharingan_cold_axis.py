#!/usr/bin/env python3
"""sharingan_cold_axis.py — eng-sharingan · MISS-03 冷轴探针与停滞检测（2026-09-09 落地）。

设计 delta: docs/engine/subsystems/sharingan_engine/30_design_deltas/20260531_MISS03_COLD_AXIS_STAGNATION_PROBE.md
吸收来源:   AutoScientists (arXiv:2605.28655) 串行兼容两能力：
  - stagnation: 内部 pattern 长期无新证据 → 停滞轴
  - cold-axis forcing: 外部 refs 同簇堆积 ≥ 地板阈值(3) 但内部 patterns 零命中 → 强制入列

输出（沿用既有 schema，不新建 SSOT/队列）:
  - data/sharingan/external_refs/cold_axis_report.json   （观测报告 · 运行态）
  - 命中冷轴以 {"pattern_id":"cold_*","source":"cold_axis",...} 合并进 absorb_queue.json（按 topic 去重）

Usage:
  python scripts/agent/sharingan_cold_axis.py --dry-run
  python scripts/agent/sharingan_cold_axis.py            # 正式写
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
REFS = ROOT / "data" / "sharingan" / "external_refs" / "external_refs.jsonl"
PATTERNS = ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
QUEUE = ROOT / "data" / "sharingan" / "external_refs" / "absorb_queue.json"
REPORT = ROOT / "data" / "sharingan" / "external_refs" / "cold_axis_report.json"

NOISE_TOKENS = {  # 噪声地板 · 泛化词不造热（与 promote G-06 同纪律）
    "agent", "agents", "github", "arxiv", "best", "practice", "practices", "paper",
    "project", "projects", "system", "framework", "tool", "tools", "new", "the", "and",
    "for", "with", "analysis", "absorb", "external", "internal", "design", "engine",
    "sharingan", "bailongma", "desktop", "model", "models", "llm", "docs", "code",
}
STAGNATION_DAYS = 90   # pattern 无新证据判停滞
FLOOR_REFS = 3         # 冷轴外部堆积地板


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _rel(p: Path) -> str:
    """展示用相对路径：不在仓根下（测试临时目录/外指）则回退绝对路径。"""
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def _stable_id(token: str) -> str:
    """冷轴条定稳定 id：禁用内置 hash()（受 PYTHONHASHSEED 随机化→跨次运行漂移、无法对账）。"""
    return hashlib.sha1(token.encode("utf-8")).hexdigest()[:10]


def _load_jsonl(p: Path) -> List[Dict[str, Any]]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _tokens(text: str) -> List[str]:
    toks = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{3,}", (text or "").lower())
    return [t for t in toks if t not in NOISE_TOKENS]


def run(dry: bool = False) -> int:
    refs = _load_jsonl(REFS)
    patterns = _load_jsonl(PATTERNS)
    now = datetime.now(timezone.utc)

    # 内部活跃 token 集（近 30d patterns topic）与 pattern 全期 token 簇
    recent_tokens: set = set()
    for p in patterns:
        ls = p.get("last_seen") or ""
        try:
            dt = datetime.fromisoformat(ls.replace("Z", "+00:00"))
            if now - dt <= timedelta(days=30):
                recent_tokens.update(_tokens(p.get("topic", "")))
        except ValueError:
            recent_tokens.update(_tokens(p.get("topic", "")))
    all_pattern_tokens: set = set()
    for p in patterns:
        all_pattern_tokens.update(_tokens(p.get("topic", "")))

    # 外部 token 簇计数（按 refs topic + summary 高信号词）
    ext_cluster: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"refs": 0, "urls": [], "last": ""})
    for r in refs:
        days = 0
        try:
            dt = datetime.fromisoformat((r.get("fetched_at") or "").replace("Z", "+00:00"))
            days = (now - dt).days
        except ValueError:
            pass
        if days > 180:  # 超半年 ref 已过 TTL 语义，不造热
            continue
        for t in set(_tokens((r.get("topic") or "") + " " + (r.get("summary") or "")[:300])):
            c = ext_cluster[t]
            c["refs"] += 1
            if len(c["urls"]) < 3:
                c["urls"].append(r.get("url", ""))
            c["last"] = max(c["last"], r.get("fetched_at") or "")

    cold = [
        {"token": t, "external_refs": c["refs"], "sample_urls": c["urls"], "last_ref_at": c["last"]}
        for t, c in ext_cluster.items()
        if c["refs"] >= FLOOR_REFS and t not in all_pattern_tokens
    ]
    cold.sort(key=lambda x: -x["external_refs"])
    cold = cold[:10]

    # 停滞轴：last_seen 超 90d 的 mature patterns
    stagnant = []
    for p in patterns:
        if int(p.get("evidence_count", 0)) < 2:
            continue
        try:
            dt = datetime.fromisoformat((p.get("last_seen") or "").replace("Z", "+00:00"))
            if (now - dt).days >= STAGNATION_DAYS:
                stagnant.append({"pattern_id": p.get("pattern_id"), "topic": (p.get("topic") or "")[:80],
                                 "days_silent": (now - dt).days, "evidence_count": p.get("evidence_count")})
        except ValueError:
            continue
    stagnant.sort(key=lambda x: -x["days_silent"])

    report = {"schema": "siqqis_core.sharingan.cold_axis.v1", "generated_at": _utc_now(),
              "params": {"floor_refs": FLOOR_REFS, "stagnation_days": STAGNATION_DAYS},
              "cold_axes": cold, "stagnant_patterns": stagnant[:20],
              "stats": {"refs_scanned": len(refs), "patterns_scanned": len(patterns)}}

    if dry:
        print(json.dumps(report, ensure_ascii=False, indent=2)[:3000])
        return 0

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # 合并进既有 absorb_queue（同 topic 不重复；冷轴条目带 source 标记）
    queue: Dict[str, Any] = {"generated_at": _utc_now(), "tasks": []}
    if QUEUE.exists():
        # 读失败与空态同形 + 全量覆盖写 = 已登记坑（read-fail==empty overwrite）：解析失败一律拒写，不清别人队列
        try:
            old = json.loads(QUEUE.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"ERROR: absorb_queue.json 解析失败 · 拒覆盖写以免清空真队列 ({e})", file=sys.stderr)
            return 7
        if not isinstance(old.get("tasks"), list):
            print("ERROR: absorb_queue.json 缺 tasks 列表 · 拒覆盖写", file=sys.stderr)
            return 7
        queue = old
    have_topics = {(t.get("topic") or "").lower() for t in queue.get("tasks", [])}
    added = 0
    for c in cold:
        topic = f"cold_axis:{c['token']}（外部 {c['external_refs']} refs 堆积 · 内部零命中）"
        if topic.lower() in have_topics:
            continue
        queue.setdefault("tasks", []).append({
            "pattern_id": f"cold_{_stable_id(c['token'])}",
            "source": "cold_axis",
            "topic": topic,
            "evidence_count": c["external_refs"],
            "suggested_queries": [f"{c['token']} agent 2026", f"{c['token']} arxiv", f"{c['token']} github"],
            "sample_urls": c["sample_urls"],
        })
        added += 1
    queue["generated_at"] = _utc_now()
    QUEUE.write_text(json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"OK cold={len(cold)} merged_new={added} stagnant={len(stagnant)} → {_rel(REPORT)} + absorb_queue")
    return 0


if __name__ == "__main__":
    sys.exit(run(dry="--dry-run" in sys.argv))
