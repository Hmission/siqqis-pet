"""siqqis plugin installer skeleton.

Validates the plugin manifest and resolves a host install target.
Does NOT build IDE capabilities. Unknown host fails fast and points to the
generic adapter docs (no silent fallback).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
MANIFEST = PLUGIN_DIR / "siqqis.plugin.json"

HOST_TARGETS = {
    "qoder": Path.home() / ".qoder" / "extensions" / "siqqis",
    "cursor": Path.home() / ".cursor" / "extensions" / "siqqis",
}


def load_manifest() -> dict:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if data.get("schema") != "siqqis.plugin.v1":
        raise ValueError(f"unsupported plugin schema: {data.get('schema')!r}")
    for key in ("name", "version", "license", "hosts", "entry"):
        if not data.get(key):
            raise ValueError(f"plugin manifest missing required field: {key}")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="siqqis plugin installer (skeleton)")
    parser.add_argument("--host", required=True, help="qoder | cursor | generic")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    manifest = load_manifest()
    if args.host not in manifest["hosts"]:
        print(f"unknown host: {args.host}; see {PLUGIN_DIR / 'adapters' / 'README.md'}", file=sys.stderr)
        return 2

    if args.host == "generic":
        print(f"generic host: follow {PLUGIN_DIR / 'adapters' / 'README.md'}")
        return 0

    target = HOST_TARGETS[args.host]
    print(f"host={args.host} target={target}")
    if args.dry_run:
        print("dry-run: no copy performed")
        return 0

    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"skeleton: copy plugin payload to {target} (payload packaging lands in P4)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())