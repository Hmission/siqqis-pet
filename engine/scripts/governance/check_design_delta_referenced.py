#!/usr/bin/env python3
"""CLI：设计先行 SOP · 设计溯源门禁（提交说明或设计工件）。

SSOT: docs/engine/SOP_DESIGN_FIRST.md
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.governance.design_first_gates import main_commit_ref  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main_commit_ref())
