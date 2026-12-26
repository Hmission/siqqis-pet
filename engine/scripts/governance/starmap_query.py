"""Compat shim → siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py (siqqis_core-boundary)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "governance" / "starmap_query.py"


def main() -> int:
    return subprocess.call([sys.executable, str(TARGET), *sys.argv[1:]], cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
