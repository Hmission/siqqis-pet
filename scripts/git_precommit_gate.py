#!/usr/bin/env python3
"""Pre-commit gate for the single release repo (installed via scripts/install_git_hooks.py).

Checks:
  1. version consistency (.version == siqqis.plugin.json == package.json when present)
  2. scan_purity.py --include-engine (brand tokens + credential URLs)
  3. staged protected paths (.env* except examples, *.db, runtime/logs, private keys)

Escape hatch (emergency only): SIQQIS_SKIP_PRECOMMIT_GATE=1
"""

from __future__ import annotations

import argparse
import json
import os
import re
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
_PROTECTED_RX = re.compile(
    r"(?:^|/)(?:\.env(?:\..*)?|logs|_hot_data|runtime)(?:/|$)|\.(?:db|sqlite|sqlite3|pem|key)$",
    re.IGNORECASE,
)


def _staged(root: Path) -> list[str]:
    try:
        r = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(root), capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return []
        return [x.strip() for x in r.stdout.splitlines() if x.strip()]
    except Exception:
        return []


def _protected(rel: str) -> bool:
    name = Path(rel).name.lower()
    if name.endswith(".example"):
        return False
    if name.startswith(".env") or _PROTECTED_RX.search(rel.replace("\\", "/")):
        return True
    return False


def _version_check(root: Path) -> str | None:
    vals: dict[str, str] = {}
    vf = root / ".version"
    if vf.is_file():
        vals[".version"] = vf.read_text(encoding="utf-8").strip()
    for name, key in (("siqqis.plugin.json", "siqqis.plugin"), ("package.json", "package")):
        p = root / name
        if p.is_file():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if d.get("version"):
                    vals[key] = str(d["version"])
            except ValueError:
                return f"{name} 不是合法 JSON"
    if len(set(vals.values())) > 1:
        return "版本不一致: " + ", ".join(f"{k}={v}" for k, v in vals.items())
    return None


def _purity_check(root: Path) -> str | None:
    scanner = root / "scan_purity.py"
    if not scanner.is_file():
        return None
    try:
        r = subprocess.run(
            [sys.executable, str(scanner), "--include-engine"],
            cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
    except Exception as exc:
        return f"scan_purity 执行失败: {exc}"
    if r.returncode != 0:
        lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
        return "purity 未通过: " + (lines[-1] if lines else f"rc={r.returncode}")
    return None


def run(root: Path) -> dict:
    errors: list[str] = []
    checks: list[str] = []
    if os.environ.get("SIQQIS_SKIP_PRECOMMIT_GATE") == "1":
        print("[pre-commit] WARN: SIQQIS_SKIP_PRECOMMIT_GATE=1 已跳过全部门禁（仅限紧急）", file=sys.stderr)
        return {"ok": True, "skipped": True, "errors": []}
    ver = _version_check(root)
    checks.append("version")
    if ver:
        errors.append(ver)
    pur = _purity_check(root)
    checks.append("purity")
    if pur:
        errors.append(pur)
    staged = _staged(root)
    checks.append("protected-paths")
    bad = [p for p in staged if _protected(p)]
    if bad:
        errors.append("暂存区含受保护路径（运行数据/密钥/库）: " + ", ".join(bad[:10]))
    return {"ok": not errors, "skipped": False, "checks": checks, "staged": len(staged), "errors": errors}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="pre-commit gate")
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    result = run(root)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result.get("skipped"):
        pass
    elif result["ok"]:
        print("[pre-commit] ok: version + purity + protected-paths")
    else:
        for e in result["errors"]:
            print(f"[pre-commit] FAIL: {e}", file=sys.stderr)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
