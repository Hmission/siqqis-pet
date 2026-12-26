#!/usr/bin/env python3
"""
file_length_scan.py — 代码文件总行数扫描与CI门禁

用法:
  python scripts/governance/file_length_scan.py                # 交互式报告
  python scripts/governance/file_length_scan.py --json         # JSON 输出
  python scripts/governance/file_length_scan.py --ci           # CI 模式（P0文件>0时退出码1）
  python scripts/governance/file_length_scan.py --ci --strict  # 严格CI（P1+文件>0时退出码1）

分档标准（ADR-0088 D1 + dev-norms §N8）:
  P0: >3000 行 — 必须拆分
  P1: 2000-3000 行 — 建议拆分
  P2: 1000-2000 行 — 推荐拆分
  P3: 500-1000 行 — 监控

SSOT: docs/adr/ADR-0088-long-file-refactoring.md
SOP:  docs/sop/GOVERNANCE_HYGIENE_SOP.md
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SCAN_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx"}

DEFAULT_SKIP_DIRS = {
    "node_modules", ".git", "__pycache__", "dist", "build",
    ".venv", "venv", "third_party", ".tmp", "data", "logs",
    "migrations", "static", "assets",
    "bin",            # playwright driver / vendored python pkgs
    "human_review",   # storybook static build artifacts
    "storybook-static",
}

GENERATED_DIRS = {"docs/_index", "docs\\_index"}

# ADR-0088 分档阈值
TIER_P0 = 3000   # >3000: 必须拆分
TIER_P1 = 2000   # 2000-3000: 建议拆分
TIER_P2 = 1000   # 1000-2000: 推荐拆分
TIER_P3 = 500    # 500-1000: 监控


def _tier(lines: int) -> str:
    if lines > TIER_P0:
        return "P0"
    if lines > TIER_P1:
        return "P1"
    if lines > TIER_P2:
        return "P2"
    if lines > TIER_P3:
        return "P3"
    return "OK"


def is_generated(path: Path, base: Path) -> bool:
    rel = str(path.relative_to(base))
    return any(rel.startswith(g) for g in GENERATED_DIRS)


def scan(base_dir: str, skip_dirs: set[str]) -> dict:
    base = Path(base_dir)
    by_tier: dict[str, int] = {"P0": 0, "P1": 0, "P2": 0, "P3": 0, "OK": 0}
    files: list[dict] = []

    for root, dirs, file_names in os.walk(base):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        root_path = Path(root)
        depth = len(root_path.relative_to(base).parts)
        if depth > 10:
            dirs[:] = []
            continue

        for fname in file_names:
            ext = Path(fname).suffix.lower()
            if ext not in SCAN_EXTENSIONS:
                continue
            fpath = root_path / fname
            try:
                lines = len(fpath.read_text(encoding="utf-8", errors="ignore").splitlines())
            except OSError:
                continue

            tier = _tier(lines)
            if tier == "OK":
                by_tier["OK"] += 1
                continue

            rel = str(fpath.relative_to(base))
            entry = {
                "path": rel,
                "ext": ext,
                "lines": lines,
                "tier": tier,
                "generated": is_generated(fpath, base),
            }
            by_tier[tier] = by_tier.get(tier, 0) + 1
            files.append(entry)

    files.sort(key=lambda x: x["lines"], reverse=True)

    return {
        "scanned_at": datetime.now().isoformat(),
        "base_dir": base_dir,
        "p0_threshold": TIER_P0,
        "p1_threshold": TIER_P1,
        "summary": {
            "by_tier": by_tier,
            "total_over_p3": len(files),
            "p0_count": by_tier.get("P0", 0),
            "p1_count": by_tier.get("P1", 0),
            "p2_count": by_tier.get("P2", 0),
            "p3_count": by_tier.get("P3", 0),
        },
        "files": [f for f in files if not f["generated"]],
        "generated_files": [f for f in files if f["generated"]],
    }


def print_report(data: dict) -> None:
    s = data["summary"]
    print(f"\n{'='*60}")
    print(f"  文件行数扫描报告  [{data['scanned_at'][:16]}]")
    print(f"  P0 > {TIER_P0} | P1 {TIER_P1}-{TIER_P0} | P2 {TIER_P2}-{TIER_P1} | P3 {TIER_P3}-{TIER_P2}")
    print(f"{'='*60}")

    print(f"\n── 分档统计 ──")
    for tier in ["P0", "P1", "P2", "P3"]:
        cnt = s["by_tier"].get(tier, 0)
        bar = "█" * min(cnt, 40)
        label = {"P0": "必须拆分", "P1": "建议拆分", "P2": "推荐拆分", "P3": "监控"}
        print(f"  {tier} ({label[tier]:4s}): {cnt:4d} 个  {bar}")

    own = [f for f in data["files"] if not f["generated"]]
    if not own:
        print("\n  ✅ 无超行文件，达标！")
        return

    print(f"\n── P0 必须拆分 ({s['p0_count']}个) ──")
    p0_files = [f for f in own if f["tier"] == "P0"]
    for f in p0_files:
        print(f"  🔴 {f['lines']:5d}行 | {f['ext']:5s} | {f['path']}")

    if s["p1_count"] > 0:
        print(f"\n── P1 建议拆分 ({s['p1_count']}个) ──")
        p1_files = [f for f in own if f["tier"] == "P1"]
        for f in p1_files:
            print(f"  🟡 {f['lines']:5d}行 | {f['ext']:5s} | {f['path']}")

    if s["p2_count"] > 0:
        print(f"\n── P2 推荐拆分 ({s['p2_count']}个) ──")
        p2_files = [f for f in own if f["tier"] == "P2"][:10]
        for f in p2_files:
            print(f"  🟢 {f['lines']:5d}行 | {f['ext']:5s} | {f['path']}")
        if s["p2_count"] > 10:
            print(f"  ... 另有 {s['p2_count'] - 10} 个 P2 文件")

    print(f"\n{'='*60}")
    p0 = s["p0_count"]
    if p0 == 0:
        print("  ✅ P0 清零！")
    else:
        print(f"  🔴 {p0} 个 P0 文件须拆分（越过ADR-0088红线）")
    print(f"{'='*60}\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="代码文件总行数扫描与CI门禁（ADR-0088 D7）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--base", default=".", help="扫描根目录")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    parser.add_argument("--ci", action="store_true", help="CI: P0>0 退出码1")
    parser.add_argument("--strict", action="store_true", help="严格CI: P1+>0 退出码1")
    parser.add_argument("--exclude", nargs="*", default=[], help="额外跳过的目录")
    args = parser.parse_args()

    skip = DEFAULT_SKIP_DIRS | set(args.exclude)
    data = scan(args.base, skip)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    print_report(data)

    if args.ci:
        if data["summary"]["p0_count"] > 0:
            sys.exit(1)
        if args.strict and data["summary"]["total_over_p3"] > 0:
            sys.exit(1)


if __name__ == "__main__":
    main()
