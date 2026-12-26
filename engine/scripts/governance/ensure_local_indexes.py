#!/usr/bin/env python3
"""
本地搜索/图谱/向量索引守门入口。

契约与分层说明（Git ignore / worker 告警 / integrator）：
  docs/platform/LOCAL_SEARCH_INDEX_GOVERNANCE_SSOT.md

用法:
  python scripts/governance/ensure_local_indexes.py
  python scripts/governance/ensure_local_indexes.py -- --only doc   # 透传给 build_all_indexes
  python scripts/governance/ensure_local_indexes.py --root-scope local -- --code-facts --code-facts-duckdb
  python scripts/governance/ensure_local_indexes.py --check-first   # P2: 指纹门禁，无变更则跳过
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


def _unique_paths(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    out: list[Path] = []
    for path in paths:
        key = str(path.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(path.resolve())
    return out


def _target_data_roots(scope: str) -> list[Path]:
    from utils.env_bootstrap import bootstrap
    from utils.storage_roots import get_data_root, get_local_data_root

    bootstrap(verbose=False)
    configured = get_data_root()
    local = get_local_data_root()
    if scope == "configured":
        return _unique_paths([configured])
    if scope == "local":
        return _unique_paths([local])
    return _unique_paths([configured, local])


def _env_for_data_root(data_root: Path) -> dict[str, str]:
    env = os.environ.copy()
    # SIQQIS_DATA_PATH absolute path bypasses SIQQIS_STORAGE_ROOT differences and pins
    # every subprocess writer/reader that uses get_data_root() to this root.
    env["SIQQIS_DATA_PATH"] = str(data_root)
    return env


def _fingerprint_check(data_root: Path) -> bool:
    """P2: Run fingerprint check. Returns True if build can be skipped."""
    try:
        from scripts.search.kg_fingerprint_manifest import (
            load_manifest, scan_source_files, classify_changes,
        )
    except ImportError as e:
        print(f"[ensure_local_indexes] P2 import failed: {e}")
        return False

    manifest_path = data_root / "knowledge_graph" / "kg_fingerprint_manifest.json"
    graph_path = data_root / "knowledge_graph.json"
    if not graph_path.exists():
        # Also check output/ fallback
        graph_path = BASE / "output" / "knowledge_graph.json"

    old = load_manifest(manifest_path)
    if old is None:
        print("[ensure_local_indexes] No fingerprint manifest — proceeding with full build")
        return False

    fps = scan_source_files(BASE)
    report = classify_changes(old, fps)
    print(f"[ensure_local_indexes] P2 fingerprint: {report.total_files} files — {report.summary()}")

    if report.all_none and graph_path.exists():
        print("[ensure_local_indexes] P2 SKIP: all files unchanged, graph exists")
        return True

    return False


def main() -> int:
    ap = argparse.ArgumentParser(
        description="运行全量索引构建；克隆机或大文档/代码变更后执行一次。",
    )
    ap.add_argument(
        "--root-scope",
        choices=("both", "configured", "local"),
        default="both",
        help="写入 configured DATA_ROOT、本地 data，或两者。默认 both，防读写路径分裂。",
    )
    ap.add_argument(
        "--check-first",
        action="store_true",
        help="（P2）先执行指纹门禁检查，无变更则跳过构建。",
    )
    ap.add_argument(
        "passthrough",
        nargs=argparse.REMAINDER,
        help="以 -- 开头后参数原样传给 build_all_indexes.py，例如: -- --only doc",
    )
    args = ap.parse_args()

    script = BASE / "scripts" / "search" / "build_all_indexes.py"
    if not script.is_file():
        print(f"[ensure_local_indexes] missing {script}", file=sys.stderr)
        return 2

    extra = args.passthrough or []
    if extra and extra[0] == "--":
        extra = extra[1:]

    roots = _target_data_roots(args.root_scope)

    # P2: Fingerprint gate — skip if no changes
    if args.check_first:
        primary_root = roots[0] if roots else BASE / "data"
        if _fingerprint_check(primary_root):
            return 0

    exit_code = 0
    for data_root in roots:
        cmd = [sys.executable, str(script)] + extra
        print(f"[ensure_local_indexes] SIQQIS_DATA_PATH={data_root} :: {' '.join(cmd)}")
        proc = subprocess.run(cmd, cwd=str(BASE), env=_env_for_data_root(data_root))
        if proc.returncode != 0:
            exit_code = int(proc.returncode)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
