#!/usr/bin/env python3
"""
line_length_scan.py — 代码与文档行长扫描工具

用法:
  python scripts/governance/line_length_scan.py               # 交互式报告
  python scripts/governance/line_length_scan.py --report      # 详细报告
  python scripts/governance/line_length_scan.py --json        # JSON 输出（供 CI 消费）
  python scripts/governance/line_length_scan.py --threshold 120  # 自定义阈值

SSOT: docs/platform/LINE_LENGTH_GOVERNANCE_SSOT.md
SOP:  docs/sop/LINE_LENGTH_GOVERNANCE_SOP.md
ADR:  docs/adr/ADR-0070-line-length-governance-policy.md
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

# ── 扫描范围配置（与 SSOT §三 豁免分类一致）──────────────────────────
SCAN_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".md", ".mdc"}

DEFAULT_SKIP_DIRS = {
    "node_modules",
    ".git",
    "__pycache__",
    "dist",
    "build",
    ".venv",
    "venv",
    "third_party",
    ".tmp",
    "data",
    "logs",
    "migrations",
    "static",
    "assets",
}

# docs/_index/ 是机器生成的，记录但单独分组
GENERATED_DIRS = {"docs/_index", "docs\\_index"}

# 各扩展名目标上限（与 SSOT §二 一致）
THRESHOLDS: dict[str, int] = {
    ".py": 120,
    ".ts": 120,
    ".tsx": 120,
    ".js": 120,
    ".jsx": 120,
    ".css": 120,
    ".md": 120,
    ".mdc": 200,
}

HARD_LIMITS: dict[str, int] = {
    ".py": 150,
    ".ts": 150,
    ".tsx": 150,
    ".js": 150,
    ".jsx": 150,
    ".css": 999,
    ".md": 999,
    ".mdc": 300,
}


def is_generated(path: Path, base: Path) -> bool:
    rel = str(path.relative_to(base))
    return any(rel.startswith(g) for g in GENERATED_DIRS)


def scan_file(path: Path, threshold: int) -> dict:
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return {}
    lengths = [len(ln) for ln in lines]
    over = [i + 1 for i, ln in enumerate(lengths) if ln > threshold]
    over200 = [i + 1 for i, ln in enumerate(lengths) if ln > 200]
    max_len = max(lengths, default=0)
    return {
        "total_lines": len(lines),
        "over_threshold": len(over),
        "over_200": len(over200),
        "max_len": max_len,
        "worst_lines": over[:5],  # 前5条超行行号
    }


def scan(base_dir: str, threshold: int, skip_dirs: set[str]) -> dict:
    base = Path(base_dir)
    by_ext: dict[str, int] = {}
    files: list[dict] = []
    generated_files: list[dict] = []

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
            result = scan_file(fpath, threshold)
            if not result or result["over_threshold"] == 0:
                continue

            rel = str(fpath.relative_to(base))
            entry = {
                "path": rel,
                "ext": ext,
                "over_threshold": result["over_threshold"],
                "over_200": result["over_200"],
                "max_len": result["max_len"],
                "total_lines": result["total_lines"],
                "pct": result["over_threshold"] * 100 // max(result["total_lines"], 1),
            }
            by_ext[ext] = by_ext.get(ext, 0) + result["over_threshold"]
            if is_generated(fpath, base):
                generated_files.append(entry)
            else:
                files.append(entry)

    files.sort(key=lambda x: x["over_threshold"], reverse=True)
    generated_files.sort(key=lambda x: x["over_threshold"], reverse=True)

    return {
        "scanned_at": datetime.now().isoformat(),
        "base_dir": base_dir,
        "threshold": threshold,
        "summary": {
            "total_files_over": len(files) + len(generated_files),
            "own_files_over": len(files),
            "generated_files_over": len(generated_files),
            "by_ext": dict(sorted(by_ext.items(), key=lambda x: -x[1])),
        },
        "top_files": files[:30],
        "generated_files": generated_files[:10],
    }


def print_report(data: dict, verbose: bool = False) -> None:
    s = data["summary"]
    print(f"\n{'='*60}")
    print(f"  行长扫描报告  [{data['scanned_at'][:16]}]")
    print(f"  阈值: {data['threshold']} 字符 | 基准目录: {data['base_dir']}")
    print(f"{'='*60}")
    print(
        f"\n▸ 超行文件总数: {s['total_files_over']}  "
        f"(自有 {s['own_files_over']} + 机器生成 {s['generated_files_over']})"
    )

    print("\n── 按扩展名汇总超行数 ──")
    for ext, cnt in s["by_ext"].items():
        bar = "█" * min(cnt // 200, 30)
        print(f"  {ext:6s} {cnt:6d} 行  {bar}")

    print(f"\n── TOP {min(20, len(data['top_files']))} 自有超行文件 ──")
    for f in data["top_files"][:20]:
        print(
            f"  {f['over_threshold']:4d}行>阈值({f['pct']:2d}%) "
            f"| max={f['max_len']:4d} | {f['ext'][1:]:4s} | {f['path']}"
        )

    if data["generated_files"]:
        print(f"\n── 机器生成目录超行文件（根因在生成器，非手动治理）──")
        for f in data["generated_files"][:5]:
            print(f"  {f['over_threshold']:4d}行>阈值({f['pct']:2d}%) " f"| max={f['max_len']:4d} | {f['path']}")

    print(f"\n{'='*60}")
    own = s["own_files_over"]
    if own == 0:
        print("  ✅ 自有代码无超行文件，达标！")
    elif own <= 50:
        print(f"  ⚠️  {own} 个文件超行，建议本周内处理")
    else:
        print(f"  🔴 {own} 个文件超行，请执行 Wave B/C/D（见 SOP）")
    print(f"{'='*60}\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="代码与文档行长扫描工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--base", default=".", help="扫描根目录（默认当前目录）")
    parser.add_argument("--threshold", type=int, default=120, help="行长阈值（默认120）")
    parser.add_argument("--report", action="store_true", help="输出详细报告")
    parser.add_argument("--json", action="store_true", help="输出 JSON（供 CI）")
    parser.add_argument("--exclude", nargs="*", default=[], help="额外跳过的目录名")
    parser.add_argument("--ci", action="store_true", help="CI 模式：超行文件 > 0 时退出码 1")
    args = parser.parse_args()

    skip = DEFAULT_SKIP_DIRS | set(args.exclude)
    data = scan(args.base, args.threshold, skip)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    print_report(data, verbose=args.report)

    if args.ci and data["summary"]["own_files_over"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
