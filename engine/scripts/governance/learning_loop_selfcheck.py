#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
#GT learning_loop_selfcheck | 学习回路最小生效判据自检（只读）| ADR-0394
  SSOT: docs/adr/ADR-0394_LEARNING_LOOP_EFFECTIVENESS_SELFCHECK.md
  铁律: GT04 实测/推断分离（注入≠生效）· GT02 无数据不得顶替健康 · GT01 失败也要出声
  入口: python scripts/governance/learning_loop_selfcheck.py --entry EXP-HO-001 [--json] [--compare <file>]
  出口: stdout 三段事实 + 显式判定（clean / gap / needs-more-evidence）
  测试: tests/governance/test_learning_loop_selfcheck.py
  只读: 全程只读——不写记忆正文、不写台账、不改坑库（写回须另案授权）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PITFALLS_PATH = ROOT / "data" / "agent_memory" / "pitfalls.json"
REQUIRED_FIELDS = ("id", "title", "problem", "root_cause", "fix", "prevention", "check")
# 段2 召回：界定日志族（ADR-0247 注入链 + 9D 总线 D4 维度 + 会话心智事件）
RECALL_SOURCES = (
    "logs/memory_bus.jsonl",
    "logs/zero_shot_breach.jsonl",
    "logs/session_mind_events.jsonl",
)
# 段3 应用：界定后续工件目录（弱证据，明确标注）
APPLY_DIRS = ("data/session_context", "data/agent_memory")
APPLY_SKIP = {"data/agent_memory/pitfalls.json"}

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "chain": "siqqis_core-learning-loop",
    "description": (
        "学习回路最小生效判据自检（只读 · ADR-0394）：坑库条目三段事实链（存在/召回/应用）"
        "+ 显式后窗对照插槽（--compare），输出 clean / gap / needs-more-evidence"
    ),
    "upstream": ["data/agent_memory/pitfalls.json", "logs/*.jsonl", "data/session_context/**"],
    "downstream": [],
    "capabilities": [
        {
            "id": "learning_loop_selfcheck",
            "file": "scripts/governance/learning_loop_selfcheck.py",
            "kind": "governance_check",
            "type": "script",
            "tier": "support",
            "description": "学习回路生效判据自检（只读 · needs-more-evidence 一等输出）",
            "health_probe": {"method": "file_exists", "target": "scripts/governance/learning_loop_selfcheck.py"},
            "upstream": ["data/agent_memory/pitfalls.json"],
            "downstream": [],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "离线只读自检 · 判定经 stdout/--json 呈现，不接入调度（接入须另案）",
            },
            "sop_ref": "docs/adr/ADR-0394_LEARNING_LOOP_EFFECTIVENESS_SELFCHECK.md",
        },
    ],
    "relates": ["docs/adr/ADR-0394_LEARNING_LOOP_EFFECTIVENESS_SELFCHECK.md", "docs/adr/ADR-0247未收录_见pitfall_matcher注释"],
}


