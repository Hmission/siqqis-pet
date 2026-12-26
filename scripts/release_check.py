"""siqqis release gate — one command to rule them all.

Runs, in order (any failure => exit 1):
  1. version consistency  (.version / manifest / CHANGELOG / README)
  2. tests                (unittest discover -s tests)
  3. worktree clean       (git status --porcelain)
  4. payload scope        (install dry-run = release payload scope)
  5. purity               (scan_purity default user-facing gate)
  6. payload audit        (audit_payload hard gate on staged payload)
  7. release dry-run      (release.py --json, no output files)

This is the single gate invoked by CI (when a remote exists) and by hand
before tagging. Use --json for machine-readable output.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(cmd: list[str], *, cwd: Path = ROOT, timeout: int = 300) -> tuple[int, str]:
    r = subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    return r.returncode, (r.stdout + r.stderr).strip()


def check_version() -> tuple[bool, str]:
    ver = (ROOT / ".version").read_text(encoding="utf-8").strip()
    mani = json.loads((ROOT / "siqqis.plugin.json").read_text(encoding="utf-8"))["version"]
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8")).get("version", "(none)")
    ch = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^##\s+\[(\d+\.\d+\.\d+)\]", ch, re.MULTILINE)
    changelog = m.group(1) if m else "(none)"
    ok = ver == mani == pkg == changelog
    detail = f".version={ver} manifest={mani} package.json={pkg} CHANGELOG={changelog}"
    return ok, detail


def check_tests() -> tuple[bool, str]:
    code, out = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"])
    return code == 0, out.splitlines()[-1] if out else "ok"


def check_clean() -> tuple[bool, str]:
    code, out = _run(["git", "status", "--porcelain"])
    if code != 0:
        return False, out
    dirty = [l for l in out.splitlines() if l.strip()]
    return not dirty, "clean" if not dirty else "\n".join(dirty[:10])


def check_payload_scope() -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="siqqis-check-") as tmp:
        code, out = _run([
            sys.executable, str(ROOT / "install.py"), "--host", "generic",
            "--target", str(Path(tmp) / "probe"), "--dry-run", "--json",
        ])
    if code != 0:
        return False, out
    try:
        d = json.loads(out)
    except Exception:
        return False, out
    return d.get("ok") and d.get("files", 0) > 0, f"files={d.get('files')} bytes={d.get('bytes')}"


def check_purity() -> tuple[bool, str]:
    code, out = _run([sys.executable, str(ROOT / "scan_purity.py"), "--include-engine"])
    return code == 0, out.splitlines()[-1] if out else "ok"


def check_audit() -> tuple[bool, str]:
    sys.path.insert(0, str(ROOT / "scripts"))
    import payload_scope

    with tempfile.TemporaryDirectory(prefix="siqqis-audit-") as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        for src, rel in payload_scope.iter_payload(ROOT):
            dest = stage / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        code, out = _run([
            sys.executable, str(ROOT / "scripts" / "audit_payload.py"),
            "--root", str(stage), "--json",
        ])
    if code != 0:
        try:
            d = json.loads(out)
            return False, f"hard leaks: {len(d.get('hard_fail', []))}"
        except Exception:
            return False, out
    return True, out.splitlines()[-1] if out else "ok"


def check_release() -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="siqqis-relchk-") as tmp:
        code, out = _run([
            sys.executable, str(ROOT / "scripts" / "release.py"),
            "--out", str(Path(tmp) / "dist"), "--json",
        ])
    if code != 0:
        return False, out
    try:
        d = json.loads(out)
    except Exception:
        return False, out
    return d.get("releasable") is True, f"sha256={d.get('sha256', '')[:16]} files={d.get('files')}"


CHECKS = [
    ("version", check_version),
    ("tests", check_tests),
    ("worktree", check_clean),
    ("payload-scope", check_payload_scope),
    ("purity", check_purity),
    ("payload-audit", check_audit),
    ("release", check_release),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="siqqis release check gate")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    results = []
    all_ok = True
    for name, fn in CHECKS:
        try:
            ok, detail = fn()
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        results.append({"check": name, "ok": ok, "detail": detail})
        if not ok:
            all_ok = False

    if args.json:
        print(json.dumps({"ok": all_ok, "checks": results}, ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "OK" if r["ok"] else "FAIL"
            print(f"[{mark}] {r['check']}: {r['detail']}")
        print(f"release_check: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())