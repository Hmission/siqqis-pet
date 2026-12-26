#!/usr/bin/env python3
"""Stage a checkpoint without pulling runtime projection files into Git.

This is the safe replacement for "git add -A" in this repository. It reads the
full working tree, stages only paths that are allowed by the pre-commit runtime
artifact policy, and actively removes forbidden paths from the index if they
were already staged.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.governance.pre_commit_check import is_runtime_artifact  # noqa: E402
from scripts.governance.index_lock import acquire_index_lock, release_index_lock  # noqa: E402
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

SECRET_PATTERNS = (
    ".env",
    ".env.*",
    "**/.env",
    "**/.env.*",
    "*secret*",
    "*credential*",
    "*.pem",
    "*.key",
    "*.p12",
    "api_gateway_data/configs.json",
)

REVIEW_PATTERNS = (
    "data/doc_index.json",
    "data/code_index.json",
    "data/call_graph.json",
    "data/hotspot_index.json",
    "data/block_index.json",
    "data/knowledge_graph.json",
)


def _run_git(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW,
    )
    if check and result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"git {' '.join(args)} failed")
    return result


def _parse_porcelain() -> list[dict[str, str]]:
    result = _run_git(["status", "--porcelain=v1", "-uall"])
    changes: list[dict[str, str]] = []
    for raw in result.stdout.splitlines():
        if not raw:
            continue
        status = raw[:2]
        path = raw[3:].strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip()
        changes.append({"status": status, "path": path.replace("\\", "/")})
    return changes


def _normalize_path(path: str) -> str:
    return path.strip().strip('"').strip("'").replace("\\", "/")


def _read_expected_file(path_text: str) -> list[str]:
    path = Path(path_text)
    if not path.is_absolute():
        path = ROOT / path
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, dict):
            values = data.get("expected_paths") or data.get("paths") or []
        else:
            values = data
        return [_normalize_path(str(item)) for item in values if _normalize_path(str(item))]
    return [_normalize_path(line) for line in raw.splitlines() if _normalize_path(line)]


def _expected_paths(paths: list[str], expected_file: str | None) -> set[str] | None:
    values = [_normalize_path(path) for path in paths if _normalize_path(path)]
    if expected_file:
        values.extend(_read_expected_file(expected_file))
    if not values:
        return None
    return set(values)


def _matches_any(path: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch(path, pattern) for pattern in patterns)


def _classify(path: str) -> tuple[str, str]:
    if _matches_any(path, SECRET_PATTERNS):
        return "blocked", "secret_or_credential_pattern"
    if is_runtime_artifact(path):
        return "blocked", "runtime_projection_policy"
    if _matches_any(path, REVIEW_PATTERNS):
        return "review", "shared_index_artifact"
    return "allowed", "commit_eligible"


def _stage_paths(paths: list[str]) -> None:
    if paths:
        _run_git(["add", "--", *paths])


def _unstage_paths(paths: list[str]) -> None:
    if paths:
        _run_git(["restore", "--staged", "--", *paths], check=False)


def _is_staged(status: str) -> bool:
    return bool(status) and status[0] not in (" ", "?")


def _staged_paths(items: list[dict[str, str]]) -> list[str]:
    return [item["path"] for item in items if _is_staged(item.get("status", ""))]


def build_plan(expected_paths: set[str] | None = None) -> dict[str, object]:
    groups: dict[str, list[dict[str, str]]] = {"allowed": [], "blocked": [], "review": [], "foreign": []}
    for change in _parse_porcelain():
        if expected_paths is not None and change["path"] not in expected_paths:
            groups["foreign"].append({**change, "reason": "outside_expected_paths"})
            continue
        bucket, reason = _classify(change["path"])
        groups[bucket].append({**change, "reason": reason})
    return {
        "allowed": groups["allowed"],
        "blocked": groups["blocked"],
        "review": groups["review"],
        "foreign": groups["foreign"],
        "counts": {key: len(value) for key, value in groups.items()},
        "expected_paths": sorted(expected_paths) if expected_paths is not None else [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage only commit-eligible files for a checkpoint commit.")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan without changing the index.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--paths", nargs="*", default=[], help="Expected paths for this concurrent commit scope.")
    parser.add_argument("--expected-file", help="File containing expected paths as JSON or newline list.")
    args = parser.parse_args()

    expected = _expected_paths(args.paths, args.expected_file)
    plan = build_plan(expected)
    allowed_paths = [item["path"] for item in plan["allowed"]]
    held_paths = [item["path"] for item in [*plan["blocked"], *plan["review"], *plan["foreign"]]]
    staged_held_paths = _staged_paths([*plan["blocked"], *plan["review"], *plan["foreign"]])

    if not args.dry_run:
        # P0: index 排他锁保护 — 持锁期间修改暂存区，防止并发覆写
        lock_holder = f"stage_checkpoint@{os.getpid()}"
        if not acquire_index_lock(lock_holder, ttl=30, force=False):
            from scripts.governance.index_lock import get_lock_info as _gli
            _info = _gli()
            _holder = _info.get("holder", "?")
            _remaining = _info.get("remaining_seconds", "?")
            print(f"[stage_allowed_checkpoint] ❌ index lock held by {_holder} ({_remaining}s), aborting")
            from scripts.hooks.compass import format_and_write
            format_and_write(
                "CP-011",
                f"index 排他锁被 {_holder} 持有（剩余 {_remaining}s）",
                f"等待 {_remaining}s 后重试，或用 safe_commit.py 原子化提交",
                ["scripts/governance/index_lock.py", "AGENTS.md §5.4"],
            )
            return 2
        try:
            _unstage_paths(staged_held_paths)
            _stage_paths(allowed_paths)
        finally:
            release_index_lock(reason="stage_checkpoint_done")

    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        action = "would stage" if args.dry_run else "staged"
        print(
            f"[stage_allowed_checkpoint] {action} {len(allowed_paths)} allowed path(s); "
            f"held {len(held_paths)} runtime/review/foreign path(s); "
            f"unstaged {len(staged_held_paths)} staged held path(s)."
        )
        for item in plan["blocked"][:12]:
            print(f"  hold(runtime): {item['path']} ({item['reason']})")
        for item in plan["review"][:12]:
            print(f"  hold(review): {item['path']} ({item['reason']})")
        for item in plan["foreign"][:12]:
            print(f"  hold(foreign): {item['path']} ({item['reason']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
