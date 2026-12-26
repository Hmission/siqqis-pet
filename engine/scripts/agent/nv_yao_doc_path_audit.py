#!/usr/bin/env python3
"""nv_yao_doc_path_audit.py — 核心 SSOT 文档的路径索引自审 MVP（iter-003 产物）

设计:
  - 吃入硬编码的 4 个核心文档
  - 正则扫反引号里的"看起来像路径"的字符串
  - Test-Path 每个
  - 按 ok / missing / ambiguous 分类
  - 输出 md 切片 · 不自动改文档

范围:
  - 本 MVP 只做发现 + 报告 · 不改文档 · 不跑 CI
  - 白名单：跳过形如 MR-xx / entry.xxx / 纯字段名（不含分隔符）

用法:
  python scripts/agent/nv_yao_doc_path_audit.py
  python scripts/agent/nv_yao_doc_path_audit.py --dry-run

出生:
  2026-04-19 · iter-003 · topic=path_index_audit
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OUT_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "drafts"

DOCS_TO_AUDIT = [
    "docs/platform/NV_YAO_BIOMIMETIC_MAP.md",
    "docs/platform/NV_YAO_GROWTH_ITERATION_SSOT.md",
    "docs/platform/NV_YAO_LONGRUN_HEARTBEAT.md",
    ".cursor/skills/nine-d-memory-bus/SKILL.md",
]

BACKTICK_RE = re.compile(r"`([^`\n]+)`")

SKIP_PATTERNS = [
    re.compile(r"^MR-\d+"),
    re.compile(r"^entry\.\d+$"),
    re.compile(r"^iter-\d+"),
    re.compile(r"^Z:/"),
    re.compile(r"^[A-Z_]+$"),
    re.compile(r"^\.env$"),
    re.compile(r"\{[^}]+\}"),
    re.compile(r"\*"),
    re.compile(r"\s"),
    re.compile(r"^python\s"),
    re.compile(r"^touch\s"),
    re.compile(r"^(true|false|null|None)$"),
]

TOP_DIRS_WHITELIST = (
    "data/",
    "scripts/",
    "docs/",
    "services/",
    "siqqis_core/",
    "config/",
    ".cursor/",
    "tests/",
    "api/",
    "daemon/",
    "king_console/",
    "director_memory/",
)

PATH_LIKE_RE = re.compile(r"^[a-zA-Z0-9_\-./]+(?:\.[a-zA-Z0-9]+|/)?" r"|^[a-zA-Z0-9_\-]+/[a-zA-Z0-9_\-./]+")


def looks_like_path(s: str) -> bool:
    s = s.strip()
    if not s or len(s) > 200:
        return False
    for skip in SKIP_PATTERNS:
        if skip.search(s):
            return False
    if not s.startswith(TOP_DIRS_WHITELIST):
        return False
    return True


def split_path_ref(raw: str) -> tuple[str, str]:
    """'`data/x.json#field`' -> ('data/x.json', '#field') 等。"""
    s = raw.strip()
    if "#" in s:
        p, _, anc = s.partition("#")
        return p, "#" + anc
    if "（" in s:
        p, _, anc = s.partition("（")
        return p.strip(), "（" + anc
    return s, ""


def audit_doc(doc_rel: str) -> dict:
    doc_path = ROOT / doc_rel
    if not doc_path.exists():
        return {"doc": doc_rel, "error": "doc_missing", "findings": []}
    text = doc_path.read_text(encoding="utf-8", errors="replace")
    findings: list[dict] = []
    seen: set[str] = set()
    for m in BACKTICK_RE.finditer(text):
        raw = m.group(1)
        if not looks_like_path(raw):
            continue
        pth, anc = split_path_ref(raw)
        if pth in seen:
            continue
        seen.add(pth)
        full = ROOT / pth
        exists = full.exists()
        is_dir = full.is_dir() if exists else None
        findings.append(
            {
                "raw": raw,
                "path": pth,
                "anchor": anc or None,
                "exists": exists,
                "is_dir": is_dir,
            }
        )
    return {"doc": doc_rel, "findings": findings}


def summarize(reports: list[dict]) -> dict:
    total = sum(len(r.get("findings") or []) for r in reports)
    missing = []
    ok = 0
    for r in reports:
        for f in r.get("findings") or []:
            if f["exists"]:
                ok += 1
            else:
                missing.append({"doc": r["doc"], **f})
    adr_duplicates = find_adr_duplicate_numbers()
    return {
        "total_refs": total,
        "ok_count": ok,
        "missing_count": len(missing),
        "missing": missing,
        "adr_duplicate_numbers": adr_duplicates,
    }


def find_adr_duplicate_numbers() -> list[str]:
    adr_dir = ROOT / "docs" / "adr"
    if not adr_dir.exists():
        return []
    seen: dict[str, list[str]] = {}
    for path in adr_dir.glob("ADR-*.md"):
        name = path.name
        if not name.startswith("ADR-"):
            continue
        token = name.split("-", 2)[:2]
        if len(token) < 2:
            continue
        num = token[1]
        seen.setdefault(num, []).append(name)
    dups = [num for num, files in seen.items() if len(files) > 1]
    return sorted(dups)


def compose_md(reports: list[dict], summary: dict) -> str:
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    lines: list[str] = []
    lines.append(f"# 路径索引审计切片 · doc_path_audit · {ts}")
    lines.append("")
    lines.append(
        f"> 扫了 {len(reports)} 个核心文档 · 抓到 {summary['total_refs']} 条路径占位 · "
        f"实存 {summary['ok_count']} · 缺失 {summary['missing_count']}"
    )
    lines.append("")
    lines.append("## 缺失清单（按文档分组）")
    lines.append("")

    by_doc: dict[str, list[dict]] = {}
    for m in summary["missing"]:
        by_doc.setdefault(m["doc"], []).append(m)

    if not by_doc:
        lines.append("> 没有缺失 · 地图-真实对齐良好")
    else:
        for doc, items in by_doc.items():
            lines.append(f"### {doc}")
            lines.append("")
            for it in items:
                anc = it.get("anchor") or ""
                lines.append(f"- `{it['path']}{anc}` · **不存在**")
            lines.append("")

    lines.append("## 完整结果（机读）")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps({"summary": summary, "reports": reports}, ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    if summary.get("adr_duplicate_numbers"):
        lines.append("> ADR 编号重号: " + ", ".join(summary["adr_duplicate_numbers"]))
    else:
        lines.append("> ADR 编号检查: 未发现重号")
    lines.append("")
    lines.append("> 本审计**不改文档** · 只报告 · 改由人或下一拍 upgrade 决定")
    return "\n".join(lines) + "\n"


def run(dry_run: bool = False) -> Path | None:
    reports = [audit_doc(d) for d in DOCS_TO_AUDIT]
    summary = summarize(reports)
    md = compose_md(reports, summary)
    if dry_run:
        sys.stdout.write(md)
        return None
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = OUT_DIR / f"path_audit-{stamp}.md"
    out.write_text(md, encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    out = run(dry_run=args.dry_run)
    if out:
        print(json.dumps({"ok": True, "audit": str(out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
