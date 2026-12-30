#!/usr/bin/env python3
"""Install the repository pre-commit gate: git config --local core.hooksPath .githooks.

Usage:
  python scripts/install_git_hooks.py [--root <repo>] [--dry-run] [--uninstall] [--json]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
for _s in (sys.stdout, sys.stderr):
    try:
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOOKS_PATH = ".githooks"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Install/uninstall repository git hooks (.githooks/pre-commit)")
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    report: dict = {"ok": False, "root": str(root), "dry_run": bool(args.dry_run)}

    if not (root / ".git").exists():
        report["error"] = "not a git repository (missing .git)"
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else report["error"], file=sys.stdout if args.json else sys.stderr)
        return 2
    if not args.uninstall and not (root / HOOKS_PATH / "pre-commit").is_file():
        report["error"] = f"missing {HOOKS_PATH}/pre-commit"
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else report["error"], file=sys.stdout if args.json else sys.stderr)
        return 2

    cur = _git(root, "config", "--local", "--get", "core.hooksPath")
    current = cur.stdout.strip() if cur.returncode == 0 else ""
    report["current_hooks_path"] = current

    if args.uninstall:
        action = ("unset", "core.hooksPath") if current == HOOKS_PATH else None
        report["target_hooks_path"] = ""
    else:
        action = ("set", HOOKS_PATH)
        report["target_hooks_path"] = HOOKS_PATH

    if args.dry_run:
        report.update({"ok": True, "would": "unset" if args.uninstall else "set"})
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else
              f"[install_git_hooks] dry-run: core.hooksPath {current!r} -> {report['target_hooks_path']!r}")
        return 0

    if action is None:
        report["ok"] = True
        report["noop"] = True
    elif action[0] == "set":
        r = _git(root, "config", "--local", "core.hooksPath", HOOKS_PATH)
        report["ok"] = r.returncode == 0
        if r.returncode != 0:
            report["error"] = (r.stdout + r.stderr).strip()[:300]
    else:
        r = _git(root, "config", "--local", "--unset", "core.hooksPath")
        report["ok"] = r.returncode in (0, 5)
        if r.returncode not in (0, 5):
            report["error"] = (r.stdout + r.stderr).strip()[:300]

    if report["ok"]:
        now = _git(root, "config", "--local", "--get", "core.hooksPath")
        report["installed_hooks_path"] = now.stdout.strip() if now.returncode == 0 else ""
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else
          (f"[install_git_hooks] core.hooksPath={report.get('installed_hooks_path', '')!r}" if report["ok"] else f"[install_git_hooks] FAIL: {report.get('error')}"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
