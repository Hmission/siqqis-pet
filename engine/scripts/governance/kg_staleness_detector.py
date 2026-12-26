"""
kg_staleness_detector.py — J.3 SSOT 失效检测器

检查 docs/ 中 relates 指向的文档是否存在，
并检查 api/ 中 __siqqis_core_manifest__ 是否与注册路由一致。

CLI:
  python scripts/governance/kg_staleness_detector.py --json
  python scripts/governance/kg_staleness_detector.py --strict  # exit 1 if staleness found
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

_SCHEMA_VERSION = "kg_staleness_detector.v1"
_ROOT = Path(__file__).parent.parent.parent
_DOCS_DIR = _ROOT / "docs"
_API_DIR = _ROOT / "api"


def check_doc_relates_links() -> list[dict]:
    """Check frontmatter 'relates' fields in docs point to existing files."""
    issues = []
    for doc_path in _DOCS_DIR.rglob("*.md"):
        try:
            content = doc_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        # Extract YAML frontmatter relates list
        fm_match = re.match(r"^---\n(.*?)\n---", content, re.DOTALL)
        if not fm_match:
            continue
        fm = fm_match.group(1)
        relates_match = re.findall(r"^\s+-\s+(\S+)", fm, re.MULTILINE)
        for rel in relates_match:
            # Check if it's a doc_id reference (no extension = doc_id, with extension = file path)
            if "." in rel:
                target_path = _ROOT / rel
                if not target_path.exists():
                    issues.append(
                        {
                            "type": "broken_relates_path",
                            "source": str(doc_path.relative_to(_ROOT)),
                            "relates": rel,
                            "resolved": str(target_path),
                        }
                    )
            # doc_id references (no path) are harder to validate without the doc index — skip
    return issues


def check_manifest_route_consistency() -> list[dict]:
    """Check api files with __siqqis_core_manifest__ have matching routes registered."""
    issues = []
    for api_path in _API_DIR.rglob("*.py"):
        try:
            content = api_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if "__siqqis_core_manifest__" not in content:
            continue
        # Check that the file has a @router decorator (basic route registration check)
        has_router = "@router." in content or "router.add_api_route" in content
        if not has_router:
            issues.append(
                {
                    "type": "manifest_without_routes",
                    "file": str(api_path.relative_to(_ROOT)),
                    "hint": "File declares __siqqis_core_manifest__ but has no @router decorator",
                }
            )

    return issues


def run_staleness_check() -> dict:
    doc_issues = check_doc_relates_links()
    manifest_issues = check_manifest_route_consistency()
    all_issues = doc_issues + manifest_issues
    errors = [i for i in all_issues if i.get("type") in ("broken_relates_path",)]

    return {
        "schema": _SCHEMA_VERSION,
        "ok": len(errors) == 0,
        "total_issues": len(all_issues),
        "broken_relates_links": len(doc_issues),
        "manifest_inconsistencies": len(manifest_issues),
        "issues": all_issues[:50],  # cap at 50 for readability
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="J.3 SSOT 失效检测器")
    parser.add_argument("--json", action="store_true", dest="emit_json", help="输出 JSON")
    parser.add_argument("--strict", action="store_true", help="有 error 时 exit 1")
    args = parser.parse_args()

    result = run_staleness_check()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.strict and not result.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