def _load_entries() -> list[dict]:
    if not PITFALLS_PATH.is_file():
        raise FileNotFoundError(f"坑库真身缺失: {PITFALLS_PATH.relative_to(ROOT).as_posix()}")
    data = json.loads(PITFALLS_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("pitfalls.json 结构不是数组")
    return [e for e in data if isinstance(e, dict)]


def _file_contains(path: Path, needles: list[str]) -> bool:
    """流式检索（防大文件一次性入内存），命中任一 needle 即 True。"""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                for needle in needles:
                    if needle and needle in line:
                        return True
    except OSError:
        return False
    return False


def _scan(paths: list[Path], needles: list[str], limit: int = 20) -> tuple[list[str], list[str]]:
    """返回 (命中文件相对路径, 缺失/不可读源相对路径)。"""
    hits: list[str] = []
    misses: list[str] = []
    for p in paths:
        if not p.is_file():
            misses.append(p.relative_to(ROOT).as_posix())
            continue
        if _file_contains(p, needles):
            hits.append(p.relative_to(ROOT).as_posix())
            if len(hits) >= limit:
                break
    return hits, misses


def _walk_apply_sources() -> list[Path]:
    files: list[Path] = []
    for rel in APPLY_DIRS:
        base = ROOT / rel
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            if p.suffix not in (".json", ".md", ".jsonl"):
                continue
            if p.relative_to(ROOT).as_posix() in APPLY_SKIP:
                continue
            files.append(p)
    return files


def run_selfcheck(entry_id: str, compare: Path | None) -> dict:
    result: dict = {"entry": entry_id, "readOnly": True, "stages": {}, "verdict": "needs-more-evidence"}

    # ── 段1 存在 ──
    try:
        entries = _load_entries()
    except (OSError, ValueError) as exc:
        print(f"[warn] 坑库读取失败：{exc}", file=sys.stderr)  # GT01：失败也要出声
        result["stages"]["exists"] = {"state": "gap", "detail": f"坑库读取失败：{exc}"}
        result["verdict"] = "gap"
        return result
    entry = next((e for e in entries if str(e.get("id")) == entry_id), None)
    if entry is None:
        result["stages"]["exists"] = {"state": "gap", "detail": f"条目 {entry_id} 不在坑库（共 {len(entries)} 条）"}
        result["verdict"] = "gap"
        return result
    missing = [f for f in REQUIRED_FIELDS if not str(entry.get(f, "")).strip()]
    result["title"] = str(entry.get("title", ""))
    result["stages"]["exists"] = (
        {"state": "observed", "detail": "条目在场且必备字段齐备"}
        if not missing
        else {"state": "gap", "detail": f"缺字段: {','.join(missing)}"}
    )

    needles = [entry_id] + ([result["title"]] if result["title"] else [])

    # ── 段2 召回（注入/总线日志族）──
    recall_paths = [ROOT / rel for rel in RECALL_SOURCES]
    hits, misses = _scan(recall_paths, needles)
    result["stages"]["recalled"] = {
        "state": "observed" if hits else "needs-more-evidence",
        "detail": ("命中: " + ", ".join(hits)) if hits else "未在界定日志族检索到条目 id/题眼（缺失≠否定）",
        "sourcesMissing": misses,
    }

    # ── 段3 应用（后续工件 · 弱证据）──
    apply_hits, _ = _scan(_walk_apply_sources(), needles)
    result["stages"]["applied"] = {
        "state": "observed" if apply_hits else "needs-more-evidence",
        "detail": ("命中: " + ", ".join(apply_hits[:10])) if apply_hits else "未在界定工件检索到引用痕迹（弱证据口径；缺失≠否定）",
    }

    # ── 段4 改善（后窗对照 · 必须显式提供）──
    if compare is not None and compare.is_file():
        hit = _file_contains(compare, needles)
        result["stages"]["improved"] = {
            "state": "observed" if hit else "needs-more-evidence",
            "detail": f"--compare {compare.name} " + ("命中" if hit else "未见条目引用"),
        }
    else:
        result["stages"]["improved"] = {
            "state": "needs-more-evidence",
            "detail": "需 --compare 提供可比后窗对照（两窗对比机制建成前不自动判改善）",
        }

    states = [s["state"] for s in result["stages"].values()]
    if "gap" in states:
        result["verdict"] = "gap"
    elif all(s == "observed" for s in states):
        result["verdict"] = "clean"
    else:
        result["verdict"] = "needs-more-evidence"
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="学习回路最小生效判据自检（只读 · ADR-0394）")
    parser.add_argument("--entry", required=True, help="坑库条目 id（如 EXP-HO-001）")
    parser.add_argument("--compare", default=None, help="后窗对照证据文件（可选；显式提供才可能判 improved）")
    parser.add_argument("--json", action="store_true", help="输出机读 JSON")
    args = parser.parse_args(argv)

    result = run_selfcheck(args.entry, Path(args.compare) if args.compare else None)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0

    print(f"[learning-loop selfcheck] entry={result['entry']} title={result.get('title', '')}")
    labels = {
        "exists": "段1 存在",
        "recalled": "段2 召回",
        "applied": "段3 应用",
        "improved": "段4 改善",
    }
    for key, label in labels.items():
        stage = result["stages"].get(key, {})
        print(f"  {label}: {stage.get('state')} — {stage.get('detail', '')}")
    print(f"  判定: {result['verdict']}（只读自检；needs-more-evidence 是一等输出）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))