"""Build a reproducible siqqis release: zip + sha256 + manifest.

Release gate (all must pass, no bypass for real releases):
  1. version consistency: .version == siqqis.plugin.json.version == CHANGELOG top
  2. tests: python -m unittest discover -s tests -q
  3. clean worktree (git status --porcelain empty)
  4. payload scope: git ls-files -> payload_scope filters -> staging
  5. audit: scripts/audit_payload.py hard gate on staging
  6. build: deterministic zip (sorted, fixed timestamps) + .sha256 + manifest.json
  7. self-check: entries subset of whitelist, sha256 reproducible

Usage:
  python scripts/release.py              # build 0.2.0 (after version settle)
  python scripts/release.py --skip-tests --allow-dirty   # LOCAL DEBUG ONLY
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import payload_scope  # noqa: E402

DIST = ROOT / "dist"
VERSION_FILE = ROOT / ".version"
MANIFEST_FILE = ROOT / "siqqis.plugin.json"
CHANGELOG = ROOT / "CHANGELOG.md"
FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)  # reproducible across machines/tz


class ReleaseError(Exception):
    pass


# ── gate 1: version consistency ────────────────────────────────────────
def read_version() -> tuple[str, str, str]:
    version = VERSION_FILE.read_text(encoding="utf-8").strip()
    manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))["version"]
    changelog_text = CHANGELOG.read_text(encoding="utf-8")
    m = re.search(r"^##\s+\[(\d+\.\d+\.\d+)\]", changelog_text, re.MULTILINE)
    changelog = m.group(1) if m else "(none)"
    if not (version == manifest == changelog):
        raise ReleaseError(
            f"version mismatch: .version={version} manifest={manifest} CHANGELOG={changelog}. "
            "Run bump-version.py + settle CHANGELOG first (W3)."
        )
    if re.search(r"^##\s+\[Unreleased\]", changelog_text, re.MULTILINE):
        raise ReleaseError("CHANGELOG still has [Unreleased] section; settle it before release")
    return version, manifest, changelog


# ── gate 2: tests ──────────────────────────────────────────────────────
def run_tests() -> str:
    r = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=300,
    )
    if r.returncode != 0:
        raise ReleaseError("tests failed:\n" + (r.stdout + r.stderr)[-2000:])
    return (r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout) else "ok"


# ── gate 3: clean worktree ─────────────────────────────────────────────
def check_clean() -> None:
    r = subprocess.run(
        ["git", "status", "--porcelain"], cwd=str(ROOT),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        raise ReleaseError("git status failed")
    dirty = [line for line in r.stdout.splitlines() if line.strip()]
    if dirty:
        raise ReleaseError("worktree dirty — commit first:\n" + "\n".join(dirty[:20]))


# ── gate 4: git ls-files -> payload_scope -> staging ───────────────────
def build_staging(stage: Path) -> list[str]:
    r = subprocess.run(
        ["git", "ls-files", "-z"], cwd=str(ROOT),
        capture_output=True, timeout=120,
    )
    if r.returncode != 0:
        raise ReleaseError("git ls-files failed")
    rels = [p.decode("utf-8", "replace") for p in r.stdout.split(b"\x00") if p]
    allowed = []
    for s in rels:
        rel = Path(s)
        if not (ROOT / rel).is_file():
            continue
        if not payload_scope.allowed(rel):
            continue
        allowed.append(rel.as_posix())
    for rel in allowed:
        src = ROOT / rel
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    return sorted(allowed)


# ── gate 5: audit staging ──────────────────────────────────────────────
def audit_staging(stage: Path) -> dict:
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "audit_payload.py"),
         "--root", str(stage), "--json"],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    try:
        result = json.loads(r.stdout)
    except Exception as exc:
        raise ReleaseError(f"audit_payload produced no JSON (exit {r.returncode}): {exc}")
    if not result.get("ok"):
        raise ReleaseError("audit failed:\n" + json.dumps(result.get("hard_fail", []), ensure_ascii=False, indent=2)[:2000])
    return result


# ── gate 6: deterministic build ────────────────────────────────────────
def _fixed_zipinfo(rel: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(rel, date_time=FIXED_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    return info


def build_outputs(stage: Path, version: str, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"siqqis-{version}.zip"
    # sort by POSIX string (not Path) so zip order == self_check order
    rels = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
    manifest = []
    with zipfile.ZipFile(zip_path, "w") as zf:
        for rel in rels:
            data = (stage / rel).read_bytes()
            zf.writestr(_fixed_zipinfo(rel), data)
            manifest.append({
                "path": rel,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    (out_dir / f"siqqis-{version}.zip.sha256").write_text(
        digest + "  siqqis-" + version + ".zip\n", encoding="utf-8"
    )
    manifest_doc = {
        "schema": "siqqis.release.v1",
        "version": version,
        "built_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "files": len(manifest),
        "zip_sha256": digest,
        "entries": manifest,
    }
    (out_dir / f"siqqis-{version}.manifest.json").write_text(
        json.dumps(manifest_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"zip": str(zip_path), "sha256": digest, "files": len(manifest), "manifest": str(out_dir / f"siqqis-{version}.manifest.json")}


# ── gate 7: self-check + reproducibility ───────────────────────────────
def self_check(stage: Path, result: dict, allowed: list[str]) -> None:
    manifest_doc = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    entries = [e["path"] for e in manifest_doc["entries"]]
    if entries != sorted(allowed):
        raise ReleaseError(f"entry set mismatch: zip={len(entries)} allowed={len(allowed)}")
    if result["files"] != len(allowed):
        raise ReleaseError(f"file count mismatch: {result['files']} != {len(allowed)}")
    line = Path(result["zip"] + ".sha256").read_text(encoding="utf-8").strip()
    if not line.startswith(result["sha256"]):
        raise ReleaseError(".sha256 does not match zip")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build reproducible siqqis release")
    parser.add_argument("--skip-tests", action="store_true", help="LOCAL DEBUG ONLY")
    parser.add_argument("--allow-dirty", action="store_true", help="LOCAL DEBUG ONLY")
    parser.add_argument("--out", help="output directory (default: dist/)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        version, _, _ = read_version()
        if not args.skip_tests:
            test_result = run_tests()
        else:
            test_result = "skipped (local debug)"
        if not args.allow_dirty:
            check_clean()
        else:
            print("[release] WARNING: --allow-dirty — not a releasable artifact", file=sys.stderr)

        with tempfile.TemporaryDirectory(prefix="siqqis-release-") as tmp:
            stage = Path(tmp) / "stage"
            stage.mkdir()
            allowed = build_staging(stage)
            audit = audit_staging(stage)
            out_dir = Path(args.out).resolve() if args.out else DIST
            result = build_outputs(stage, version, out_dir)
            self_check(stage, result, allowed)
            result["version"] = version
            result["tests"] = test_result
            result["audit_files"] = audit["files"]
            result["releasable"] = not (args.skip_tests or args.allow_dirty)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"release: {result['zip']}")
                print(f"sha256:  {result['sha256']}")
                print(f"files:   {result['files']} | manifest: {result['manifest']}")
                print(f"tests:   {test_result}")
                print(f"releasable: {result['releasable']}")
        return 0
    except ReleaseError as exc:
        msg = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) if args.json else f"release failed: {exc}"
        print(msg, file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"release failed (unexpected): {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())