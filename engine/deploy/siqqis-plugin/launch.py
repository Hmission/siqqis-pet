"""siqqis life service launcher (host-agnostic wrapper).

Internal engine codename may appear in code; user-facing surfaces use siqqis.
This wrapper does not build IDE capabilities; it only starts the life service.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "siqqis_core" / "src"))
sys.path.insert(0, str(ROOT))


def main() -> None:
    from siqqis_core.api.serve import main as serve_main

    sys.argv = ["siqqis", "serve", "--port", "8888"]
    serve_main()


if __name__ == "__main__":
    main()