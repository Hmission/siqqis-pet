# -*- coding: utf-8 -*-
"""
Git 提交链路 advisory 落盘（不阻断 commit）。

写入 data/_governance/git_advisory/YYYY-MM-DD.jsonl，与 pre_commit 硬闸解耦，供集中治理与收件箱对账。

SSOT 指针：docs/platform/GIT_MULTIDIMENSIONAL_GOVERNANCE_SOP.md
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_BASE = Path(__file__).resolve().parent.parent.parent
_ADVISORY_DIR = _BASE / "data" / "_governance" / "git_advisory"


def record_advisory(
    kind: str,
    severity: str,
    message: str,
    *,
    path: str | None = None,
    extra: dict[str, Any] | None = None,
) -> Path | None:
    """
    追加一条 advisory 记录。失败时静默，避免拖垮 pre-commit。

    severity 建议: info | warn | debt（债务队列，不阻断提交）
    """
    try:
        _ADVISORY_DIR.mkdir(parents=True, exist_ok=True)
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out = _ADVISORY_DIR / f"{day}.jsonl"
        rec: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "kind": kind,
            "severity": severity,
            "message": message,
            "path": path,
            "dws_session": (os.environ.get("DWS_SESSION") or "").strip() or None,
        }
        if extra:
            rec["extra"] = extra
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return out
    except Exception:
        return None
