"""Compat shim → siqqis_core/src/siqqis_core/scripts/governance/check_starmap_bidirectional_alignment.py (siqqis_core-boundary)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "governance" / "check_starmap_bidirectional_alignment.py"


def main() -> int:
    # 【必传 argv】与姊妹 shim starmap_query.py 同口径：不转发参数会把
    # 「我带了旗标」与「没带」做成同形·旗标失效还不报错。
    return subprocess.call([sys.executable, str(TARGET), *sys.argv[1:]], cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
