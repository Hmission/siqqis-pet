#!/usr/bin/env python3
"""doc_cross_ref_check.py - Document cross-reference integrity checker.

Scans all .md files' frontmatter and detects:
  1. Broken references (references/superseded_by target doc_id not found)
  2. Self-reference (doc references itself)
  3. Superseded consistency (status=superseded but no superseded_by)
  4. Non-standard status values
  5. Outdated D-FORMAT versions
  6. Redirect without target

Usage:
  python scripts/governance/doc_cross_ref_check.py
  python scripts/governance/doc_cross_ref_check.py --path docs/adr
  python scripts/governance/doc_cross_ref_check.py --severity error
  python scripts/governance/doc_cross_ref_check.py --json
"""

from __future__ import annotations

import argparse, json, re, subprocess, sys
from pathlib import Path
from collections import defaultdict
from datetime import date

ROOT = Path(__file__).resolve().parent.parent.parent
STANDARD_STATUS = frozenset(
    ["draft","active","review","approved","superseded","deprecated",
     "archived","redirect","planning","experimental","retired"])


def _parse_frontmatter(filepath: str) -> dict:
    meta = {}
    try:
        with open(filepath, "rb") as fh:
            raw = fh.read(20000)
    except IOError:
        return meta
    lines = raw.decode("utf-8", errors="replace").splitlines()
    # Skip D-FORMAT comment prefix
    start_idx = 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("<!-- D-FORMAT"):
            start_idx = i + 1
        elif s == "":
            continue
        elif s == "---":
            break
        else:
            break
    remaining = lines[start_idx:]
    if not remaining or remaining[0].strip() != "---":
        return meta
    fm_end = -1
    for i in range(1, len(remaining)):
        if remaining[i].strip() == "---":
            fm_end = i
            break
    if fm_end == -1:
        return meta
    for line in remaining[1:fm_end]:
        line = line.strip()
        if not line:
            continue
        kv = re.match(r"^(\w[\w_-]*):\s*(.+)$", line)
        if kv:
            key, value = kv.group(1), kv.group(2).strip()
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            if value.startswith("'") and value.endswith("'"):
                value = value[1:-1]
            if key in ("references", "superseded_by"):
                parts = [v.strip() for v in value.split(",") if v.strip()]
                cleaned = []
                for p in parts:
                    p = p.strip().lstrip("[").rstrip("]").strip().strip('"').strip("'")
                    if p:
                        cleaned.append(p)
                meta[key] = cleaned
            else:
                meta[key] = value
    # D-FORMAT in body
    for i in range(fm_end + 1, min(len(remaining), fm_end + 5)):
        if remaining[i].strip().startswith("<!-- D-FORMAT"):
            meta["d_format"] = remaining[i].strip().replace("<!-- ","").replace(" -->","")
            break
    return meta


def _scan_files(path_filter: str = "") -> list[str]:
    result = subprocess.run(["git","ls-files","*.md"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    files = [f.strip() for f in result.stdout.strip().split("\n") if f.strip()]
    if path_filter:
        files = [f for f in files if path_filter in f]
    return files


def _load_all_docs(path_filter: str = "") -> dict[str, dict]:
    docs = {}
    for filepath in _scan_files(path_filter):
        meta = _parse_frontmatter(filepath)
        did = meta.get("doc_id","")
        if did:
            docs[did] = {**meta, "_filepath": filepath}
    return docs


def check_cross_refs(docs: dict[str, dict], severity: str = "all") -> list[dict]:
    issues = []
    all_ids = set(docs.keys())
    for doc_id, meta in docs.items():
        fp = meta["_filepath"]
        st = meta.get("status","").lower()
        # 1. Non-standard status
        if st and st not in STANDARD_STATUS:
            issues.append({"severity":"error","category":"non_standard_status",
                "doc_id":doc_id,"filepath":fp,"message":f"Status '{st}' non-standard"})
        # 2. Broken references
        for ref in meta.get("references",[]):
            if ref == doc_id and st != "redirect":
                issues.append({"severity":"warning","category":"self_ref",
                    "doc_id":doc_id,"filepath":fp,"message":f"Self-reference: {ref}"})
            elif ref not in all_ids:
                issues.append({"severity":"error","category":"broken_ref",
                    "doc_id":doc_id,"filepath":fp,"message":f"Ref '{ref}' not found"})
        # 3. Broken superseded_by
        for sup in meta.get("superseded_by",[]):
            if sup not in all_ids:
                issues.append({"severity":"error","category":"broken_superseded_by",
                    "doc_id":doc_id,"filepath":fp,"message":f"superseded_by '{sup}' not found"})
        # 4. Superseded without superseded_by field
        if st == "superseded" and not meta.get("superseded_by"):
            issues.append({"severity":"warning","category":"superseded_no_field",
                "doc_id":doc_id,"filepath":fp,"message":"status=superseded but no superseded_by"})
        # 5. Redirect without references target
        if st == "redirect" and not meta.get("references"):
            issues.append({"severity":"warning","category":"redirect_no_target",
                "doc_id":doc_id,"filepath":fp,"message":"status=redirect but no references"})
        # 6. D-FORMAT version
        dfmt = meta.get("d_format","")
        if dfmt and dfmt != "D-FORMAT:v3":
            issues.append({"severity":"warning","category":"outdated_dformat",
                "doc_id":doc_id,"filepath":fp,"message":f"D-FORMAT '{dfmt}' (expected v3)"})
    # 7. Duplicate doc_id
    seen = defaultdict(list)
    for did, meta in docs.items():
        seen[did].append(meta["_filepath"])
    for did, paths in seen.items():
        if len(paths) > 1:
            issues.append({"severity":"error","category":"duplicate_doc_id",
                "doc_id":did,"filepath":paths[0],
                "message":f"doc_id '{did}' duplicated in {len(paths)} files",
                "paths":paths})
    if severity != "all":
        issues = [i for i in issues if i["severity"] == severity]
    return issues


def print_report(issues: list[dict], json_output: bool = False):
    if json_output:
        print(json.dumps(issues, indent=2, ensure_ascii=False))
        return
    by_cat = defaultdict(list)
    for i in issues:
        by_cat[i["category"]].append(i)
    errs = sum(1 for i in issues if i["severity"]=="error")
    warns = sum(1 for i in issues if i["severity"]=="warning")
    infos = sum(1 for i in issues if i["severity"]=="info")
    print(f"\n=== Cross-Ref Check Report ===")
    print(f"Total: {len(issues)} | Errors: {errs} | Warnings: {warns} | Info: {infos}")
    for cat, cat_issues in sorted(by_cat.items()):
        print(f"\n-- {cat} ({len(cat_issues)}) --")
        for issue in cat_issues[:10]:
            sev = issue["severity"].upper()
            did = issue.get("doc_id","?")
            msg = issue["message"]
            print(f"  [{sev}] {did}: {msg}")
        if len(cat_issues) > 10:
            print(f"  ... +{len(cat_issues)-10} more")
    if errs:
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Document cross-reference checker")
    parser.add_argument("--path", default="", help="Path filter")
    parser.add_argument("--severity", default="all", choices=["error","warning","info","all"])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    docs = _load_all_docs(args.path)
    print(f"Loaded {len(docs)} documents with frontmatter")
    issues = check_cross_refs(docs, args.severity)
    print_report(issues, args.json)


if __name__ == "__main__":
    main()
