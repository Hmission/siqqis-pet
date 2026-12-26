"""Compat shim → siqqis_core/src/siqqis_core/scripts/governance/build_starmap_projection.py (siqqis_core-boundary)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "governance" / "build_starmap_projection.py"


def main() -> int:
    # 【必传 argv】旧写法不带 *sys.argv[1:]，「我给了 --allow-shrink」与「没给」在
    # 两个入口上同形 · 姊妹 shim starmap_query.py 本来就是转发的 · 此处补齐。
    return subprocess.call([sys.executable, str(TARGET), *sys.argv[1:]], cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
