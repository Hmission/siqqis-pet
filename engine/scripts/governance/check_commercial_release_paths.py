#!/usr/bin/env python3
"""
check_commercial_release_paths.py — 商业发行路径与 manifest 一致性

读取 commercial_release_manifest.json，校验结构；可选对文件列表或 git diff 做 max-class 闸口。

用法:
  python scripts/governance/check_commercial_release_paths.py
  python scripts/governance/check_commercial_release_paths.py --max-class O --files tests/contracts/foo.py
  python scripts/governance/check_commercial_release_paths.py --max-class SA --git-diff origin/main

修改前置条件:
- 已读 docs/platform/SIQQIS_COMMERCIAL_RELEASE_WHITELIST.md 与 commercial_release_manifest.json 的 match 语义

修改约束:
- 路径类别以 manifest 条目 **首次匹配** 为准；调整规则时只改 JSON 顺序或 pattern，不在这里硬编码目录表
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
MANIFEST = Path(__file__).resolve().parent / "commercial_release_manifest.json"

CLASS_RANK = {"O": 0, "SA": 1, "C": 2}


def _norm_rel(path: str) -> str:
    s = (path or "").strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def load_manifest(path: Path) -> Dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def validate_manifest(data: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    if data.get("schema_version") != "1.0":
        errors.append("schema_version must be 1.0")
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        errors.append("entries must be non-empty list")
        return errors
    for i, ent in enumerate(entries):
        if not isinstance(ent, dict):
            errors.append(f"entries[{i}] must be object")
            continue
        pat = ent.get("pattern")
        cls = ent.get("default")
        if not pat or not isinstance(pat, str):
            errors.append(f"entries[{i}].pattern missing")
        if cls not in CLASS_RANK:
            errors.append(f"entries[{i}].default must be one of O|SA|C, got {cls!r}")
    return errors


def classify_path(entries: List[Dict[str, Any]], rel_path: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    rel = _norm_rel(rel_path)
    if not rel:
        return None, None, None
    for ent in entries:
        pat = ent.get("pattern")
        if not pat:
            continue
        try:
            if PurePosixPath(rel).match(pat):
                return str(ent.get("default")), pat, ent.get("note")
        except ValueError:
            continue
    return None, None, None


def git_changed_files(base_ref: str) -> List[str]:
    try:
        out = subprocess.run(
            ["git", "diff", "--name-only", f"{base_ref}...HEAD"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False, encoding="utf-8", errors="replace",
        )
        if out.returncode != 0:
            # fallback: base..HEAD
            out = subprocess.run(
                ["git", "diff", "--name-only", f"{base_ref}..HEAD"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False, encoding="utf-8", errors="replace",
            )
        if out.returncode != 0:
            sys.stderr.write(out.stderr or "")
            raise RuntimeError(f"git diff failed (code {out.returncode})")
        lines = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
        return lines
    except FileNotFoundError as e:
        raise RuntimeError("git not found") from e


def main() -> int:
    ap = argparse.ArgumentParser(description="Commercial release path class check (manifest-driven).")
    ap.add_argument(
        "--manifest",
        type=Path,
        default=MANIFEST,
        help="Path to commercial_release_manifest.json",
    )
    ap.add_argument(
        "--max-class",
        choices=["O", "SA", "C"],
        default=None,
        help="Fail if any checked file ranks above this (O < SA < C).",
    )
    ap.add_argument("--files", nargs="*", help="Repo-relative files to check.")
    ap.add_argument(
        "--git-diff",
        metavar="BASE",
        help="git diff --name-only BASE...HEAD (or ..HEAD) against repo root.",
    )
    args = ap.parse_args()

    mp = args.manifest
    if not mp.is_absolute():
        mp = ROOT / mp
    data = load_manifest(mp)
    errs = validate_manifest(data)
    if errs:
        for e in errs:
            print(f"MANIFEST_INVALID: {e}", file=sys.stderr)
        return 2

    entries = data["entries"]
    if not args.max_class and not args.files and not args.git_diff:
        print(f"OK manifest {mp.relative_to(ROOT)} ({len(entries)} entries)")
        return 0

    to_check: List[str] = list(args.files or [])
    if args.git_diff:
        to_check.extend(git_changed_files(args.git_diff))

    if not to_check:
        print("No files to check.")
        return 0

    max_r = CLASS_RANK[args.max_class] if args.max_class is not None else None
    failed = False
    for raw in to_check:
        rel = _norm_rel(raw)
        cls, pat, note = classify_path(entries, rel)
        if cls is None:
            print(f"UNMATCHED\t{rel}", file=sys.stderr)
            failed = True
            continue
        line = f"{cls}\t{rel}\tvia {pat}"
        if note:
            line += f"\t# {note}"
        print(line)
        if max_r is not None and CLASS_RANK[cls] > max_r:
            print(
                f"EXCEEDS_MAX\t{rel}\t{cls} > max {args.max_class}",
                file=sys.stderr,
            )
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
