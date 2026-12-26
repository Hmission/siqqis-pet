#!/usr/bin/env python3
"""
doc_stale_planner.py — 文档过期/陈旧检测与规划

扫描所有 .md 文件的 frontmatter，检测以下过期情况:
  1. planning 文档超过 max_days 天仍未升级为 active/approved → 建议标记 superseded
  2. active 文档超过 stale_days 天未更新 → 建议标记 review
  3. draft 文档超过 draft_days 天未更新 → 建议标记 deprecated 或归档
  4. summary 类型文档超过 90 天 → 建议标记 superseded

输出:
  - 过期文档列表（按严重程度排序）
  - 建议的 status 变更操作
  - 可选 --apply 自动执行变更（需确认）

Usage:
  python scripts/governance/doc_stale_planner.py                       # 检查全部
  python scripts/governance/doc_stale_planner.py --path docs/adr       # 指定路径
  python scripts/governance/doc_stale_planner.py --apply               # 自动应用变更
  python scripts/governance/doc_stale_planner.py --json                # JSON 输出

"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

# Thresholds (days)
PLANNING_MAX_DAYS = 60     # planning should not linger more than 60 days
ACTIVE_STALE_DAYS = 180    # active docs stale after 180 days without update
DRAFT_STALE_DAYS = 120     # draft docs stale after 120 days without update
SUMMARY_STALE_DAYS = 90    # summary docs stale after 90 days

STANDARD_STATUS = {
    "draft", "active", "review", "approved", "superseded",
    "deprecated", "archived", "redirect", "planning", "experimental", "retired",
}

# Status transitions for stale documents
STALE_TRANSITIONS = {
    "planning": "superseded",   # planning too old → superseded
    "active": "review",         # active stale → needs review
    "draft": "deprecated",      # draft stale → deprecated
}


class StaleDoc:
    """A document identified as stale with recommended action."""
    filepath: str
    doc_id: str
    current_status: str
    recommended_status: str
    days_old: int
    reason: str
    updated_date: str

    def to_dict(self) -> dict:
        return {
            "filepath": self.filepath,
            "doc_id": self.doc_id,
            "current_status": self.current_status,
            "recommended_status": self.recommended_status,
            "days_old": self.days_old,
            "reason": self.reason,
            "updated_date": self.updated_date,
        }


def _parse_frontmatter_simple(filepath: str) -> dict:
    """Parse essential frontmatter fields (CRLF-safe, D-FORMAT-aware)."""
    result = {
        "doc_id": "", "status": "", "type": "", "module": "",
        "updated": "", "created": "", "filepath": filepath,
    }
    try:
        with open(filepath, "rb") as fh:
            raw = fh.read(20000)
    except IOError:
        return result

    lines = raw.decode("utf-8", errors="replace").splitlines()

    # Skip D-FORMAT comment at start
    start_idx = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("<!-- D-FORMAT"):
            start_idx = i + 1
            continue
        elif stripped == "":
            continue
        elif stripped == "---":
            break
        else:
            break

    remaining = lines[start_idx:]
    if not remaining or remaining[0].strip() != "---":
        return result

    fm_end = -1
    for i in range(1, len(remaining)):
        if remaining[i].strip() == "---":
            fm_end = i
            break

    if fm_end == -1:
        return result

    fm_text = "\n".join(remaining[1:fm_end])

    for line in fm_text.split("\n"):
        line = line.strip()
        if not line:
            continue
        kv = re.match(r"^(\w[\w_-]+):\s*(.+)$", line)
        if kv:
            key, value = kv.group(1).strip(), kv.group(2).strip()
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            if value.startswith("'") and value.endswith("'"):
                value = value[1:-1]
            if key in result:
                result[key] = value

    return result


def _scan_files(path_filter: str = "") -> list[str]:
    """Get all tracked .md files."""
    proc = subprocess.run(["git", "ls-files", "*.md"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    files = [f.strip() for f in proc.stdout.strip().split("\n") if f.strip()]
    if path_filter:
        files = [f for f in files if path_filter in f]
    return files


def _parse_date(date_str: str) -> date | None:
    """Parse ISO date string to date object."""
    if not date_str:
        return None
    date_str = date_str.strip()
    # Handle various formats
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(date_str[:len(fmt)], fmt).date()
        except ValueError:
            continue
    return None


def detect_stale_docs(path_filter: str = "") -> list[StaleDoc]:
    """Detect stale documents and recommend status transitions."""
    today = date.today()
    files = _scan_files(path_filter)
    stale_docs: list[StaleDoc] = []

    for filepath in files:
        meta = _parse_frontmatter_simple(filepath)
        if not meta.get("doc_id"):
            continue

        status = meta.get("status", "").lower()
        if status not in STANDARD_STATUS:
            continue

        doc_type = meta.get("type", "").lower()
        updated_str = meta.get("updated", "")
        created_str = meta.get("created", "")

        # Use updated date if available, otherwise created date
        upd_date = _parse_date(updated_str)
        if not upd_date:
            upd_date = _parse_date(created_str)
        if not upd_date:
            continue

        days_old = (today - upd_date).days

        # Check 1: summary type documents > 90 days
        if doc_type in ("summary", "planning_summary", "retrospective") and days_old > SUMMARY_STALE_DAYS:
            sd = StaleDoc()
            sd.filepath = filepath
            sd.doc_id = meta["doc_id"]
            sd.current_status = status
            sd.recommended_status = "superseded"
            sd.days_old = days_old
            sd.reason = f"summary type doc {days_old}d old (> {SUMMARY_STALE_DAYS}d)"
            sd.updated_date = updated_str
            stale_docs.append(sd)
            continue

        # Check 2: planning documents > threshold
        if status == "planning" and days_old > PLANNING_MAX_DAYS:
            sd = StaleDoc()
            sd.filepath = filepath
            sd.doc_id = meta["doc_id"]
            sd.current_status = status
            sd.recommended_status = "superseded"
            sd.days_old = days_old
            sd.reason = f"planning doc {days_old}d old (> {PLANNING_MAX_DAYS}d)"
            sd.updated_date = updated_str
            stale_docs.append(sd)
            continue

        # Check 3: active documents stale
        if status == "active" and days_old > ACTIVE_STALE_DAYS:
            sd = StaleDoc()
            sd.filepath = filepath
            sd.doc_id = meta["doc_id"]
            sd.current_status = status
            sd.recommended_status = "review"
            sd.days_old = days_old
            sd.reason = f"active doc {days_old}d old without update (> {ACTIVE_STALE_DAYS}d)"
            sd.updated_date = updated_str
            stale_docs.append(sd)
            continue

        # Check 4: draft documents stale
        if status == "draft" and days_old > DRAFT_STALE_DAYS:
            sd = StaleDoc()
            sd.filepath = filepath
            sd.doc_id = meta["doc_id"]
            sd.current_status = status
            sd.recommended_status = "deprecated"
            sd.days_old = days_old
            sd.reason = f"draft doc {days_old}d old (> {DRAFT_STALE_DAYS}d)"
            sd.updated_date = updated_str
            stale_docs.append(sd)
            continue

    # Sort by severity: most stale first
    stale_docs.sort(key=lambda sd: -sd.days_old)
    return stale_docs


def apply_transitions(stale_docs: list[StaleDoc]) -> int:
    """Apply recommended status transitions to stale documents."""
    applied = 0
    for sd in stale_docs:
        try:
            with open(sd.filepath, "rb") as fh:
                raw = fh.read()
        except IOError:
            continue

        lines = raw.decode("utf-8", errors="replace").splitlines()

        # Find and update status in frontmatter
        fm_start = -1
        fm_end = -1
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped == "---":
                if fm_start == -1:
                    fm_start = i
                else:
                    fm_end = i
                    break

        if fm_start == -1 or fm_end == -1:
            continue

        # Find status line within frontmatter
        status_line_idx = -1
        for i in range(fm_start + 1, fm_end):
            if lines[i].strip().startswith("status:"):
                status_line_idx = i
                break

        if status_line_idx == -1:
            continue

        old_line = lines[status_line_idx]
        # Preserve indentation
        indent = old_line[:old_line.index("status:")]
        # Check if value was quoted
        old_val_part = old_line[old_line.index("status:") + len("status:"):].strip()
        if old_val_part.startswith('"'):
            new_line = f"{indent}status: \"{sd.recommended_status}\""
        else:
            new_line = f"{indent}status: {sd.recommended_status}"

        lines[status_line_idx] = new_line

        new_content = "\n".join(lines)
        # Preserve original line endings
        if "\r\n" in raw.decode("utf-8", errors="replace")[:500]:
            # Re-join with CRLF
            new_content = "\r\n".join(lines)

        with open(sd.filepath, "wb") as fh:
            fh.write(new_content.encode("utf-8"))

        applied += 1

    return applied


def main():
    parser = argparse.ArgumentParser(description="Document stale detection and planner")
    parser.add_argument("--path", default="", help="Filter by path prefix")
    parser.add_argument("--apply", action="store_true", help="Apply recommended transitions")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--planning-days", type=int, default=PLANNING_MAX_DAYS)
    parser.add_argument("--active-days", type=int, default=ACTIVE_STALE_DAYS)
    parser.add_argument("--draft-days", type=int, default=DRAFT_STALE_DAYS)
    args = parser.parse_args()

    stale_docs = detect_stale_docs(args.path)

    if args.json:
        print(json.dumps([sd.to_dict() for sd in stale_docs], indent=2))
        return

    print(f"\n=== Stale Document Report ===")
    print(f"Total stale documents: {len(stale_docs)}")

    for sd in stale_docs:
        print(f"  [{sd.current_status} -> {sd.recommended_status}] {sd.doc_id}")
        print(f"    {sd.reason}")
        print(f"    filepath: {sd.filepath}")

    if args.apply and stale_docs:
        print(f"\nApplying {len(stale_docs)} transitions...")
        applied = apply_transitions(stale_docs)
        print(f"Applied {applied} status transitions")
    elif stale_docs:
        print(f"\nTo apply these transitions, run with --apply flag")

    if not stale_docs:
        print("No stale documents found. All good!")


if __name__ == "__main__":
    main()
