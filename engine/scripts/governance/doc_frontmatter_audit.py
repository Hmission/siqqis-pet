"""文档 frontmatter 合规审计 — 只读检查，输出违规清单。

检查维度:
  1. 是否有 YAML frontmatter
  2. 必填字段: doc_id / module / type / status
  3. D-FORMAT:v3 标记
  4. status 枚举值合法性
  5. module 与目录路径一致性

Usage:
  python scripts/governance/doc_frontmatter_audit.py                # 全量审计
  python scripts/governance/doc_frontmatter_audit.py --csv out.csv  # 导出 CSV
  python scripts/governance/doc_frontmatter_audit.py --module platform  # 只查某模块
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_DOCS = _ROOT / "docs"

_REQUIRED = ("doc_id", "module", "type", "status")
_VALID_STATUSES = {
    "active", "archived", "deprecated", "draft", "superseded",
    "pending", "review", "stable", "legacy", "redirect",
}

_FM_FIELD_RE = re.compile(r"^([a-z_]+)\s*:\s*(.+)$", re.MULTILINE)


def parse_frontmatter(text: str) -> dict[str, str] | None:
    """解析 YAML frontmatter，返回字段字典。"""
    if not text.startswith("---"):
        return None
    end = text.find("---", 3)
    if end < 0:
        return None
    fm_text = text[3:end]
    fields = {}
    for m in _FM_FIELD_RE.finditer(fm_text):
        key = m.group(1).strip()
        val = m.group(2).strip().strip("'\"")
        fields[key] = val
    return fields


def has_dformat_marker(text: str) -> bool:
    """检查 frontmatter 后是否有 D-FORMAT:v3 标记。"""
    end = text.find("---", 3)
    if end < 0:
        return False
    return "D-FORMAT" in text[end + 3 : end + 100]


def audit_file(filepath: Path) -> list[dict]:
    """审计单个文件，返回问题列表。"""
    issues = []
    rel = filepath.relative_to(_ROOT)

    try:
        text = filepath.read_text(encoding="utf-8")
    except Exception as e:
        issues.append({"file": str(rel), "issue": "read_error", "detail": str(e)})
        return issues

    fm = parse_frontmatter(text)
    if fm is None:
        issues.append({"file": str(rel), "issue": "no_frontmatter", "detail": ""})
        return issues

    if not has_dformat_marker(text):
        issues.append({"file": str(rel), "issue": "no_dformat_marker", "detail": ""})

    for field in _REQUIRED:
        if field not in fm:
            issues.append({"file": str(rel), "issue": f"missing_{field}", "detail": ""})

    status = fm.get("status", "").lower()
    if status and status not in _VALID_STATUSES:
        issues.append({
            "file": str(rel),
            "issue": "invalid_status",
            "detail": status,
        })

    fm_module = fm.get("module", "")
    parent_dir = filepath.parent.name
    if fm_module and parent_dir != "docs" and fm_module != parent_dir:
        issues.append({
            "file": str(rel),
            "issue": "module_mismatch",
            "detail": f"fm={fm_module} dir={parent_dir}",
        })

    return issues


def main():
    ap = argparse.ArgumentParser(description="文档 frontmatter 合规审计")
    ap.add_argument("--csv", help="导出 CSV 到指定文件")
    ap.add_argument("--module", help="只审计指定子目录")
    args = ap.parse_args()

    scan_dir = _DOCS / args.module if args.module else _DOCS
    if not scan_dir.exists():
        print(f"目录不存在: {scan_dir}")
        sys.exit(1)

    all_issues: list[dict] = []
    file_count = 0
    clean_count = 0

    for root, _dirs, files in os.walk(scan_dir):
        for f in files:
            if not f.endswith(".md"):
                continue
            file_count += 1
            fp = Path(root) / f
            issues = audit_file(fp)
            if issues:
                all_issues.extend(issues)
            else:
                clean_count += 1

    # 汇总
    from collections import Counter
    issue_counts = Counter(i["issue"] for i in all_issues)

    print("=" * 60)
    print("文档 Frontmatter 合规审计报告")
    print("=" * 60)
    print(f"  扫描文件总数:  {file_count}")
    print(f"  完全合规文件:  {clean_count} ({clean_count / max(file_count, 1) * 100:.1f}%)")
    print(f"  有问题文件:    {len(all_issues)} 条问题\n")

    print("--- 问题分类 ---")
    for issue_type, count in issue_counts.most_common():
        print(f"  {issue_type}: {count}")

    if all_issues:
        print(f"\n--- 问题明细（前 30 条）---")
        for issue in all_issues[:30]:
            detail = f" ({issue['detail']})" if issue["detail"] else ""
            print(f"  {issue['file']}: {issue['issue']}{detail}")
        if len(all_issues) > 30:
            print(f"  ... 共 {len(all_issues)} 条")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as cf:
            writer = csv.DictWriter(cf, fieldnames=["file", "issue", "detail"])
            writer.writeheader()
            writer.writerows(all_issues)
        print(f"\nCSV 已导出: {args.csv}")


if __name__ == "__main__":
    main()
