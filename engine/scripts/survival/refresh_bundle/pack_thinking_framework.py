"""Pack data/thinking_framework/ into a mirror bundle for twin sync.

Usage (from repo root):
    python scripts/survival/refresh_bundle/pack_thinking_framework.py \
        [--version v0.2-sand-jar] \
        [--date 20260421] \
        [--include-runtime]

Outputs:
    scripts/survival/refresh_bundle/out/thinking_framework_bundle_<DATE>.tar.gz
    scripts/survival/refresh_bundle/out/thinking_framework_manifest_<DATE>.json

Design:
    - Read-only walk under data/thinking_framework/ (no mutation of source)
    - Default excludes runtime telemetry (*.jsonl) per REFRESH_BUNDLE_SOP §八
      ("不要把母体隐私文件进 bundle") unless --include-runtime is passed
    - Produces deterministic manifest (sorted, sha256 per file)
    - Does NOT push, NOT git add, NOT commit (caller's responsibility)
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import sys
import tarfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SRC_DIR = REPO_ROOT / "data" / "thinking_framework"
OUT_DIR = Path(__file__).resolve().parent / "out"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_files(include_runtime: bool) -> list[Path]:
    if not SRC_DIR.exists():
        raise SystemExit(f"[fatal] source not found: {SRC_DIR}")
    files: list[Path] = []
    for root, _dirs, fnames in os.walk(SRC_DIR):
        for name in fnames:
            p = Path(root) / name
            rel = p.relative_to(SRC_DIR)
            if not include_runtime and p.suffix == ".jsonl":
                continue
            if "__pycache__" in rel.parts:
                continue
            files.append(p)
    files.sort()
    return files


def build_manifest(files: list[Path], version: str, date_tag: str, bundle_path: Path) -> dict:
    entries = []
    total_bytes = 0
    for p in files:
        size = p.stat().st_size
        total_bytes += size
        entries.append(
            {
                "path": p.relative_to(REPO_ROOT).as_posix(),
                "bundle_path": p.relative_to(SRC_DIR).as_posix(),
                "sha256": sha256_of(p),
                "bytes": size,
                "mtime": _dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
            }
        )
    return {
        "bundle_name": "thinking_framework_mirror",
        "bundle_version": version,
        "date_tag": date_tag,
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_root": SRC_DIR.relative_to(REPO_ROOT).as_posix(),
        "artifact_name": bundle_path.name,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "packer": "scripts/survival/refresh_bundle/pack_thinking_framework.py",
        "packer_host": (
            os.environ.get("COMPUTERNAME") or os.uname().nodename
            if hasattr(os, "uname")
            else os.environ.get("COMPUTERNAME", "unknown")
        ),
        "files": entries,
    }


def pack(bundle_path: Path, files: list[Path], manifest_bundle_name: str) -> None:
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(bundle_path, "w:gz") as tar:
        for p in files:
            arcname = Path(manifest_bundle_name) / p.relative_to(SRC_DIR)
            tar.add(p, arcname=arcname.as_posix())


def main(argv: list[str]) -> int:
    today = _dt.date.today().strftime("%Y%m%d")
    ap = argparse.ArgumentParser(description="Pack thinking_framework mirror bundle (dry-run, no push)")
    ap.add_argument(
        "--version", default="v0.2-sand-jar", help="Semantic version tag for the bundle (default: v0.2-sand-jar)"
    )
    ap.add_argument("--date", default=today, help="Date tag, default today YYYYMMDD")
    ap.add_argument(
        "--include-runtime", action="store_true", help="Include *.jsonl runtime telemetry (default: excluded)"
    )
    args = ap.parse_args(argv)

    files = collect_files(args.include_runtime)
    if not files:
        print("[fatal] no files collected", file=sys.stderr)
        return 2

    bundle_name = f"thinking_framework_bundle_{args.date}"
    bundle_path = OUT_DIR / f"{bundle_name}.tar.gz"
    manifest_path = OUT_DIR / f"thinking_framework_manifest_{args.date}.json"

    pack(bundle_path, files, manifest_bundle_name=bundle_name)
    manifest = build_manifest(files, args.version, args.date, bundle_path)
    manifest["artifact_sha256"] = sha256_of(bundle_path)
    manifest["artifact_bytes"] = bundle_path.stat().st_size

    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[ok] bundle   -> {bundle_path} ({manifest['artifact_bytes']} B)")
    print(f"[ok] manifest -> {manifest_path}")
    print(f"[ok] files    = {manifest['file_count']}, total_bytes = {manifest['total_bytes']}")
    print(f"[ok] sha256   = {manifest['artifact_sha256'][:16]}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
