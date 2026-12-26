"""
kg_duplicate_detector.py — J.2 重复组件探测器

扫描同文件名不同路径、同功能多实现，报告 duplicate candidates。
从索引文件或文件系统扫描 .py 文件，检测：
1. 同文件名不同路径（basename 冲突）
2. 同模块前缀但路径分散（如 kg_*.py 散落多处）

CLI:
  python scripts/governance/kg_duplicate_detector.py --json
  python scripts/governance/kg_duplicate_detector.py --pattern "kg_*.py"
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

_SCHEMA_VERSION = "kg_duplicate_detector.v1"
_ROOT = Path(__file__).parent.parent.parent


def scan_basename_conflicts(root: Path, pattern: str = "*.py") -> list[dict]:
    """Find files with same basename at different paths."""
    by_name: dict[str, list[str]] = defaultdict(list)
    for p in root.rglob(pattern):
        # Skip test/venv/node_modules dirs
        parts = p.parts
        if any(s in parts for s in ("__pycache__", ".venv", "node_modules", ".git", "venv")):
            continue
        rel = str(p.relative_to(root))
        by_name[p.name].append(rel)

    conflicts = []
    for name, paths in sorted(by_name.items()):
        if len(paths) > 1:
            conflicts.append(
                {
                    "basename": name,
                    "count": len(paths),
                    "paths": sorted(paths),
                }
            )
    return conflicts


def scan_kg_module_spread(root: Path) -> list[dict]:
    """Find kg_*.py files scattered across multiple directories."""
    by_dir: dict[str, list[str]] = defaultdict(list)
    for p in root.rglob("kg_*.py"):
        parts = p.parts
        if any(s in parts for s in ("__pycache__", ".venv", "node_modules", ".git")):
            continue
        rel_dir = str(p.parent.relative_to(root))
        by_dir[rel_dir].append(p.name)

    return [
        {"directory": d, "kg_files": sorted(files), "count": len(files)} for d, files in sorted(by_dir.items()) if files
    ]


def run_duplicate_detection(pattern: str = "*.py") -> dict:
    basename_conflicts = scan_basename_conflicts(_ROOT, pattern)
    kg_spread = scan_kg_module_spread(_ROOT)

    return {
        "schema": _SCHEMA_VERSION,
        "ok": len(basename_conflicts) == 0,
        "basename_conflicts": basename_conflicts,
        "basename_conflict_count": len(basename_conflicts),
        "kg_module_spread": kg_spread,
        "kg_module_spread_directories": len(kg_spread),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="J.2 重复组件探测器")
    parser.add_argument("--json", action="store_true", dest="emit_json", help="输出 JSON")
    parser.add_argument("--pattern", default="*.py", help="文件名 glob 模式")
    args = parser.parse_args()

    result = run_duplicate_detection(args.pattern)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
