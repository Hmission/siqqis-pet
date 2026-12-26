#!/usr/bin/env python3
"""
build_release_bundle.py — 基于 release profile 构建发行目录

读取 release profile + commercial_release_manifest，按 max_class 过滤文件，
用于生成 enterprise/source-available/community 三类物理制品目录。

修改前置条件:
- 已读 config/release_profiles.json 与 commercial_release_manifest.json，确认 profile/max_class 含义

修改约束:
- 文件是否进入发行物由 profile + manifest 决定；脚本只负责搬运与记录，不在代码里偷偷新增例外规则
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Dict, Iterable, List

ROOT = Path(__file__).resolve().parent.parent.parent
PROFILES_PATH = ROOT / "config" / "release_profiles.json"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.governance.check_commercial_release_paths import (
    CLASS_RANK,
    classify_path,
    load_manifest,
)


def _load_profiles() -> Dict[str, Any]:
    return json.loads(PROFILES_PATH.read_text(encoding="utf-8"))


def _repo_files() -> List[str]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git ls-files failed")
    return [line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()]


def _is_excluded(rel_path: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch(rel_path, pattern) for pattern in patterns)


def build_bundle(profile_name: str, output_root: Path, dry_run: bool) -> Dict[str, Any]:
    profiles = _load_profiles()
    profile = (profiles.get("profiles") or {}).get(profile_name)
    if not profile:
        raise ValueError(f"profile not found: {profile_name}")

    manifest = load_manifest(ROOT / "scripts" / "governance" / "commercial_release_manifest.json")
    entries = manifest["entries"]
    max_class = profile["max_class"]
    exclude_globs = profile.get("exclude_globs") or []
    metadata_files = [str(x).replace("\\", "/") for x in (profile.get("metadata_files") or [])]

    selected: List[Dict[str, Any]] = []
    for rel in _repo_files():
        if _is_excluded(rel, exclude_globs):
            continue
        cls, pat, _note = classify_path(entries, rel)
        if cls is None:
            continue
        if CLASS_RANK[cls] > CLASS_RANK[max_class]:
            continue
        selected.append({"path": rel, "class": cls, "pattern": pat})

    for meta in metadata_files:
        if meta not in {item["path"] for item in selected} and (ROOT / meta).exists():
            cls, pat, _note = classify_path(entries, meta)
            selected.append({"path": meta, "class": cls or "META", "pattern": pat or "metadata"})

    bundle_dir = output_root / profile_name
    summary = {
        "profile": profile_name,
        "max_class": max_class,
        "status": profile.get("status"),
        "dry_run": dry_run,
        "selected_count": len(selected),
        "bundle_dir": str(bundle_dir),
        "files": selected,
    }

    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / "bundle_manifest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if dry_run:
        return summary

    for item in selected:
        src = ROOT / item["path"]
        if not src.exists() or src.is_dir():
            continue
        dst = bundle_dir / item["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build SIQQIS_CORE release bundle from release profile.")
    parser.add_argument("--profile", default="enterprise-private", help="release profile name")
    parser.add_argument("--output-root", type=Path, help="bundle root (default: config file)")
    parser.add_argument("--dry-run", action="store_true", help="only emit bundle_manifest.json")
    args = parser.parse_args()

    profiles = _load_profiles()
    default_root = Path(profiles.get("default_output_root") or "output/releases")
    output_root = args.output_root or (ROOT / default_root)
    if not output_root.is_absolute():
        output_root = ROOT / output_root

    summary = build_bundle(profile_name=args.profile, output_root=output_root, dry_run=args.dry_run)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
