"""
GOV-W58: debug_snapshots 留存策略清理脚本

删除超过 max_age_days 天的快照，保留最近 min_keep 个作为最低基线。
配置来自 config/governance_policy.json#debug_snapshots。

用法：
  python scripts/governance/cleanup_debug_snapshots.py
  python scripts/governance/cleanup_debug_snapshots.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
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

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SNAPSHOTS_DIR = PROJECT_ROOT / "data" / "debug_snapshots"
GOV_POLICY_PATH = PROJECT_ROOT / "config" / "governance_policy.json"


def load_config() -> dict:
    """从 governance_policy.json 读取 debug_snapshots 配置。"""
    if not GOV_POLICY_PATH.exists():
        return {"max_age_days": 7, "min_keep": 10, "max_total_mb": 50}
    try:
        data = json.loads(GOV_POLICY_PATH.read_text(encoding="utf-8"))
        return data.get("debug_snapshots", {"max_age_days": 7, "min_keep": 10, "max_total_mb": 50})
    except Exception:
        return {"max_age_days": 7, "min_keep": 10, "max_total_mb": 50}


def collect_snapshot_files() -> list[tuple[Path, float, datetime]]:
    """收集所有快照文件：(path, size_bytes, mtime)。"""
    if not SNAPSHOTS_DIR.exists():
        return []
    files: list[tuple[Path, float, datetime]] = []
    for p in SNAPSHOTS_DIR.rglob("*"):
        if p.is_file():
            stat = p.stat()
            mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            files.append((p, stat.st_size, mtime))
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="清理 debug_snapshots 过期快照")
    parser.add_argument("--dry-run", action="store_true", help="仅打印报告，不实际删除")
    args = parser.parse_args()

    config = load_config()
    max_age_days = config.get("max_age_days", 7)
    min_keep = config.get("min_keep", 10)

    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    files = collect_snapshot_files()

    total_size = sum(f[1] for f in files)
    total_mb = total_size / (1024 * 1024)

    # 按修改时间倒序（最新的在前）
    files_sorted = sorted(files, key=lambda x: x[2], reverse=True)

    # 可删除：超过 max_age_days 且不在最近 min_keep 内
    to_delete: list[tuple[Path, float, datetime]] = []
    for i, (path, size, mtime) in enumerate(files_sorted):
        if mtime < cutoff and i >= min_keep:
            to_delete.append((path, size, mtime))

    deleted_count = 0
    freed_bytes = 0

    if not args.dry_run and to_delete:
        for path, size, _ in to_delete:
            try:
                path.unlink()
                deleted_count += 1
                freed_bytes += size
            except OSError as e:
                print(f"  ⚠️ 删除失败 {path}: {e}", file=sys.stderr)

    # 报告
    print("=" * 60)
    print("debug_snapshots 清理报告")
    print("=" * 60)
    print(f"配置: max_age_days={max_age_days}, min_keep={min_keep}")
    print(f"快照目录: {SNAPSHOTS_DIR}")
    print(f"当前文件数: {len(files)}")
    print(f"当前总大小: {total_mb:.2f} MB")
    print(f" cutoff 日期: {cutoff.strftime('%Y-%m-%d %H:%M')} UTC")
    print("-" * 60)
    print(f"可删除文件数: {len(to_delete)}")
    print(f"实际删除数: {deleted_count}")
    print(f"释放空间: {freed_bytes / (1024 * 1024):.2f} MB")
    print("=" * 60)

    if args.dry_run and to_delete:
        print("\n[--dry-run] 以下文件将被删除:")
        for path, size, mtime in to_delete[:20]:
            print(f"  {path.relative_to(PROJECT_ROOT)} ({size / 1024:.1f} KB, {mtime.strftime('%Y-%m-%d')})")
        if len(to_delete) > 20:
            print(f"  ... 及另外 {len(to_delete) - 20} 个文件")

    return 0


if __name__ == "__main__":
    sys.exit(main())
