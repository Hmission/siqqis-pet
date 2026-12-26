"""Audit context cost-chain closure and tracked tails."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MANIFEST_PATH = BASE_DIR / "config" / "context_bootstrap_manifest.json"
TAIL_DOC = BASE_DIR / "docs" / "platform" / "SIQQIS_CONTEXT_COST_CHAIN_TAIL_CLOSURE_20260502.md"


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(BASE_DIR)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _git_status_count() -> int:
    try:
        proc = subprocess.run(
            ["git", "status", "--short"],
            cwd=BASE_DIR,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        return len([line for line in proc.stdout.splitlines() if line.strip()])
    except Exception:
        return -1


def audit_tail_closure() -> dict[str, Any]:
    manifest = _load_json(MANIFEST_PATH)
    diagnostics = manifest.get("diagnostics") or {}
    required_diags = {
        "context_cost_report",
        "agents_manifest_contract",
        "tail_closure_audit",
    }
    missing_diags = sorted(required_diags - set(diagnostics))
    tail_text = TAIL_DOC.read_text(encoding="utf-8") if TAIL_DOC.exists() else ""
    expected_tails = [
        "non_cursor_host_adapter_contract",
        "git_concurrent_index_pollution_cleanup",
    ]
    missing_tails = [tail for tail in expected_tails if tail not in tail_text]
    dirty_count = _git_status_count()
    errors: list[str] = []
    if missing_diags:
        errors.append("missing diagnostics: " + ", ".join(missing_diags))
    if not TAIL_DOC.exists():
        errors.append("tail closure doc missing")
    if missing_tails:
        errors.append("tail doc missing tails: " + ", ".join(missing_tails))
    return {
        "ok": not errors,
        "status": "closed_with_tracked_tails" if not errors else "open",
        "manifest": _rel(MANIFEST_PATH),
        "tail_doc": _rel(TAIL_DOC),
        "tracked_tails": expected_tails,
        "dirty_worktree_count": dirty_count,
        "dirty_worktree_policy": "tracked_only_do_not_auto_clean",
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit context cost-chain tail closure")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()
    result = audit_tail_closure()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"{'OK' if result['ok'] else 'FAIL'} {result['status']} "
            f"tails={len(result['tracked_tails'])} dirty={result['dirty_worktree_count']}"
        )
        for error in result["errors"]:
            print(f"- {error}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
