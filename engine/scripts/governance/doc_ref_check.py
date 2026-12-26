#!/usr/bin/env python
"""W3c 文档引用存在性机检（只读）。

扫描 AGENTS.md + active ADR 中的反引号仓库路径，检查文件是否存在。
跳过代码围栏、URL、占位符、命令（含空格）、绝对路径。
默认有缺失 exit 1；--json/--write 供消费。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORT = ROOT / "data" / "governance" / "doc_ref_check.json"
SCOPE_PATH = ROOT / "config" / "doc_ref_scope.json"
BASELINE_PATH = ROOT / "config" / "doc_ref_baseline.json"
SKIP_STATUS = {"superseded", "archived", "deprecated", "dead"}
KNOWN_EXTS = {
    ".py", ".md", ".json", ".ps1", ".mjs", ".js", ".ts", ".tsx",
    ".yml", ".yaml", ".txt", ".toml", ".ini", ".cfg", ".bat", ".cmd",
    ".sh", ".sql", ".csv", ".html", ".css",
}

PREFIXES = (
    "scripts/", "docs/", "config/", "tests/", ".qoder/", ".githooks/",
    ".github/", "utils/", "services/", "siqqis_core/", "human_review/", "data/",
    "logs/", "assets/", "deploy/",
)
ROOT_FILES = {"AGENTS.md", "RULE.md", "kg_preflight.py", "kg_wenpu.py", "starmap_query.py"}


def _frontmatter_status(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("status:"):
            return line.split(":", 1)[1].strip().strip("'\"")
    return ""


def _iter_refs(text: str):
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in re.finditer(r"`([^`\n]+)`", line):
            yield lineno, match.group(1).strip()


def _normalize(token: str) -> str:
    text = token.strip().strip("`").strip()
    if not text or " " in text:
        return ""
    if any(marker in text for marker in (
        "://", "<", ">", "{", "}", "*", "$", "%", "|", "~", "...", "…", '"', "'",
    )):
        return ""
    text = text.split("::", 1)[0].split("#", 1)[0]
    text = re.sub(r":\d+$", "", text).split("(", 1)[0]
    text = text.rstrip(".,;:）)]").replace("\\", "/")
    if text.startswith("./"):
        text = text[2:]
    if not text:
        return ""
    if "/" not in text and text not in ROOT_FILES:
        return ""  # 裸文件名是“名字”不是“路径”，避免 nssm_reg.py 类误报
    suffix = Path(text.rstrip("/")).suffix.lower()
    if ("/" in text and suffix and suffix not in KNOWN_EXTS
            and not text.endswith("/") and not (ROOT / text).exists()):
        return ""  # utils/storage_paths.safe_path_segment 这类符号引用
    if text.startswith(PREFIXES) or text in ROOT_FILES:
        return text
    return ""


def _default_paths() -> list[Path]:
    try:
        cfg = json.loads(SCOPE_PATH.read_text(encoding="utf-8"))
        paths = [ROOT / str(item) for item in (cfg.get("paths") or []) if str(item).strip()]
        if paths:
            return paths
    except Exception:
        pass
    return [ROOT / "AGENTS.md",
            ROOT / "docs" / "adr" / "ADR-0399_MULTI_WINDOW_SHARED_BUCKET_THREE_GATES.md"]


def _expand_paths(paths: list[str] | None) -> list[Path]:
    if not paths:
        return _default_paths()
    out = []
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute():
            path = ROOT / path
        if path.is_dir():
            out.extend(sorted(path.glob("*.md")))
        else:
            out.append(path)
    return out


def _load_baseline(path: Path | str | None = None) -> set[str]:
    target = Path(path) if path is not None else BASELINE_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return set()
    return {str(item.get("ref") or "") for item in (data.get("known") or [])
            if isinstance(item, dict) and str(item.get("ref") or "").strip()}


def check(paths: list[str] | None = None, *, include_superseded: bool = False,
          baseline: Path | str | None = None, use_baseline: bool = True) -> dict:
    files = _expand_paths(paths)
    known_refs = _load_baseline(baseline) if use_baseline else set()
    scanned = 0
    refs = 0
    missing = []
    known = []
    for file in files:
        if not file.is_file():
            continue
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        status = _frontmatter_status(text).lower()
        if status in SKIP_STATUS and not include_superseded:
            continue
        scanned += 1
        for lineno, token in _iter_refs(text):
            ref = _normalize(token)
            if not ref:
                continue
            refs += 1
            if not (ROOT / ref).exists():
                item = {"file": str(file.relative_to(ROOT)).replace("\\", "/"),
                        "line": lineno, "ref": ref}
                if ref in known_refs:
                    known.append(item)
                else:
                    missing.append(item)
    return {"ok": not missing, "files": scanned, "refs": refs,
            "missing": missing, "missing_count": len(missing),
            "known": known, "known_count": len(known)}


def main() -> int:
    ap = argparse.ArgumentParser(description="文档引用存在性机检")
    ap.add_argument("--paths", nargs="*", help="文件或目录（默认 AGENTS.md + docs/adr/ADR-*.md）")
    ap.add_argument("--include-superseded", action="store_true")
    ap.add_argument("--baseline", default=str(BASELINE_PATH))
    ap.add_argument("--no-baseline", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    args = ap.parse_args()
    report = check(args.paths, include_superseded=args.include_superseded,
                   baseline=args.baseline, use_baseline=not args.no_baseline)
    if args.write:
        try:
            path = Path(args.report)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except Exception as exc:
            print(f"[doc-ref] report write failed: {exc}", file=sys.stderr)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[doc-ref] files={report['files']} refs={report['refs']} "
              f"missing={report['missing_count']} known={report['known_count']}")
        for item in report["missing"][:50]:
            print(f"  - {item['file']}:{item['line']} -> {item['ref']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())