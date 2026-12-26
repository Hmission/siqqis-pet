"""siqqis plugin pack purity gate.

User-facing surfaces must carry zero internal engine codename, zero mother-repo
absolute paths, zero secrets/private files. Internal .py code may import the
engine codename; binary mirrors (.gz) are skipped.
"""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
SKIP_SUFFIX = {".py", ".gz", ".pyc", ".png", ".ico", ".jpg", ".woff", ".woff2"}
FORBIDDEN = ["SIQQIS_CORE", "<母仓>", "<母仓>", "C:\\Users", "C:/Users", "OneTakeMVP"]
SECRET_MARKERS = [".env", ".keystore", "google-services.json", "id_rsa", ".pem"]


def scan() -> list:
    hits = []
    for path in sorted(PLUGIN_DIR.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts:
            continue
        name = path.name.lower()
        if any(marker in name for marker in SECRET_MARKERS):
            hits.append((str(path.relative_to(PLUGIN_DIR)), "secret-file"))
        if path.suffix in SKIP_SUFFIX:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for token in FORBIDDEN:
            if token in text:
                hits.append((str(path.relative_to(PLUGIN_DIR)), token))
    return hits


def main() -> int:
    hits = scan()
    if hits:
        for rel, token in hits:
            print(f"PURITY FAIL: {rel} :: {token}")
        return 1
    print("purity ok: zero internal codename / mother-repo path / secret residue")
    return 0


if __name__ == "__main__":
    sys.exit(main())