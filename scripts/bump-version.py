"""Bump .version (SSOT) and sync plugin manifest version."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / ".version"
MANIFEST = ROOT / "siqqis.plugin.json"
SEMVER = re.compile("^[0-9]+[.][0-9]+[.][0-9]+$")


def main() -> int:
    if len(sys.argv) != 2 or not SEMVER.match(sys.argv[1]):
        print("usage: bump-version.py <x.y.z>", file=sys.stderr)
        return 2
    version = sys.argv[1]
    VERSION_FILE.write_text(version + chr(10), encoding="utf-8")
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    data["version"] = version
    MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    pkg_file = ROOT / "package.json"
    if pkg_file.is_file():
        pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
        pkg["version"] = version
        pkg_file.write_text(json.dumps(pkg, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    print("bumped to " + version + " (.version + manifest + package.json)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())