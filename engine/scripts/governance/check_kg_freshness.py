#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KG 新鲜度检查 — 验证 knowledge_graph.json 是否晚于代码/文档最近修改时间。

用于 run_governance_pipeline.py 的 kg_freshness 阶段。
支持两种模式：
  - mtime:   基于文件修改时间（原有逻辑，1h 阈值）
  - content: 基于 SHA-256 内容哈希（P2 指纹门禁，零误判）
  - both:    两种模式都执行（默认）

返回码：0=正常  1=过时  2=数据缺失
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
# Ensure project root is on sys.path for cross-module imports
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
KG_JSON = ROOT / "data" / "knowledge_graph.json"  # SSOT 主身（build_all_indexes --only graph 产出；2026-11-17 对账：output/ 投影与 _manifest.json 无写入者，属路径基线漂移）
KG_DATA = ROOT / "data" / "knowledge_graph"
SRC_DIRS = [
    ROOT / "api",
    ROOT / "services",
    ROOT / "scripts",
    ROOT / "human_review",
    ROOT / "docs",
    ROOT / "pipeline",
    ROOT / "agents",
]


def _mtime_check() -> int:
    """Original mtime-based freshness check."""
    if not KG_JSON.exists():
        manifest = KG_DATA / "_manifest.json"
        if not manifest.exists():
            print("[KG_FRESHNESS] FAIL: 主 knowledge_graph.json 和 _manifest.json 均不存在")
            return 2
        graph_path = manifest
    else:
        graph_path = KG_JSON

    graph_mtime = datetime.fromtimestamp(graph_path.stat().st_mtime, tz=timezone.utc)
    graph_label = graph_path.name

    latest_src_mtime: float = 0.0
    latest_src_path = ""
    for src_dir in SRC_DIRS:
        if not src_dir.is_dir():
            continue
        for fpath in src_dir.rglob("*"):
            if fpath.is_file() and fpath.suffix in {".py", ".js", ".ts", ".tsx", ".html", ".css", ".md", ".mdc", ".json"}:
                try:
                    mtime = fpath.stat().st_mtime
                    if mtime > latest_src_mtime:
                        latest_src_mtime = mtime
                        latest_src_path = str(fpath.relative_to(ROOT))
                except OSError:
                    continue

    latest_src_dt = datetime.fromtimestamp(latest_src_mtime, tz=timezone.utc) if latest_src_mtime else None
    age_seconds = (latest_src_dt - graph_mtime).total_seconds() if latest_src_dt else 0

    fresh_human = graph_mtime.strftime("%Y-%m-%d %H:%M UTC")
    latest_human = latest_src_dt.strftime("%Y-%m-%d %H:%M UTC") if latest_src_dt else "N/A"

    print(f"[KG_FRESHNESS] {graph_label} built at: {fresh_human}")
    if latest_src_dt:
        print(f"[KG_FRESHNESS] Latest source change: {latest_src_path} @ {latest_human}")
        if age_seconds > 3600:
            stale_hours = age_seconds / 3600
            print(f"[KG_FRESHNESS] WARN: KG stale by {stale_hours:.1f}h — consider: python scripts/search/build_all_indexes.py --only graph")
            return 1
        elif age_seconds > 0:
            print(f"[KG_FRESHNESS] OK: KG fresh (lag={age_seconds:.0f}s)")
        else:
            print(f"[KG_FRESHNESS] OK: KG built after latest source change")
    else:
        print(f"[KG_FRESHNESS] OK: no source files found to compare")

    return 0


def _content_check() -> int:
    """P2: Content-hash based freshness using fingerprint manifest."""
    try:
        from scripts.search.kg_fingerprint_manifest import (
            load_manifest, scan_source_files, classify_changes,
        )
    except ImportError as e:
        print(f"[KG_FRESHNESS] ERROR: Cannot import fingerprint module: {e}")
        return 2

    manifest_path = KG_DATA / "kg_fingerprint_manifest.json"
    old = load_manifest(manifest_path)
    if not old:
        print("[KG_FRESHNESS] No fingerprint manifest — needs initial build")
        return 1

    t0 = time.perf_counter()
    new_fps = scan_source_files(ROOT)
    report = classify_changes(old, new_fps)
    elapsed = time.perf_counter() - t0

    if report.all_none:
        print(f"[KG_FRESHNESS] FRESH (content): {report.total_files} files unchanged ({elapsed:.2f}s)")
        return 0

    print(f"[KG_FRESHNESS] STALE (content, {elapsed:.2f}s): {report.summary()}")
    if report.has_structural:
        print("[KG_FRESHNESS] Structural changes detected — rebuild recommended")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="KG 新鲜度检查")
    parser.add_argument(
        "--mode",
        choices=("mtime", "content", "both"),
        default="both",
        help="检查模式: mtime(时间), content(内容哈希), both(两者, 默认)",
    )
    args = parser.parse_args()

    results = []

    if args.mode in ("mtime", "both"):
        results.append(_mtime_check())

    if args.mode in ("content", "both"):
        results.append(_content_check())

    # Worst result wins: 2 > 1 > 0
    return max(results) if results else 0


if __name__ == "__main__":
    sys.exit(main())
