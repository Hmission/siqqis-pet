"""
GOV-W58: data/workflows/_backups 与 _deprecated 清理脚本

- _backups: 删除超过 30 天的备份文件
- _deprecated: 全部可归档或删除（本脚本执行删除）

用法：
  python scripts/governance/cleanup_workflow_backups.py
  python scripts/governance/cleanup_workflow_backups.py --dry-run
"""

from __future__ import annotations

import argparse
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
BACKUPS_DIR = PROJECT_ROOT / "data" / "workflows" / "_backups"
DEPRECATED_DIR = PROJECT_ROOT / "data" / "workflows" / "_deprecated"
MAX_BACKUP_AGE_DAYS = 30


def main() -> int:
    parser = argparse.ArgumentParser(description="清理 workflows _backups 和 _deprecated")
    parser.add_argument("--dry-run", action="store_true", help="仅打印报告，不实际删除")
    args = parser.parse_args()

    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_BACKUP_AGE_DAYS)
    report = {"backups_deleted": 0, "backups_freed": 0, "deprecated_deleted": 0, "deprecated_freed": 0}

    # _backups: 删除超过 30 天的
    if BACKUPS_DIR.exists():
        for p in BACKUPS_DIR.rglob("*"):
            if p.is_file():
                mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
                if mtime < cutoff:
                    size = p.stat().st_size
                    if not args.dry_run:
                        try:
                            p.unlink()
                            report["backups_deleted"] += 1
                            report["backups_freed"] += size
                        except OSError as e:
                            print(f"  ⚠️ 删除失败 {p}: {e}", file=sys.stderr)

    # _deprecated: 全部删除
    if DEPRECATED_DIR.exists():
        for p in sorted(DEPRECATED_DIR.rglob("*"), key=lambda x: -len(x.parts)):
            if p.is_file():
                size = p.stat().st_size
                if not args.dry_run:
                    try:
                        p.unlink()
                        report["deprecated_deleted"] += 1
                        report["deprecated_freed"] += size
                    except OSError as e:
                        print(f"  ⚠️ 删除失败 {p}: {e}", file=sys.stderr)
        # 删除空目录
        if not args.dry_run:
            for d in sorted(DEPRECATED_DIR.rglob("*"), key=lambda x: -len(x.parts)):
                if d.is_dir() and not any(d.iterdir()):
                    try:
                        d.rmdir()
                    except OSError:
                        pass
            if not any(DEPRECATED_DIR.iterdir()):
                DEPRECATED_DIR.rmdir()

    # 报告
    print("=" * 60)
    print("workflows _backups / _deprecated 清理报告")
    print("=" * 60)
    print(f"cutoff 日期 (backups): {cutoff.strftime('%Y-%m-%d')} UTC")
    print("-" * 60)
    print(f"_backups 删除: {report['backups_deleted']} 文件, {report['backups_freed'] / (1024*1024):.2f} MB")
    print(f"_deprecated 删除: {report['deprecated_deleted']} 文件, {report['deprecated_freed'] / (1024*1024):.2f} MB")
    print("=" * 60)

    return 0


if __name__ == "__main__":
    sys.exit(main())
