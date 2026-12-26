#!/usr/bin/env python3
"""Verify staged files exactly match a declared concurrent commit scope."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[2]
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def normalize_path(path: str) -> str:
    return path.strip().strip('"').strip("'").replace("\\", "/")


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


def read_expected_paths(paths: Iterable[str], expected_file: str | None = None) -> list[str]:
    values = [normalize_path(path) for path in paths if normalize_path(path)]
    if expected_file:
        file_path = Path(expected_file)
        if not file_path.is_absolute():
            file_path = ROOT / file_path
        raw = file_path.read_text(encoding="utf-8")
        if file_path.suffix.lower() == ".json":
            data = json.loads(raw)
            if isinstance(data, dict):
                items = data.get("expected_paths") or data.get("paths") or []
            else:
                items = data
            values.extend(normalize_path(str(item)) for item in items if normalize_path(str(item)))
        else:
            values.extend(normalize_path(line) for line in raw.splitlines() if normalize_path(line))
    return sorted(set(values))


def get_staged_paths() -> list[str]:
    result = _run_git(["diff", "--cached", "--name-only", "--diff-filter=ACMRTUXB"])
    return sorted({normalize_path(line) for line in result.stdout.splitlines() if normalize_path(line)})


def verify_scoped_commit(expected_paths: list[str], staged_paths: list[str] | None = None) -> dict[str, object]:
    staged = sorted(set(staged_paths if staged_paths is not None else get_staged_paths()))
    expected = sorted(set(expected_paths))
    extra = [path for path in staged if path not in expected]
    missing = [path for path in expected if path not in staged]
    return {
        "ok": not extra and not missing and bool(expected),
        "expected_count": len(expected),
        "staged_count": len(staged),
        "expected_paths": expected,
        "staged_paths": staged,
        "extra_staged": extra,
        "missing_staged": missing,
        "policy": "staged_paths_must_equal_expected_paths",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify staged paths exactly match expected concurrent commit scope.")
    parser.add_argument("--expected", nargs="*", default=[], help="Expected paths for this window's commit")
    parser.add_argument("--expected-file", help="File containing expected paths as JSON or newline list")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    expected = read_expected_paths(args.expected, args.expected_file)
    result = verify_scoped_commit(expected)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "OK" if result["ok"] else "FAIL"
        print(
            f"{status} scoped_commit expected={result['expected_count']} "
            f"staged={result['staged_count']} extra={len(result['extra_staged'])} "
            f"missing={len(result['missing_staged'])}"
        )
        for path in result["extra_staged"][:20]:
            print(f"  extra_staged: {path}")
        for path in result["missing_staged"][:20]:
            print(f"  missing_staged: {path}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
