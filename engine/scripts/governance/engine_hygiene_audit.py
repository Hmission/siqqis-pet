#!/usr/bin/env python3
"""W4 · 抽样引擎卫生巡检 — primary_doc + truth_sources 存在性 + SSOT 状态

计划抽样（默认）: eng-love, eng-api-dispatcher, eng-711-maturity,
  eng-orrery-thinking, eng-distillation

机读: docs/platform/ENGINE_CODEX_INDEX.md ENGINE-CODEX 表

出: data/_governance/engine_hygiene_audit_20260520.json（可审快照 · 路径可用 --out 改）

无 LLM。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
_CODEX_PATH = ROOT / "docs" / "platform" / "ENGINE_CODEX_INDEX.md"
_MARK_START = "<!-- ENGINE-CODEX:START -->"
_MARK_END = "<!-- ENGINE-CODEX:END -->"
_DEFAULT_ENGINES = [
    "eng-love",
    "eng-api-dispatcher",
    "eng-711-maturity",
    "eng-orrery-thinking",
    "eng-distillation",
]
_DEFAULT_OUT = ROOT / "data" / "_governance" / "engine_hygiene_audit_20260520.json"


def _parse_codex_table(text: str) -> List[Dict[str, str]]:
    if _MARK_START not in text or _MARK_END not in text:
        raise ValueError("ENGINE-CODEX markers missing in ENGINE_CODEX_INDEX.md")
    block = text.split(_MARK_START, 1)[1].split(_MARK_END, 1)[0]
    rows: List[Dict[str, str]] = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        if re.match(r"^\|\s*[-:]+\|", line):
            continue
        cells = [c.strip() for c in line.split("|")]
        cells = [c for c in cells if c]
        if len(cells) < 7:
            continue
        if cells[0].lower() == "engine_codex_id":
            continue
        rows.append(
            {
                "engine_codex_id": cells[0],
                "primary_doc": cells[4],
                "truth_sources": cells[5],
            }
        )
    return rows


def _read_doc_status(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:8000]
    except OSError:
        return None
    m = re.search(r"^status:\s*(\S+)", head, re.MULTILINE) or re.search(
        r"^---.*?^status:\s*(\S+)", head, re.DOTALL | re.MULTILINE
    )
    if m:
        return m.group(1).strip().strip('"').strip("'")
    return "unknown_no_frontmatter"


def _truth_path_exists(root: Path, rel: str) -> Tuple[bool, str]:
    rel = rel.strip()
    if not rel or rel in ("—", "-", "N/A", "n/a"):
        return True, "emdash_skip"
    p = root / rel
    if p.is_file():
        return True, "file"
    if p.is_dir():
        return True, "dir"
    if rel.endswith(("/", "\\")) and (root / rel.rstrip("/\\")).is_dir():
        return True, "dir_trailing_slash"
    return False, "missing"


def _audit_engine(row: Dict[str, str], root: Path) -> Dict[str, Any]:
    eid = row["engine_codex_id"]
    pdoc = row["primary_doc"].strip()
    ts_raw = row.get("truth_sources", "").strip()
    primary = root / pdoc
    doc_status = _read_doc_status(primary) if primary.is_file() else None
    out: Dict[str, Any] = {
        "engine_codex_id": eid,
        "primary_doc": pdoc,
        "primary_doc_exists": primary.is_file(),
        "doc_status": doc_status,
        "doc_status_ok": doc_status == "active" if doc_status else False,
        "truth_sources": ts_raw,
        "truth_source_checks": [],
    }
    parts = [p.strip() for p in ts_raw.split(";") if p.strip()]
    for part in parts:
        ok, kind = _truth_path_exists(root, part)
        out["truth_source_checks"].append({"path": part, "exists": ok, "kind": kind})
    chk = out["truth_source_checks"]
    out["all_truth_ok"] = (not bool(chk)) or all(t["exists"] for t in chk)
    if primary.is_file():
        st = out["doc_status"]
        out["doc_status_ok"] = st == "active"
    return out


def run_audit(
    *,
    engine_ids: List[str],
    root: Path = ROOT,
) -> Dict[str, Any]:
    text = (root / "docs" / "platform" / "ENGINE_CODEX_INDEX.md").read_text(encoding="utf-8", errors="replace")
    rows = {r["engine_codex_id"]: r for r in _parse_codex_table(text)}
    now = _dt.datetime.now(tz=_dt.timezone.utc).replace(microsecond=0)
    out_rows: List[Dict[str, Any]] = []
    for eid in engine_ids:
        if eid not in rows:
            out_rows.append(
                {
                    "engine_codex_id": eid,
                    "error": "not_in_codex",
                }
            )
            continue
        out_rows.append(_audit_engine(rows[eid], root))
    return {
        "schema": "engine_hygiene_audit_v1",
        "generated_at_utc": now.isoformat().replace("+00:00", "Z"),
        "root": str(root).replace("\\", "/"),
        "sample_engine_ids": engine_ids,
        "engines": out_rows,
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--out",
        type=Path,
        default=_DEFAULT_OUT,
        help="JSON output path",
    )
    p.add_argument(
        "--engines",
        type=str,
        default=",".join(_DEFAULT_ENGINES),
        help="Comma-separated engine_codex_id list",
    )
    args = p.parse_args(list(argv) if argv is not None else None)
    eids = [s.strip() for s in str(args.engines).split(",") if s.strip()]
    data = run_audit(engine_ids=eids)
    out_path: Path = args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(out_path.as_posix())
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
