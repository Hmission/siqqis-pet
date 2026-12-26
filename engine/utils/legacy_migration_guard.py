"""Guards for historical one-off workflow migration scripts."""
from __future__ import annotations

import sys
from pathlib import Path

LEGACY_MIGRATION_FLAG = "--execute-legacy-migration"
LEGACY_PIPELINE_SCRIPT_PREFIX = "plana_v2_fix_"


def is_legacy_pipeline_migration_write_blocked(argv: list[str] | None = None) -> bool:
    """Return True when a migrated saved-workflow patch script tries to write by default."""
    args = list(sys.argv if argv is None else argv)
    script_name = Path(args[0]).name if args else ""
    return script_name.startswith(LEGACY_PIPELINE_SCRIPT_PREFIX) and LEGACY_MIGRATION_FLAG not in args


def legacy_pipeline_migration_refusal(source: str = "") -> str:
    suffix = f" source={source}" if source else ""
    return (
        "Legacy pipeline migration writes are quarantined. "
        f"Use regenerated pipeline contracts first; pass {LEGACY_MIGRATION_FLAG} only for explicit archaeology."
        f"{suffix}"
    )
