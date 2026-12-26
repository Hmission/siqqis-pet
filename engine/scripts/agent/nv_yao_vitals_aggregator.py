#!/usr/bin/env python3
"""
nv_yao_vitals_aggregator · 私域体征脱敏桥

用途：把私域的 insula / inflammation probe 产物脱敏聚合为公共 snapshot，
供硅炁体征监护仪（超声面板）展示。**不泄漏原叙事 · 只出数值指标**。

输入（MR-02 心智隐私区 · 只读 · 不对外）：
- data/private/nv_yao_inner/drafts/insula-*.md
- data/private/nv_yao_inner/drafts/inflammation-*.md

输出（公共 · 可入 web UI）：
- data/governance/nv_yao_vitals_snapshot.json

脱敏规则（硬规则）：
1. 只提取数值型、module 名、kind 枚举 · 不出任何自由文本
2. 自动剥离 "§" 开头的个人叙述段落
3. 带 sealed-thought / private 标记的段落 → 整段跳过
4. 输出结构严格 schema · 不漏不加字段

用法：
    python scripts/agent/nv_yao_vitals_aggregator.py          # 一次性聚合
    python scripts/agent/nv_yao_vitals_aggregator.py --dry    # 只预览不落盘
"""

from __future__ import annotations

import argparse
import json
import re

from siqqis_core import binds
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
PRIVATE_DRAFTS_DIR = BASE_DIR / "data" / "private" / "nv_yao_inner" / "drafts"
OUTPUT_PATH = BASE_DIR / "data" / "governance" / "nv_yao_vitals_snapshot.json"

SEALED_MARKER_RE = re.compile(r"\[sealed-thought\]|\[private\]|##\s*sealed", re.IGNORECASE)
SECTION_HEADER_RE = re.compile(r"^§[\w.]+", re.MULTILINE)

MODULE_LINE_RE = re.compile(
    r"^\s*[-*]\s*(?:module|component|源|模块)\s*[:：]\s*([A-Za-z0-9_./\-]+)",
    re.MULTILINE | re.IGNORECASE,
)
SEVERITY_LINE_RE = re.compile(
    r"^\s*[-*]\s*(?:severity|级别|严重度)\s*[:：]\s*(info|low|notice|warn|warning|medium|high|error|critical|fatal)",
    re.MULTILINE | re.IGNORECASE,
)
KIND_LINE_RE = re.compile(
    r"^\s*[-*]\s*(?:kind|type|类型)\s*[:：]\s*([A-Za-z0-9_\-]+)",
    re.MULTILINE | re.IGNORECASE,
)
INFLAMMATION_SCORE_RE = re.compile(
    r"(?:inflammation|炎症)[^\n]*?([01](?:\.\d+)?)",
    re.IGNORECASE,
)


def _iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _sanitize_text(text: str) -> str:
    """剥离个人叙述段落与 sealed-thought 块 · 只留结构化字段行。"""
    if SEALED_MARKER_RE.search(text):
        parts = []
        in_sealed = False
        for line in text.splitlines():
            if SEALED_MARKER_RE.search(line):
                in_sealed = not in_sealed
                continue
            if in_sealed:
                continue
            parts.append(line)
        text = "\n".join(parts)
    lines = []
    skip_section = False
    for line in text.splitlines():
        if SECTION_HEADER_RE.match(line):
            lowered = line.lower()
            skip_section = not any(
                tag in lowered for tag in ("module", "severity", "kind", "inflammation", "alert", "metric")
            )
            continue
        if skip_section:
            continue
        lines.append(line)
    return "\n".join(lines)


def _aggregate_one(md_path: Path) -> dict:
    try:
        raw = md_path.read_text(encoding="utf-8")
    except OSError:
        return {}
    clean = _sanitize_text(raw)
    modules = MODULE_LINE_RE.findall(clean)
    severities = [s.lower() for s in SEVERITY_LINE_RE.findall(clean)]
    kinds = KIND_LINE_RE.findall(clean)

    score_match = INFLAMMATION_SCORE_RE.search(clean)
    score = float(score_match.group(1)) if score_match else None

    return {
        "source_file_basename": md_path.name,
        "modules": list(dict.fromkeys(modules))[:10],
        "severities": severities[:20],
        "kinds": list(dict.fromkeys(kinds))[:20],
        "inflammation_score": score,
    }


_SEV_ORDER = {
    "info": 0.1,
    "low": 0.2,
    "notice": 0.2,
    "warn": 0.4,
    "warning": 0.4,
    "medium": 0.5,
    "high": 0.7,
    "error": 0.75,
    "critical": 0.9,
    "fatal": 1.0,
}


def _build_hotspots(records: list[dict]) -> list[dict]:
    bucket: dict[str, dict] = {}
    for rec in records:
        sev_max = 0.0
        for sev in rec.get("severities", []):
            sev_max = max(sev_max, _SEV_ORDER.get(sev, 0.3))
        for mod in rec.get("modules", []):
            entry = bucket.setdefault(mod, {"module": mod, "severity": 0.0, "count": 0, "kinds": []})
            entry["severity"] = max(entry["severity"], sev_max if sev_max > 0 else 0.3)
            entry["count"] += 1
            for kind in rec.get("kinds", [])[:3]:
                if kind not in entry["kinds"]:
                    entry["kinds"].append(kind)
    return sorted(bucket.values(), key=lambda e: (-e["severity"], -e["count"]))[:5]


@binds(agent="nv-yao", pipeline="vitals_desensitization", kg_node="nv_yao_vitals_aggregator")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="nv_yao_vitals_aggregator")
    parser.add_argument("--dry", action="store_true", help="不落盘，只打印到 stdout")
    parser.add_argument("--limit", type=int, default=20, help="聚合最近 N 个 probe 切片")
    args = parser.parse_args(argv)

    if not PRIVATE_DRAFTS_DIR.exists():
        print(f"[vitals_aggregator] private drafts dir missing: {PRIVATE_DRAFTS_DIR}", file=sys.stderr)
        return 1

    candidates: list[Path] = []
    for pattern in ("insula-*.md", "inflammation-*.md"):
        candidates.extend(sorted(PRIVATE_DRAFTS_DIR.glob(pattern), reverse=True)[: args.limit])

    if not candidates:
        payload = {
            "generated_at": _iso_now(),
            "source_count": 0,
            "ultrasound_extra": {"hotspots": [], "inflammation_level": 0.0},
            "note": "no private vitals drafts found",
        }
    else:
        records = [_aggregate_one(p) for p in candidates]
        records = [r for r in records if r]
        hotspots = _build_hotspots(records)
        scores = [r.get("inflammation_score") for r in records if isinstance(r.get("inflammation_score"), (int, float))]
        level = max(scores) if scores else (max((h["severity"] for h in hotspots), default=0.0))
        payload = {
            "generated_at": _iso_now(),
            "source_count": len(records),
            "ultrasound_extra": {
                "hotspots": hotspots,
                "inflammation_level": round(float(level), 3),
            },
            "note": "aggregated from private insula/inflammation drafts · numerical fields only",
        }

    if args.dry:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[vitals_aggregator] wrote {OUTPUT_PATH} · source_count={payload['source_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
