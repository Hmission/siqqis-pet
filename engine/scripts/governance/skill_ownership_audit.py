#!/usr/bin/env python3
"""W15 · .cursor/skills 归属 eng-* 审计

扫各 SKILL.md 前 50 行是否含 `owned-by` 与 `eng-` 引擎 id · 无则记为孤儿。

产出: data/skill_library/ownership_audit.json
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / ".cursor" / "skills"
OUT = ROOT / "data" / "skill_library" / "ownership_audit.json"

_ENG = re.compile(r"\b(eng-[\w-]+)\b")


def _owner_from_text(head: str) -> str | None:
    for line in head.splitlines():
        lo = line.lower()
        if "owned-by" not in lo and "owned by" not in lo:
            continue
        m = _ENG.search(line)
        if m:
            return m.group(1)
    return None


def audit() -> Dict[str, Any]:
    by_engine: Dict[str, List[str]] = {}
    orphans: List[Dict[str, str]] = []
    total = 0
    if not SKILLS.exists():
        return {
            "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
            "total_skills": 0,
            "with_owner": 0,
            "orphan_count": 0,
            "by_engine": {},
            "orphans": [],
        }

    for sk in sorted(SKILLS.rglob("SKILL.md")):
        if "_RETIRED_" in str(sk):
            continue
        try:
            text = sk.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        head = "\n".join(text.splitlines()[:50])
        slug = sk.parent.name
        total += 1
        own = _owner_from_text(head)
        if own:
            by_engine.setdefault(own, []).append(slug)
        else:
            try:
                rel = str(sk.relative_to(ROOT)).replace("\\", "/")
            except ValueError:
                rel = str(sk)
            orphans.append({"slug": slug, "path": rel})

    with_owner = total - len(orphans)
    return {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "total_skills": total,
        "with_owner": with_owner,
        "orphan_count": len(orphans),
        "by_engine": {k: sorted(v) for k, v in sorted(by_engine.items())},
        "orphans": sorted(orphans, key=lambda x: x["slug"]),
    }


def write_audit(data: Dict[str, Any] | None = None) -> Path:
    data = data if data is not None else audit()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return OUT


def _cli() -> int:
    ap = argparse.ArgumentParser(description="Skill ownership audit")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    d = audit()
    if args.dry_run:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    p = write_audit(d)
    print(f"[skill_ownership_audit] total={d['total_skills']} orphan={d['orphan_count']} → {p}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
