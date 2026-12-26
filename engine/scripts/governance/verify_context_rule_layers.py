"""Verify Cursor rule layering declared in context_bootstrap_manifest.json.

The audit is intentionally manifest-driven: SIQQIS_CORE keeps the full rule library,
but Cursor strong context must stay bounded to the declared core layer.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MANIFEST_PATH = BASE_DIR / "config" / "context_bootstrap_manifest.json"


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(BASE_DIR)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _path_exists(rel_path: str) -> bool:
    return (BASE_DIR / rel_path).exists()


def _frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    if end < 0:
        return ""
    return text[3:end]


def _frontmatter_always_apply_true(path: Path) -> bool:
    fm = _frontmatter(path.read_text(encoding="utf-8", errors="replace")[:1000])
    for line in fm.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "alwaysApply" and value.strip().lower() == "true":
            return True
    return False


def verify_rule_layers(manifest_path: Path = MANIFEST_PATH) -> dict[str, Any]:
    manifest = _load_manifest(manifest_path)
    layer = manifest.get("cursor_rule_layers") or {}
    core = list(layer.get("core_always_apply") or [])
    pointers = list(layer.get("startup_pointers") or [])
    groups = layer.get("on_demand_rule_groups") or {}
    max_core = int(layer.get("max_core_rules") or 0)

    optional_paths: list[str] = []
    for values in groups.values():
        if isinstance(values, list):
            optional_paths.extend(str(item) for item in values)

    missing_core = [path for path in core if not _path_exists(path)]
    missing_pointers = [path for path in pointers if not _path_exists(path)]
    missing_optional = [path for path in optional_paths if not _path_exists(path)]
    duplicate_core = sorted({path for path in core if core.count(path) > 1})

    errors: list[str] = []
    if not max_core:
        errors.append("cursor_rule_layers.max_core_rules missing")
    if len(core) > max_core:
        errors.append(f"core_always_apply has {len(core)} rules, exceeds max_core_rules={max_core}")
    if missing_core:
        errors.append(f"missing core rules: {', '.join(missing_core)}")
    if missing_pointers:
        errors.append(f"missing startup pointers: {', '.join(missing_pointers)}")
    if missing_optional:
        errors.append(f"missing optional rules: {', '.join(missing_optional)}")
    if duplicate_core:
        errors.append(f"duplicate core rules: {', '.join(duplicate_core)}")

    rule_dir = BASE_DIR / ".cursor" / "rules"
    actual_frontmatter_always = []
    for path in sorted(rule_dir.glob("*.mdc")):
        if _frontmatter_always_apply_true(path):
            actual_frontmatter_always.append(_rel(path))

    undeclared_frontmatter_always = [path for path in actual_frontmatter_always if path not in core]
    if undeclared_frontmatter_always:
        errors.append("frontmatter alwaysApply true outside core: " + ", ".join(undeclared_frontmatter_always))

    return {
        "ok": not errors,
        "manifest": _rel(manifest_path),
        "core_count": len(core),
        "max_core_rules": max_core,
        "optional_group_count": len(groups),
        "optional_rule_count": len(optional_paths),
        "startup_pointer_count": len(pointers),
        "frontmatter_always_apply_count": len(actual_frontmatter_always),
        "core_always_apply": core,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify SIQQIS_CORE Cursor rule layering")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()
    result = verify_rule_layers()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "OK" if result["ok"] else "FAIL"
        print(
            f"{status} core={result['core_count']}/{result['max_core_rules']} "
            f"optional_groups={result['optional_group_count']} "
            f"frontmatter_always={result['frontmatter_always_apply_count']}"
        )
        for error in result["errors"]:
            print(f"- {error}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
